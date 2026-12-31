"""The learning (enrichment) pipeline: audio -> external APIs -> batched LLM tagging."""
from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select

from ..db import session_scope
from ..models import Job, Song, utcnow
from . import audio, metadata_apis
from . import settings as settings_svc
from .jobs import JobControl, manager
from .llm import LLMSettings, OpenAIBackend, parse_json_loose
from .musictheory import to_camelot
from .subsonic import SubsonicError
from .users import admin_user, client_for

log = logging.getLogger(__name__)

class AnalysisCrashed(RuntimeError):
    """An analysis worker process died (OOM kill, segfault, illegal instruction…)."""


SIGNAL_HINTS = {
    -9: "killed (SIGKILL), almost always the container running out of memory",
    -11: "segmentation fault in the audio decoder/analyzer",
    -4: "illegal instruction (CPU lacks an instruction set Essentia/TensorFlow needs)",
    -6: "aborted",
}


class AnalysisPool:
    """Process pool for Essentia analysis that survives worker crashes.

    A crashed worker breaks a ProcessPoolExecutor permanently and fails *every*
    in-flight task, so on BrokenProcessPool we record why the worker died, rebuild
    the pool and raise AnalysisCrashed so the caller can retry the song.
    """

    def __init__(self, workers: int, factory: Optional[Any] = None):
        self.workers = workers
        self._factory = factory or self._spawn_pool
        self._pool: Optional[ProcessPoolExecutor] = None
        self._generation = 0
        self.last_crash: Optional[str] = None
        self._lock = asyncio.Lock()

    def _spawn_pool(self) -> ProcessPoolExecutor:
        import multiprocessing

        return ProcessPoolExecutor(max_workers=self.workers, mp_context=multiprocessing.get_context("spawn"))

    def _get(self) -> tuple[ProcessPoolExecutor, int]:
        if self._pool is None:
            self._pool = self._factory()
            self._generation += 1
        return self._pool, self._generation

    @staticmethod
    def _describe(pool: ProcessPoolExecutor) -> str:
        codes = sorted({p.exitcode for p in (getattr(pool, "_processes", None) or {}).values() if p.exitcode not in (None, 0)})
        if not codes:
            return "worker process terminated abruptly"
        return "; ".join(f"worker exited with code {c}: {SIGNAL_HINTS.get(c, 'crashed')}" for c in codes)

    async def run(self, fn: Any, *args: Any) -> Any:
        from concurrent.futures.process import BrokenProcessPool

        async with self._lock:
            pool, gen = self._get()
        try:
            return await asyncio.get_running_loop().run_in_executor(pool, fn, *args)
        except BrokenProcessPool:
            async with self._lock:
                if gen == self._generation and self._pool is pool:  # first task to notice rebuilds
                    self.last_crash = self._describe(pool)
                    log.warning("analysis worker crashed (%s); restarting pool", self.last_crash)
                    pool.shutdown(wait=False, cancel_futures=True)
                    self._pool = None
            raise AnalysisCrashed(self.last_crash or "worker process terminated abruptly")

    def shutdown(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None


TAG_SYSTEM = """You are a meticulous music librarian. For each song you receive (with any audio analysis and community tags), return descriptive metadata.
Respond ONLY with JSON: {"songs":[{"id":"<id>","moods":[3-6 lowercase mood words],"genres":[1-3 normalized broad genres, lowercase, e.g. "rock","electronic","hip hop","jazz"],"subgenres":[0-4 lowercase subgenres e.g. "shoegaze","deep house"],"vibe":"one short evocative sentence","language":"ISO language name of the vocals or 'instrumental' or null","valence":0..1 or null,"instrumentalness":0..1 or null}]}
Use the audio features (bpm, energy, key) and tags as evidence; use your own knowledge of the artist/song when confident. Normalize genre spelling (e.g. "hip-hop" -> "hip hop", "rnb" -> "r&b")."""


def normalize_tag(t: str) -> str:
    t = t.strip().lower().replace("_", " ")
    repl = {"hip-hop": "hip hop", "hiphop": "hip hop", "rnb": "r&b", "rhythm and blues": "r&b", "electronica": "electronic",
            "alt rock": "alternative rock", "alt-rock": "alternative rock", "drum & bass": "drum and bass", "dnb": "drum and bass"}
    return repl.get(t, t)


def _context(s: Song) -> dict[str, Any]:
    d: dict[str, Any] = {"id": s.id, "title": s.title, "artist": s.artist, "album": s.album, "year": s.year,
                         "tag_genres": s.tag_genres, "community_tags": (s.api_tags or [])[:10]}
    if s.bpm:
        d.update({"bpm": s.bpm, "key": f"{s.key} {s.scale}" if s.key else None, "energy": s.energy, "danceability": s.danceability})
    cls = s.classifier or {}
    if cls:
        d["classifier"] = cls
    return {k: v for k, v in d.items() if v not in (None, [], {})}


async def llm_tag_batch(backend: Any, model: Optional[str], songs: list[Song]) -> dict[str, dict[str, Any]]:
    """Return {song_id: tags}. Retries once with a correction prompt on parse failure."""
    import json

    msgs: list[dict[str, Any]] = [
        {"role": "system", "content": TAG_SYSTEM},
        {"role": "user", "content": json.dumps({"songs": [_context(s) for s in songs]}, default=str)},
    ]
    ids = {s.id for s in songs}
    for attempt in range(2):
        msg = await backend.chat(msgs, json_mode=True, model=model, temperature=0.3)
        try:
            data = parse_json_loose(msg.get("content") or "")
            items = data.get("songs") if isinstance(data, dict) else data
            if not isinstance(items, list):
                raise ValueError("missing 'songs' array")
            out: dict[str, dict[str, Any]] = {}
            for it in items:
                if isinstance(it, dict) and it.get("id") in ids:
                    out[it["id"]] = it
            if out:
                return out
            raise ValueError("no recognizable song ids in output")
        except ValueError as exc:
            msgs.append({"role": "assistant", "content": msg.get("content") or ""})
            msgs.append({"role": "user", "content": f"That was not valid ({exc}). Reply with ONLY the JSON object in the required schema."})
    return {}


def _str_list(v: Any, n: int) -> list[str]:
    if isinstance(v, str):
        v = [x for x in v.split(",")]
    if not isinstance(v, list):
        return []
    out: list[str] = []
    for x in v:
        if isinstance(x, str) and x.strip():
            t = normalize_tag(x)
            if t not in out and len(t) < 40:
                out.append(t)
    return out[:n]


def _num01(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, f))


def apply_llm(s: Song, t: dict[str, Any]) -> None:
    src = dict(s.sources or {})
    moods = _str_list(t.get("moods"), 6)
    if moods:
        s.moods = sorted(set((s.moods or []) + moods), key=lambda m: moods.index(m) if m in moods else 99)[:8]
        src["moods"] = "llm"
    g = _str_list(t.get("genres"), 3)
    if g:
        s.genres, src["genres"] = g, "llm"
    sg = _str_list(t.get("subgenres"), 4)
    if sg:
        s.subgenres, src["subgenres"] = sg, "llm"
    if isinstance(t.get("vibe"), str) and t["vibe"].strip():
        s.vibe_text, src["vibe_text"] = t["vibe"].strip()[:300], "llm"
    if isinstance(t.get("language"), str) and t["language"].strip():
        s.language, src["language"] = t["language"].strip()[:32], "llm"
    if s.valence is None and _num01(t.get("valence")) is not None:
        s.valence, src["valence"] = _num01(t.get("valence")), "llm"
    if s.instrumentalness is None and _num01(t.get("instrumentalness")) is not None:
        s.instrumentalness, src["instrumentalness"] = _num01(t.get("instrumentalness")), "llm"
    s.sources = src


def fallback_tags(s: Song) -> None:
    """No LLM output: derive genres from tags so the song is still usable."""
    src = dict(s.sources or {})
    if not s.genres:
        g = _str_list((s.tag_genres or []) + (s.api_tags or []), 3)
        if g:
            s.genres, src["genres"] = g, "api" if s.api_tags else "tags"
    s.sources = src


def apply_audio(s: Song, r: dict[str, Any]) -> None:
    src = dict(s.sources or {})
    for f in ("bpm", "key", "scale", "energy", "danceability", "loudness", "valence", "instrumentalness"):
        if r.get(f) is not None:
            setattr(s, f, r[f])
            src[f] = "audio"
    s.camelot = to_camelot(s.key, s.scale)
    if r.get("classifier"):
        s.classifier = r["classifier"]
        moods = audio.classifier_moods(r["classifier"])
        if moods:
            s.moods = moods
            src["moods"] = "audio"
    s.sources = src


MAX_CONSECUTIVE_CRASHES = 4
WORKER_MEMORY_MB = 1300  # measured peak ~1.1 GB per worker with the TensorFlow models loaded
DSP_WORKER_MEMORY_MB = 550  # measured peak ~430 MB without the models (BPM/key/loudness only)


def available_memory_mb() -> Optional[int]:
    """Memory available to this container: cgroup limit (v2/v1) or host MemAvailable."""
    try:
        for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
            p = Path(path)
            if p.exists():
                raw = p.read_text().strip()
                if raw.isdigit() and int(raw) < 1 << 60:
                    limit = int(raw) // 2**20
                    used_p = p.with_name("memory.current" if "max" in path else "memory.usage_in_bytes")
                    used = int(used_p.read_text().strip()) // 2**20 if used_p.exists() else 0
                    return max(limit - used, 0)
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError):
        return None
    return None


def safe_concurrency(requested: int, mem_mb: Optional[int]) -> int:
    if mem_mb is None:
        return requested
    fits = max(1, (mem_mb - 400) // WORKER_MEMORY_MB)  # keep ~400 MB for the web app itself
    return max(1, min(requested, fits))
POOL_FACTORY: Optional[Any] = None  # tests inject a fake executor factory


class Learner:
    def __init__(self, ctl: JobControl, params: dict[str, Any]):
        self.ctl = ctl
        self.params = params
        self.done = 0
        self.failed = 0
        self.started = time.monotonic()
        self.batch: list[str] = []
        self.batch_lock = asyncio.Lock()
        self.pool: Optional[AnalysisPool] = None
        self.retried: dict[str, int] = {}
        self.use_models = True
        self.consecutive_crashes = 0
        self.abort_reason: Optional[str] = None

    async def run(self) -> dict[str, Any]:
        with session_scope() as db:
            st = settings_svc.get_all(db)
            user = admin_user(db)
            if not user:
                raise RuntimeError("An admin must log in at least once before learning (credentials needed to fetch audio).")
            self.client = client_for(user)
            ids = self.params.get("song_ids")
            q = select(Song.id).where(Song.removed.is_(False))
            if ids:
                q = q.where(Song.id.in_(ids))
            else:
                q = q.where(Song.status.in_(["unlearned", "learning"]))
            todo = [r for (r,) in db.execute(q.order_by(Song.artist, Song.album, Song.track))]
        self.st = st
        self.concurrency = max(1, int(st.get("learn_concurrency") or 2))
        self.batch_size = max(1, int(st.get("tag_batch_size") or 8))
        self.use_audio = bool(st.get("audio_analysis_enabled")) and audio.available()
        try:
            self.backend: Optional[OpenAIBackend] = OpenAIBackend(LLMSettings.from_settings(st))
            self.tag_model = st.get("tagging_model") or None
        except Exception:  # noqa: BLE001
            self.backend = None
        total = len(todo)
        self.ctl.update(total=total, done=0, failed=0, current=None, rate=0, eta_seconds=None)
        notes = []
        if not self.use_audio:
            notes.append("audio analysis unavailable")
        if not self.backend:
            notes.append("LLM not configured — moods/vibes will be skipped")
        self.ctl.event(f"Learning {total} songs" + (f" ({'; '.join(notes)})" if notes else "") + ".")
        queue: asyncio.Queue[str] = asyncio.Queue()
        for sid in todo:
            queue.put_nowait(sid)
        if self.use_audio:
            mem = available_memory_mb()
            safe = safe_concurrency(self.concurrency, mem)
            if safe < self.concurrency:
                self.ctl.event(f"Only ~{mem} MB of memory available: using {safe} analysis worker(s) instead of {self.concurrency} "
                               f"(each needs ~{WORKER_MEMORY_MB} MB).", level="warn")
                self.concurrency = safe
            if mem is not None and mem - 400 < WORKER_MEMORY_MB and mem - 400 >= DSP_WORKER_MEMORY_MB:
                self.use_models = False
                self.ctl.event(f"Only ~{mem} MB of memory available: skipping the mood/genre neural models "
                               "(BPM, key, energy and loudness are still analyzed). Give the container ≥2 GB to enable them.", level="warn")
            self.pool = AnalysisPool(self.concurrency, (lambda: POOL_FACTORY(self.concurrency)) if POOL_FACTORY else None)
        try:
            workers = [asyncio.create_task(self.worker(queue)) for _ in range(self.concurrency)]
            await asyncio.gather(*workers)
            await self.flush_batch(force=True)
        finally:
            if self.pool:
                self.pool.shutdown()  # free ~1 GB of RAM per worker between jobs
        with session_scope() as db:
            db.query(Song).filter(Song.status == "learning").update({Song.status: "unlearned"})
        if self.abort_reason:
            self.ctl.update(current=None)
            raise RuntimeError(self.abort_reason)
        if self.ctl.cancelled:
            self.ctl.event("Learning cancelled.")
        else:
            self.ctl.event(f"Learning finished: {self.done} learned, {self.failed} failed.")
        self.ctl.update(current=None)
        return {"learned": self.done, "failed": self.failed}

    async def worker(self, queue: "asyncio.Queue[str]") -> None:
        while not queue.empty() and not self.abort_reason:
            if not await self.ctl.checkpoint():
                return
            sid = queue.get_nowait()
            try:
                await self.stage1(sid)
            except AnalysisCrashed as exc:
                # A crash fails every in-flight song, not only the culprit: retry each once.
                self.consecutive_crashes += 1
                if self.consecutive_crashes >= MAX_CONSECUTIVE_CRASHES:
                    self.abort_reason = (
                        f"Audio analysis keeps crashing ({exc}). Learning was stopped and no songs were marked failed. "
                        "Lower 'Analysis concurrency' in Settings (each worker needs ~1.2 GB RAM), give the container "
                        "more memory, or turn off audio analysis to learn with tags + LLM only.")
                    self.ctl.event(self.abort_reason, level="error")
                    return
                retries = self.retried.get(sid, 0)
                if retries < 1:
                    self.retried[sid] = retries + 1
                    self.ctl.event(f"Analysis worker crashed ({exc}); restarted it and will retry the song.", level="warn")
                    queue.put_nowait(sid)
                else:
                    self._fail(sid, f"Audio analysis crashed twice on this song: {exc}")
                continue
            except Exception as exc:  # noqa: BLE001
                self._fail(sid, str(exc) or exc.__class__.__name__)
                continue
            self.consecutive_crashes = 0
            async with self.batch_lock:
                self.batch.append(sid)
            await self.flush_batch()

    async def fetch_audio(self, sid: str, suffix: Optional[str], path: Path) -> None:
        mode = str(self.st.get("audio_transcode") or "auto")
        if audio.needs_transcode(suffix, mode):
            fmt = str(self.st.get("audio_transcode_format") or "mp3")
            try:
                await self.client.download_transcoded(sid, path, fmt, int(self.st.get("audio_transcode_bitrate") or 320))
            except SubsonicError as exc:
                raise RuntimeError(f"Navidrome could not transcode this {suffix or 'unknown'} file to {fmt}: {exc}") from exc
        else:
            await self.client.download(sid, path)
        problem = audio.sniff_unsupported(str(path))
        if problem:
            raise RuntimeError(problem)

    def _fail(self, sid: str, error: str) -> None:
        log.warning("learning %s failed: %s", sid, error)
        with session_scope() as db:
            s = db.get(Song, sid)
            if s:
                s.status, s.error = "failed", error[:500]
        self.failed += 1
        self._progress()

    async def stage1(self, sid: str) -> None:
        with session_scope() as db:
            s = db.get(Song, sid)
            if not s:
                return
            s.status, s.error = "learning", None
            title, artist, mbid, duration, suffix = s.title, s.artist, s.musicbrainz_id, s.duration, s.suffix
            self.ctl.update(current={"id": s.id, "title": s.title, "artist": s.artist})
        # 1. audio
        if self.use_audio:
            assert self.pool is not None
            with tempfile.TemporaryDirectory(prefix="harmonic-") as td:
                path = Path(td) / "audio"
                await self.fetch_audio(sid, suffix, path)
                result = await self.pool.run(audio.analyze_file, str(path), float(duration) if duration else None, self.use_models)
            with session_scope() as db:
                s = db.get(Song, sid)
                if s:
                    apply_audio(s, result)
        # 2. external APIs (never fail the song)
        tags: list[str] = []
        if self.st.get("musicbrainz_enabled"):
            try:
                tags += await metadata_apis.musicbrainz_tags(title, artist, mbid)
            except Exception as exc:  # noqa: BLE001
                log.info("musicbrainz failed for %s: %s", sid, exc)
        if self.st.get("lastfm_api_key"):
            try:
                tags += [t for t in await metadata_apis.lastfm_tags(title, artist, self.st["lastfm_api_key"]) if t not in tags]
            except Exception as exc:  # noqa: BLE001
                log.info("lastfm failed for %s: %s", sid, exc)
        if tags:
            with session_scope() as db:
                s = db.get(Song, sid)
                if s:
                    s.api_tags = [normalize_tag(t) for t in tags][:15]
                    src = dict(s.sources or {})
                    src["api_tags"] = "api"
                    s.sources = src

    async def flush_batch(self, force: bool = False) -> None:
        async with self.batch_lock:
            if not self.batch or (len(self.batch) < self.batch_size and not force):
                return
            ids, self.batch = self.batch[:], []
        with session_scope() as db:
            songs = list(db.execute(select(Song).where(Song.id.in_(ids))).scalars())
        tags: dict[str, dict[str, Any]] = {}
        if self.backend:
            try:
                tags = await llm_tag_batch(self.backend, self.tag_model, songs)
            except Exception as exc:  # noqa: BLE001
                self.ctl.event(f"LLM tagging failed for a batch ({exc}); kept audio/API data.", level="warn")
        with session_scope() as db:
            for sid in ids:
                s = db.get(Song, sid)
                if not s:
                    continue
                if sid in tags:
                    apply_llm(s, tags[sid])
                fallback_tags(s)
                s.decade = (s.year // 10 * 10) if s.year else None
                s.status, s.error, s.learned_at = "learned", None, utcnow()
                self.done += 1
        self._progress()

    def _progress(self) -> None:
        elapsed = max(time.monotonic() - self.started, 1)
        processed = self.done + self.failed
        rate = processed / elapsed * 60
        total = self.ctl.progress.get("total") or 0
        remaining = max(total - processed, 0)
        self.ctl.update(done=self.done, failed=self.failed, rate=round(rate, 1),
                        eta_seconds=int(remaining / (rate / 60)) if rate > 0 else None)


async def run_learn(ctl: JobControl, params: dict[str, Any]) -> dict[str, Any]:
    return await Learner(ctl, params).run()


def start_learn(song_ids: Optional[list[str]] = None, paused: bool = False) -> int:
    existing = manager.active("learn")
    if existing:
        return existing
    if song_ids:
        with session_scope() as db:
            db.query(Song).filter(Song.id.in_(song_ids)).update({Song.status: "unlearned", Song.error: None}, synchronize_session=False)
    jid = manager.submit("learn", run_learn, {"song_ids": song_ids})
    if paused:
        ctl = manager.controls.get(jid)
        if ctl:
            ctl.pause()
    return jid


def resume_after_restart() -> None:
    """Make learning resumable across restarts."""
    with session_scope() as db:
        db.query(Song).filter(Song.status == "learning").update({Song.status: "unlearned"})
        stale = db.query(Job).filter(Job.status.in_(["queued", "running", "paused"])).all()
        resume: Optional[tuple[bool, Optional[list[str]]]] = None
        for j in stale:
            if j.kind == "learn":
                resume = (j.status == "paused", (j.params or {}).get("song_ids"))
            j.status = "interrupted"
    if resume is not None:
        log.info("Resuming learning job after restart")
        start_learn(resume[1], paused=resume[0])
