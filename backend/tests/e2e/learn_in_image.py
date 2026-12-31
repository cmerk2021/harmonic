"""CI smoke test (not collected by pytest): run the real Learner (real Essentia, real spawn pool) against a fake Navidrome serving real audio."""
import asyncio, os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["NAVIDROME_URL"] = "http://nd"
sys.path.insert(0, "/app")
from app.config import config
config.data_dir = Path(os.environ["DATA_DIR"]); config.navidrome_url = "http://nd"
from app.crypto import encrypt
from app.db import init_engine, migrate, session_scope
from app.models import Song, User
from app.services import enrich, settings as st
from app.services.jobs import JobControl, manager
from app.services.subsonic import NavidromeClient

FILES = {"a": "/w/audio.mp3", "b": "/w/long.mp3", "c": "/w/audio.mp3", "d": "/w/long.mp3", "bad": "/w/garbage.bin",
         "op": "/w/audio.opus"}
# Fake Navidrome transcoder: serves the mp3 rendition of the opus file, as `stream?format=mp3` would.
TRANSCODED = {"op": "/w/audio_from_opus.mp3"}
CALLS = []

async def fake_download(self, song_id, dest, max_bytes=0):
    CALLS.append(("download", song_id)); dest.write_bytes(Path(FILES[song_id]).read_bytes()); return dest

async def fake_transcoded(self, song_id, dest, fmt="mp3", bitrate=320, max_bytes=0):
    CALLS.append((f"stream:{fmt}", song_id)); dest.write_bytes(Path(TRANSCODED.get(song_id, FILES[song_id])).read_bytes()); return dest

NavidromeClient.download = fake_download
NavidromeClient.download_transcoded = fake_transcoded

async def main():
    init_engine(f"sqlite:///{config.data_dir}/t.db"); migrate()
    with session_scope() as db:
        db.add(User(username="admin", enc_password=encrypt("x"), is_admin=True))
        for sid, f in FILES.items():
            db.add(Song(id=sid, title=sid, artist="x", album="y", duration=240 if "audio" in f else 1200, status="unlearned",
                        suffix=Path(f).suffix.lstrip(".") or None,
                        moods=[], genres=[], subgenres=[], api_tags=[], classifier={}, sources={}, tag_genres=[]))
    with session_scope() as db:
        st.update(db, {"musicbrainz_enabled": False, "learn_concurrency": int(os.environ.get("CONC", "2"))})
    ctl = JobControl(manager.create("learn", {}))
    try:
        res = await enrich.Learner(ctl, {}).run()
        print("RESULT run:", res, flush=True)
    except Exception as e:
        print("RESULT aborted:", str(e)[:160], flush=True)
    for e in ctl.events:
        print("RESULT event:", e["text"][:170], flush=True)
    print("RESULT calls:", sorted(CALLS), flush=True)
    with session_scope() as db:
        for s in db.query(Song).order_by(Song.id):
            print(f"RESULT song {s.id}: {s.status} bpm={s.bpm} key={s.camelot} energy={s.energy} moods={s.moods} err={(s.error or '')[:80]}", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
