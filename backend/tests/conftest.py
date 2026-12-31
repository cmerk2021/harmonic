from __future__ import annotations

import json
import os
import tempfile
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest

_tmp = tempfile.mkdtemp(prefix="harmonic-test-")
os.environ["DATA_DIR"] = _tmp
os.environ["NAVIDROME_URL"] = "http://navidrome.test"
os.environ["APP_SECRET"] = "test-secret"

from app.config import config  # noqa: E402

config.data_dir = __import__("pathlib").Path(_tmp)
config.navidrome_url = "http://navidrome.test"
config.app_secret = "test-secret"

from app.db import init_engine, migrate, session_scope  # noqa: E402
from app.models import Base, Song  # noqa: E402
from app.services.musictheory import to_camelot  # noqa: E402


class FakeNavidrome:
    """In-memory Subsonic server. Playlist entries are a list of song ids."""

    def __init__(self) -> None:
        self.users = {"alice": ("pw", True), "bob": ("pw2", False)}
        self.songs: dict[str, dict[str, Any]] = {}
        self.playlists: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, list[tuple[str, str]]]] = []
        self.cover_supported = True
        self.audio: dict[str, bytes] = {}
        self.transcoding = True
        self._n = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        import hashlib

        path = request.url.path
        if path == "/auth/login":
            return httpx.Response(200, json={"token": "jwt"})
        if path.startswith("/api/playlist/") and path.endswith("/image"):
            return httpx.Response(200 if self.cover_supported else 404, json={})
        params = list(request.url.params.multi_items())
        if request.method == "POST" and request.content:
            params += parse_qsl(request.content.decode(), keep_blank_values=True)
        p: dict[str, list[str]] = {}
        for k, v in params:
            p.setdefault(k, []).append(v)
        endpoint = path.rsplit("/", 1)[-1]
        self.calls.append((endpoint, params))
        u, t, s = p.get("u", [""])[0], p.get("t", [""])[0], p.get("s", [""])[0]
        pw = self.users.get(u, (None,))[0]
        if pw is None or hashlib.md5((pw + s).encode()).hexdigest() != t:
            return self.ok({"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}})
        one = lambda k: p.get(k, [None])[0]  # noqa: E731
        if endpoint == "ping":
            return self.ok({})
        if endpoint in ("download", "stream"):
            sid, fmt = one("id"), one("format")
            src = self.audio.get(sid, b"ID3fake-mp3")
            if endpoint == "stream" and fmt and fmt != "raw":
                if not self.transcoding:
                    return self.ok({"status": "failed", "error": {"code": 0, "message": "transcoding unavailable"}})
                return httpx.Response(200, content=b"ID3transcoded-" + fmt.encode(), headers={"content-type": "audio/mpeg"})
            return httpx.Response(200, content=src, headers={"content-type": "application/octet-stream"})
        if endpoint == "getUser":
            return self.ok({"user": {"username": u, "adminRole": self.users[u][1]}})
        if endpoint == "search3":
            off, cnt = int(one("songOffset") or 0), int(one("songCount") or 20)
            songs = list(self.songs.values())[off : off + cnt]
            return self.ok({"searchResult3": {"song": songs}})
        if endpoint == "getPlaylists":
            return self.ok({"playlists": {"playlist": [{"id": k, "name": v["name"], "owner": v["owner"], "songCount": len(v["entries"])} for k, v in self.playlists.items()]}})
        if endpoint == "getPlaylist":
            pl = self.playlists.get(one("id"))
            if not pl:
                return self.ok({"status": "failed", "error": {"code": 70, "message": "not found"}})
            return self.ok({"playlist": {"id": one("id"), "name": pl["name"], "owner": pl["owner"],
                                         "entry": [self.songs.get(i, {"id": i, "title": i}) for i in pl["entries"]]}})
        if endpoint == "createPlaylist":
            ids = p.get("songId", [])
            if one("playlistId"):
                self.playlists[one("playlistId")]["entries"] = list(ids)
                return self.ok({})
            self._n += 1
            pid = f"pl{self._n}"
            self.playlists[pid] = {"name": one("name"), "owner": u, "entries": list(ids), "comment": ""}
            return self.ok({"playlist": {"id": pid, "name": one("name")}})
        if endpoint == "updatePlaylist":
            pl = self.playlists[one("playlistId")]
            idx = sorted({int(x) for x in p.get("songIndexToRemove", [])}, reverse=True)
            for i in idx:
                del pl["entries"][i]
            pl["entries"].extend(p.get("songIdToAdd", []))
            if one("comment") is not None:
                pl["comment"] = one("comment")
            return self.ok({})
        return self.ok({"status": "failed", "error": {"code": 0, "message": f"unsupported {endpoint}"}})

    @staticmethod
    def ok(body: dict[str, Any]) -> httpx.Response:
        data = {"status": "ok", "version": "1.16.1", **body}
        return httpx.Response(200, json={"subsonic-response": data})


@pytest.fixture()
def fake_nd(monkeypatch: pytest.MonkeyPatch) -> FakeNavidrome:
    from app.services import users

    nd = FakeNavidrome()
    monkeypatch.setattr(users, "TRANSPORT", httpx.MockTransport(nd.handler))
    return nd


@pytest.fixture()
def db_engine():  # type: ignore[no-untyped-def]
    import uuid

    eng = init_engine(f"sqlite:///{_tmp}/test-{uuid.uuid4().hex}.db")
    migrate()
    yield eng
    Base.metadata.drop_all(eng)


def mk_song(i: int | str, **kw: Any) -> Song:
    key, scale = kw.pop("key", "A"), kw.pop("scale", "minor")
    d = dict(id=str(i), title=f"Song {i}", artist=kw.pop("artist", f"Artist {i}"), album="Album", duration=kw.pop("duration", 200),
             status=kw.pop("status", "learned"), bpm=kw.pop("bpm", 120.0), key=key, scale=scale, camelot=to_camelot(key, scale),
             energy=kw.pop("energy", 0.5), genres=kw.pop("genres", ["house"]), subgenres=kw.pop("subgenres", []), moods=kw.pop("moods", ["happy"]),
             tag_genres=kw.pop("tag_genres", []), year=kw.pop("year", 2010), api_tags=[], classifier={}, sources={})
    d.update(kw)
    d["decade"] = d["year"] // 10 * 10 if d.get("year") else None
    return Song(**d)


@pytest.fixture()
def seeded(db_engine):  # type: ignore[no-untyped-def]
    with session_scope() as db:
        db.add_all([
            mk_song(1, bpm=124, energy=0.7, genres=["house"], moods=["euphoric", "happy"], artist="Daft"),
            mk_song(2, bpm=126, energy=0.75, genres=["house"], subgenres=["deep house"], moods=["groovy"], artist="Daft"),
            mk_song(3, bpm=90, energy=0.3, genres=["hip hop"], moods=["chill"], key="C", scale="major", year=1995),
            mk_song(4, bpm=170, energy=0.9, genres=["drum and bass"], moods=["aggressive"], artist="Pendulum"),
            mk_song(5, bpm=100, energy=0.2, genres=["jazz"], moods=["relaxed", "chill"], year=1965),
            mk_song(6, status="unlearned", bpm=None, energy=None, genres=[], moods=[]),
            mk_song(7, bpm=122, energy=0.6, genres=["house"], moods=["happy"], artist="Kaskade", key="E", scale="minor"),
            mk_song(8, bpm=128, energy=0.8, genres=["techno"], moods=["dark"], artist="Daft"),
        ])
    return None


class ScriptedLLM:
    """Fake ChatBackend: each script step is either a list of (tool, args) calls or a text reply."""

    def __init__(self, script: list[Any]):
        self.script = list(script)
        self.seen: list[list[dict[str, Any]]] = []

    async def chat(self, messages, *, tools=None, json_mode=False, model=None, temperature=None):  # type: ignore[no-untyped-def]
        self.seen.append([dict(m) for m in messages])
        step = self.script.pop(0) if self.script else "I give up"
        if callable(step):
            step = step(messages)
        if isinstance(step, str):
            return {"role": "assistant", "content": step}
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{len(self.seen)}_{i}", "type": "function", "function": {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}}
            for i, (n, a) in enumerate(step)]}
