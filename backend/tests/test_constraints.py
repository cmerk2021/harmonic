from app.db import session_scope
from app.services.constraints import Constraints, validate


def test_rejects_unknown_and_unlearned(seeded):
    with session_scope() as db:
        r = validate(db, ["1", "999", "6"], Constraints(target_count=3))
        assert not r.ok
        joined = " ".join(r.errors)
        assert "999" in joined and "not learned" in joined


def test_dedupes(seeded):
    with session_scope() as db:
        r = validate(db, ["1", "1", "3"], Constraints(target_count=2))
        assert r.ok and r.ids == ["1", "3"] and r.warnings


def test_target_duration_tolerance(seeded):
    with session_scope() as db:
        # each song 200s -> 5 songs = 1000s = 16.67min
        assert validate(db, ["1", "3", "4", "5", "7"], Constraints(target_minutes=16.5)).ok
        r = validate(db, ["1", "3"], Constraints(target_minutes=16.5))
        assert not r.ok and "Add about" in r.errors[0]


def test_hard_constraints(seeded):
    with session_scope() as db:
        r = validate(db, ["1", "3"], Constraints(target_count=2, bpm_min=100))
        assert not r.ok and "BPM" in " ".join(r.errors)
        r = validate(db, ["1", "3"], Constraints(target_count=2, exclude_genres=["hip hop"]))
        assert not r.ok and "excluded genre" in " ".join(r.errors)
        r = validate(db, ["1", "2", "8"], Constraints(target_count=3, max_per_artist=2))
        assert not r.ok and "per artist" in " ".join(r.errors)
        assert validate(db, ["1", "2", "8"], Constraints(target_count=3, max_per_artist=3)).ok


def test_required_and_forbidden(seeded):
    with session_scope() as db:
        r = validate(db, ["1", "3"], Constraints(required_ids=["5"]))
        assert not r.ok and "Missing" in " ".join(r.errors)
        # originals may be unlearned and are exempt from per-song constraints
        assert validate(db, ["6", "1"], Constraints(required_ids=["6"], bpm_min=100)).ok
        r = validate(db, ["1"], Constraints(forbidden_ids=["1"]))
        assert not r.ok


# ---- duration goals (each seeded song is 200 s) ----
from app.services.constraints import duration_window  # noqa: E402

FIVE = ["1", "3", "4", "5", "7"]  # 1000 s = 16.7 min


def test_min_only(seeded):
    with session_scope() as db:
        assert validate(db, FIVE, Constraints(min_minutes=15)).ok
        r = validate(db, FIVE, Constraints(min_minutes=20))
        assert not r.ok and "at least 20 minutes" in r.errors[0] and "Add about" in r.errors[0]
        # "at least" is not unbounded: way over the minimum is rejected
        r = validate(db, FIVE, Constraints(min_minutes=10))
        assert not r.ok and "Remove about" in r.errors[0]


def test_max_only(seeded):
    with session_scope() as db:
        assert validate(db, FIVE, Constraints(max_minutes=18)).ok
        r = validate(db, FIVE, Constraints(max_minutes=15))
        assert not r.ok and "no more than 15 minutes" in r.errors[0]
        # "no more than" still needs to get reasonably close to the cap
        assert not validate(db, ["1"], Constraints(max_minutes=18)).ok


def test_range(seeded):
    with session_scope() as db:
        assert validate(db, FIVE, Constraints(min_minutes=15, max_minutes=20)).ok
        assert not validate(db, ["1", "3"], Constraints(min_minutes=15, max_minutes=20)).ok
        assert not validate(db, FIVE, Constraints(min_minutes=5, max_minutes=10)).ok


def test_duration_ignores_track_count(seeded):
    with session_scope() as db:
        # any number of tracks is fine when a duration goal is set
        assert validate(db, FIVE, Constraints(min_minutes=15, max_minutes=20, target_count=99)).ok


def test_windows():
    assert duration_window(Constraints(min_minutes=60, max_minutes=120)) == (3600, 7200)
    assert duration_window(Constraints(min_minutes=60)) == (3600, 4500)
    assert duration_window(Constraints(max_minutes=120)) == (5760, 7200)
    assert duration_window(Constraints(target_count=5)) is None
