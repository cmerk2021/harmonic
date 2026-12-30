from app.services.musictheory import (Thresholds, bpm_delta, camelot_compatible, camelot_distance, camelot_neighbors, score_order,
                                      to_camelot)


def test_to_camelot():
    assert to_camelot("A", "minor") == "8A"
    assert to_camelot("C", "major") == "8B"
    assert to_camelot("F#", "minor") == "11A"
    assert to_camelot("Gb", "minor") == "11A"
    assert to_camelot("B", "major") == "1B"
    assert to_camelot("X", "major") is None


def test_compatibility():
    assert camelot_compatible("8A", "8A")
    assert camelot_compatible("8A", "9A")
    assert camelot_compatible("12A", "1A")  # wraps
    assert camelot_compatible("8A", "8B")  # relative major
    assert not camelot_compatible("8A", "9B")
    assert not camelot_compatible("8A", "3A")
    assert camelot_distance("1A", "7A") == 6
    assert camelot_distance("8A", None) is None
    assert set(camelot_neighbors("1A")) == {"1A", "2A", "12A", "1B"}


def test_bpm_half_double_time():
    assert bpm_delta(85, 170) == 0
    assert bpm_delta(120, 126) == 6


def test_transition_scoring_flags_bad_ones():
    th = Thresholds(max_bpm_delta=10, max_camelot=2, max_energy_delta=0.3)
    seq = [
        {"id": "a", "artist": "X", "bpm": 120, "camelot": "8A", "energy": 0.5, "genres": ["house"]},
        {"id": "b", "artist": "Y", "bpm": 122, "camelot": "9A", "energy": 0.55, "genres": ["house"]},
        {"id": "c", "artist": "Y", "bpm": 150, "camelot": "3B", "energy": 0.95, "genres": ["metal"]},
    ]
    overall, trans = score_order(seq, th)
    assert trans[0].problems == []
    assert trans[0].score > 0.9
    probs = " ".join(trans[1].problems)
    assert "BPM jump" in probs and "key clash" in probs and "energy jump" in probs and "same artist" in probs
    assert trans[1].score < trans[0].score
    assert 0 <= overall <= 1
