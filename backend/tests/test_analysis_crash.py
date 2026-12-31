"""v1.0.1 bug: one crashed Essentia worker broke the process pool, failing every song after it."""
import multiprocessing
from concurrent.futures import ProcessPoolExecutor

import pytest

from app.crypto import encrypt
from app.db import session_scope
from app.models import Song, User
from app.services import audio, enrich
from app.services.jobs import JobControl, manager

from . import crashy
from .conftest import mk_song


@pytest.fixture()
def learn_env(db_engine, fake_nd, monkeypatch, tmp_path):
    mode = tmp_path / "mode"
    monkeypatch.setenv("HARMONIC_CRASH_MODE_FILE", str(mode))
    monkeypatch.setattr(audio, "available", lambda: True)
    monkeypatch.setattr(audio, "analyze_file", crashy.analyze)
    monkeypatch.setattr(enrich, "POOL_FACTORY", lambda n: ProcessPoolExecutor(n, mp_context=multiprocessing.get_context("spawn")))

    async def fake_download(self, song_id, dest, max_bytes=0):
        dest.write_bytes(b"audio")
        return dest

    from app.services.subsonic import NavidromeClient
    monkeypatch.setattr(NavidromeClient, "download", fake_download)
    with session_scope() as db:
        db.add(User(username="alice", enc_password=encrypt("pw"), is_admin=True))
        for i in range(6):
            db.add(mk_song(i, status="unlearned", bpm=None, energy=None, genres=[], moods=[]))
    from app.services import settings as st
    with session_scope() as db:
        st.update(db, {"musicbrainz_enabled": False, "learn_concurrency": 2, "audio_analysis_enabled": True})
    return mode, tmp_path


def statuses():
    with session_scope() as db:
        return sorted((s.id, s.status) for s in db.query(Song).all())


async def run_learn():
    ctl = JobControl(manager.create("learn", {}))
    return ctl, await enrich.Learner(ctl, {}).run()


async def test_single_crash_recovers_and_all_songs_learn(learn_env):
    mode, tmp = learn_env
    mode.write_text(f"once:{tmp / 'crashed'}")
    ctl, res = await run_learn()
    assert res == {"learned": 6, "failed": 0}
    assert all(st == "learned" for _, st in statuses())
    assert any("restarted it and will retry" in e["text"] for e in ctl.events)


async def test_persistent_crash_aborts_without_failing_songs(learn_env):
    mode, _ = learn_env
    mode.write_text("always")
    with pytest.raises(RuntimeError, match="keeps crashing.*code -9.*out of memory"):
        await run_learn()
    # Nothing is permanently marked failed; songs go back to unlearned so a later run can pick them up.
    assert all(st == "unlearned" for _, st in statuses())


async def test_normal_errors_still_fail_only_that_song(learn_env):
    mode, _ = learn_env
    mode.write_text("error")
    _, res = await run_learn()
    assert res == {"learned": 0, "failed": 6}
    with session_scope() as db:
        assert {s.error for s in db.query(Song).all()} == {"Audio too short or could not be decoded"}


def test_safe_concurrency():
    assert enrich.safe_concurrency(8, None) == 8          # unknown memory: trust the setting
    assert enrich.safe_concurrency(8, 64000) == 8
    assert enrich.safe_concurrency(16, 8000) == 5         # (8000-400)//1300
    assert enrich.safe_concurrency(4, 1000) == 1          # never below 1
    assert isinstance(enrich.available_memory_mb(), (int, type(None)))
