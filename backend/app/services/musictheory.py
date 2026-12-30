"""Camelot wheel, similarity and transition-quality scoring."""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Iterable, Optional, Sequence

_NOTE_INDEX = {
    "C": 0, "B#": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "Fb": 4, "F": 5, "E#": 5,
    "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11, "Cb": 11,
}
# Camelot number per pitch class.
_MAJOR = {0: 8, 7: 9, 2: 10, 9: 11, 4: 12, 11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7}
_MINOR = {9: 8, 4: 9, 11: 10, 6: 11, 1: 12, 8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7}


def to_camelot(key: Optional[str], scale: Optional[str]) -> Optional[str]:
    if not key or not scale:
        return None
    pc = _NOTE_INDEX.get(key.strip())
    if pc is None:
        return None
    s = scale.strip().lower()
    if s.startswith("maj"):
        return f"{_MAJOR[pc]}B"
    if s.startswith("min"):
        return f"{_MINOR[pc]}A"
    return None


def parse_camelot(code: Optional[str]) -> Optional[tuple[int, str]]:
    if not code:
        return None
    code = code.strip().upper()
    try:
        num, letter = int(code[:-1]), code[-1]
    except ValueError:
        return None
    if not 1 <= num <= 12 or letter not in ("A", "B"):
        return None
    return num, letter


def camelot_distance(a: Optional[str], b: Optional[str]) -> Optional[int]:
    """Steps on the wheel. Same key=0; ±1 number or relative maj/min=1; etc."""
    pa, pb = parse_camelot(a), parse_camelot(b)
    if not pa or not pb:
        return None
    d = abs(pa[0] - pb[0]) % 12
    d = min(d, 12 - d)
    return d + (0 if pa[1] == pb[1] else 1)


def camelot_compatible(a: Optional[str], b: Optional[str]) -> bool:
    """Classic harmonic mixing rule: same, ±1 on the same ring, or relative major/minor."""
    d = camelot_distance(a, b)
    return d is not None and d <= 1


def camelot_neighbors(code: str) -> list[str]:
    p = parse_camelot(code)
    if not p:
        return []
    n, l = p
    up = n % 12 + 1
    down = (n - 2) % 12 + 1
    other = "B" if l == "A" else "A"
    return [f"{n}{l}", f"{up}{l}", f"{down}{l}", f"{n}{other}"]


def bpm_delta(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """BPM difference allowing deliberate half/double-time moves."""
    if not a or not b:
        return None
    return min(abs(a - b), abs(a * 2 - b), abs(a - b * 2))


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa = {x.lower() for x in a or []}
    sb = {x.lower() for x in b or []}
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def similarity_distance(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Weighted distance (lower = more similar). Fields missing count as neutral 0.5."""
    parts: list[tuple[float, float]] = []
    bd = bpm_delta(a.get("bpm"), b.get("bpm"))
    parts.append((1.0, min(bd / 30.0, 1.0) if bd is not None else 0.5))
    cd = camelot_distance(a.get("camelot"), b.get("camelot"))
    parts.append((0.6, min(cd / 6.0, 1.0) if cd is not None else 0.5))
    if a.get("energy") is not None and b.get("energy") is not None:
        parts.append((1.2, abs(a["energy"] - b["energy"])))
    else:
        parts.append((1.2, 0.5))
    if a.get("valence") is not None and b.get("valence") is not None:
        parts.append((0.6, abs(a["valence"] - b["valence"])))
    parts.append((1.2, 1 - jaccard(a.get("moods") or [], b.get("moods") or [])))
    parts.append((1.6, 1 - jaccard((a.get("genres") or []) + (a.get("subgenres") or []), (b.get("genres") or []) + (b.get("subgenres") or []))))
    if a.get("decade") and b.get("decade"):
        parts.append((0.4, min(abs(a["decade"] - b["decade"]) / 30.0, 1.0)))
    total_w = sum(w for w, _ in parts)
    return sum(w * v for w, v in parts) / total_w


@dataclass
class Thresholds:
    max_bpm_delta: float = 12.0
    max_camelot: int = 2
    max_energy_delta: float = 0.35
    min_genre_overlap: float = 0.0


@dataclass
class Transition:
    index: int  # transition between position index and index+1
    from_id: str
    to_id: str
    bpm_delta: Optional[float]
    camelot_distance: Optional[int]
    energy_delta: Optional[float]
    genre_overlap: float
    same_artist: bool
    score: float  # 0..1 (1 = perfect)
    problems: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def score_transition(i: int, a: dict[str, Any], b: dict[str, Any], th: Thresholds) -> Transition:
    bd = bpm_delta(a.get("bpm"), b.get("bpm"))
    cd = camelot_distance(a.get("camelot"), b.get("camelot"))
    ed = abs(a["energy"] - b["energy"]) if a.get("energy") is not None and b.get("energy") is not None else None
    go = jaccard((a.get("genres") or []) + (a.get("subgenres") or []), (b.get("genres") or []) + (b.get("subgenres") or []))
    same_artist = bool(a.get("artist")) and (a.get("artist") or "").lower() == (b.get("artist") or "").lower()
    problems: list[str] = []
    if bd is not None and bd > th.max_bpm_delta:
        problems.append(f"BPM jump of {bd:.0f}")
    if cd is not None and cd > th.max_camelot:
        problems.append(f"key clash ({a.get('camelot')} → {b.get('camelot')})")
    if ed is not None and ed > th.max_energy_delta:
        problems.append(f"energy jump of {ed:.2f}")
    if th.min_genre_overlap > 0 and go < th.min_genre_overlap:
        problems.append("genre change")
    if same_artist:
        problems.append("same artist back-to-back")
    s_b = 1 - min((bd or 0) / (th.max_bpm_delta * 2), 1)
    s_c = 1 - min((cd or 0) / 6, 1)
    s_e = 1 - min((ed or 0) / (th.max_energy_delta * 2), 1)
    score = round(0.35 * s_b + 0.25 * s_c + 0.25 * s_e + 0.15 * go - (0.2 if same_artist else 0), 3)
    return Transition(i, a.get("id", ""), b.get("id", ""), bd, cd, ed, round(go, 3), same_artist, max(score, 0.0), problems)


def score_order(songs: Sequence[dict[str, Any]], th: Thresholds) -> tuple[float, list[Transition]]:
    trans = [score_transition(i, songs[i], songs[i + 1], th) for i in range(len(songs) - 1)]
    overall = sum(t.score for t in trans) / len(trans) if trans else 1.0
    return round(overall, 3), trans


def bad_transitions(trans: Sequence[Transition]) -> list[Transition]:
    return [t for t in trans if t.problems]
