from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import Song, User
from ..services import library

router = APIRouter(prefix="/api", tags=["presets"])
PRESETS_FILE = Path(__file__).resolve().parent.parent / "data" / "presets.json"


def build_presets(db: Session) -> list[dict[str, Any]]:
    data = json.loads(PRESETS_FILE.read_text())
    out: list[dict[str, Any]] = list(data["static"])
    decades = sorted({d for (d,) in db.execute(select(Song.decade).where(Song.decade.isnot(None), Song.removed.is_(False), Song.decade >= 1950))})
    et = data["era_template"]
    for d in decades:
        label = f"{d}s" if d >= 2000 else f"{str(d)[2:]}s"
        out.append({"id": f"era-{d}", "category": et["category"], "title": f"The {label}", "emoji": et["emoji"], "subtitle": f"{d}–{d + 9}",
                    "params": {"description": et["description"].format(label=label), "year_min": d, "year_max": d + 9,
                               "target_minutes": et["target_minutes"], "discovery": et["discovery"]}})
    gt = data["genre_template"]
    for g, n in library.facet(db, "genres", limit=12):
        out.append({"id": f"genre-{g}", "category": gt["category"], "title": g.title(), "emoji": gt["emoji"], "subtitle": f"{n} learned songs",
                    "params": {"description": gt["description"].format(genre=g), "include_genres": [g],
                               "target_minutes": gt["target_minutes"], "discovery": gt["discovery"]}})
    return out


@router.get("/presets")
def presets(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return {"presets": build_presets(db)}
