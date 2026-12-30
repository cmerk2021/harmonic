from app.db import session_scope
from app.models import User, UserSongStat
from app.services import library


def ids(rows):
    return sorted(s.id for s in rows)


def test_learned_only_by_default(seeded):
    with session_scope() as db:
        assert "6" not in ids(library.search_songs(db, limit=100))
        assert "6" in ids(library.search_songs(db, learned_only=False, limit=100))


def test_filters(seeded):
    with session_scope() as db:
        assert ids(library.search_songs(db, genres=["house"])) == ["1", "2", "7"]
        assert ids(library.search_songs(db, genres=["deep house"])) == ["2"]
        assert ids(library.search_songs(db, exclude_genres=["house"], limit=100)) == ["3", "4", "5", "8"]
        assert ids(library.search_songs(db, moods=["chill"])) == ["3", "5"]
        assert ids(library.search_songs(db, bpm_min=120, bpm_max=126)) == ["1", "2", "7"]
        assert ids(library.search_songs(db, energy_min=0.7)) == ["1", "2", "4", "8"]
        assert ids(library.search_songs(db, year_max=1999)) == ["3", "5"]
        assert ids(library.search_songs(db, key="8b")) == ["3"]
        assert ids(library.search_songs(db, artist="daft")) == ["1", "2", "8"]
        assert ids(library.search_songs(db, genres=["house"], exclude_ids=["1"])) == ["2", "7"]
        assert len(library.search_songs(db, limit=2)) == 2
        assert ids(library.search_songs(db, query="Song 4")) == ["4"]


def test_sort_and_seed(seeded):
    with session_scope() as db:
        r = library.search_songs(db, sort="bpm", limit=100)
        assert [s.bpm for s in r] == sorted(s.bpm for s in r)
        a = [s.id for s in library.search_songs(db, seed=7, limit=100)]
        b = [s.id for s in library.search_songs(db, seed=7, limit=100)]
        assert a == b


def test_play_filters_per_user(seeded):
    with session_scope() as db:
        u = User(username="u", enc_password="x")
        db.add(u)
        db.flush()
        db.add(UserSongStat(user_id=u.id, song_id="1", play_count=50, starred=True))
        db.add(UserSongStat(user_id=u.id, song_id="2", play_count=3))
        db.flush()
        assert ids(library.search_songs(db, u.id, min_plays=10)) == ["1"]
        assert "1" not in ids(library.search_songs(db, u.id, max_plays=0, limit=100))
        assert ids(library.search_songs(db, u.id, starred=True)) == ["1"]
        assert [s.id for s in library.search_songs(db, u.id, sort="plays_desc", limit=2)] == ["1", "2"]
