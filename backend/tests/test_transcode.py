"""v1.0.2 bug: Opus libraries failed ('Unsupported codec') and could crash the decoder.
Non-native formats are now transcoded by Navidrome before analysis."""
import pytest

from app.crypto import encrypt
from app.db import session_scope
from app.models import Song, User
from app.services import audio, enrich
from app.services import settings as st
from app.services.jobs import JobControl, manager

from .conftest import mk_song

OPUS = b"OggS\x00\x02" + b"\x00" * 20 + b"OpusHead\x01\x02"


def test_needs_transcode():
    assert audio.needs_transcode("opus") and audio.needs_transcode("ogg") and audio.needs_transcode(None)
    assert audio.needs_transcode("wma") and audio.needs_transcode("ape")
    assert not audio.needs_transcode("mp3") and not audio.needs_transcode("FLAC") and not audio.needs_transcode(".m4a")
    assert audio.needs_transcode("flac", "always") and not audio.needs_transcode("opus", "never")


def test_sniff(tmp_path):
    p = tmp_path / "a"
    p.write_bytes(OPUS)
    assert "Opus" in audio.sniff_unsupported(str(p))
    p.write_bytes(b'{"subsonic-response":{}}')
    assert "error page" in audio.sniff_unsupported(str(p))
    p.write_bytes(b"ID3\x03 mp3 data")
    assert audio.sniff_unsupported(str(p)) is None


@pytest.fixture()
def env(db_engine, fake_nd, monkeypatch):
    seen: dict[str, bytes] = {}

    def fake_analyze(path, duration=None, use_models=True):
        data = open(path, "rb").read()
        seen[path.split("/")[-2]] = data
        return {"bpm": 100.0, "key": "C", "scale": "major", "energy": 0.4}

    monkeypatch.setattr(audio, "available", lambda: True)
    monkeypatch.setattr(enrich.AnalysisPool, "run", lambda self, fn, *a: _direct(fake_analyze, *a))
    with session_scope() as db:
        db.add(User(username="alice", enc_password=encrypt("pw"), is_admin=True))
        db.add(mk_song("op", suffix="opus", status="unlearned"))
        db.add(mk_song("mp", suffix="mp3", status="unlearned"))
    with session_scope() as db:
        st.update(db, {"musicbrainz_enabled": False})
    fake_nd.audio = {"op": OPUS, "mp": b"ID3original"}
    return fake_nd


async def _direct(fn, *a):
    return fn(*a)


async def learn():
    ctl = JobControl(manager.create("learn", {}))
    return await enrich.Learner(ctl, {}).run()


def calls(nd):
    return [(ep, dict(p).get("format")) for ep, p in nd.calls if ep in ("download", "stream")]


async def test_opus_is_transcoded_mp3_is_not(env):
    res = await learn()
    assert res == {"learned": 2, "failed": 0}
    c = calls(env)
    assert ("stream", "mp3") in c          # opus -> transcoded
    assert ("download", None) in c          # mp3 -> original file
    assert len(c) == 2
    stream = [p for ep, p in env.calls if ep == "stream"][0]
    assert ("maxBitRate", "320") in stream


async def test_transcoding_unavailable_fails_song_cleanly(env):
    env.transcoding = False
    res = await learn()
    assert res == {"learned": 1, "failed": 1}
    with session_scope() as db:
        err = db.get(Song, "op").error
    assert "could not transcode this opus file to mp3" in err and "transcoding unavailable" in err


async def test_server_returns_untranscoded_opus_is_caught_before_essentia(env, monkeypatch):
    # e.g. Navidrome has no matching transcoding configured and silently sends the raw file
    async def raw(self, song_id, dest, fmt="mp3", bitrate=320, max_bytes=0):
        dest.write_bytes(OPUS)
        return dest

    from app.services.subsonic import NavidromeClient
    monkeypatch.setattr(NavidromeClient, "download_transcoded", raw)
    res = await learn()
    assert res == {"learned": 1, "failed": 1}
    with session_scope() as db:
        assert "Opus" in db.get(Song, "op").error and "Transcodings" in db.get(Song, "op").error


async def test_mode_always_and_never(env):
    with session_scope() as db:
        st.update(db, {"audio_transcode": "always"})
    await learn()
    assert all(ep == "stream" for ep, _ in calls(env))
