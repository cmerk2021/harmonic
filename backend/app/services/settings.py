"""Admin-configurable settings stored in the DB, with env defaults. Secrets are encrypted."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..config import config
from ..crypto import decrypt, encrypt, mask
from ..models import Setting

SECRET_KEYS = {"llm_api_key", "image_api_key", "lastfm_api_key"}

DEFAULTS: dict[str, Any] = {
    "llm_base_url": "",
    "llm_api_key": "",
    "llm_model": "",
    "tagging_model": "",
    "llm_temperature": 0.7,
    "max_tool_rounds": 15,
    "tag_batch_size": 8,
    "learn_concurrency": 2,
    "sync_interval_hours": 6,
    "lastfm_api_key": "",
    "musicbrainz_enabled": True,
    "cover_mode": "svg",  # svg | image
    "image_base_url": "",
    "image_api_key": "",
    "image_model": "gpt-image-1",
    "max_per_artist": 2,
    "edit_max_add": 25,
    "learned_warning_pct": 30,
    "transition_max_bpm_delta": 12.0,
    "transition_max_camelot": 2,
    "transition_max_energy_delta": 0.35,
    "transition_min_genre_overlap": 0.0,
    "flow_retries": 2,
    "audio_analysis_enabled": True,
    # How audio is fetched for analysis: "auto" = original file for formats Essentia decodes
    # reliably, Navidrome transcode for everything else; "always" = always transcode; "never" = always original.
    "audio_transcode": "auto",
    "audio_transcode_format": "mp3",
    "audio_transcode_bitrate": 320,
}


def _env_default(key: str) -> Any:
    return {
        "llm_base_url": config.llm_base_url,
        "llm_api_key": config.llm_api_key,
        "llm_model": config.llm_model,
    }.get(key)


def get_all(db: Session) -> dict[str, Any]:
    out = dict(DEFAULTS)
    for k in ("llm_base_url", "llm_api_key", "llm_model"):
        if _env_default(k):
            out[k] = _env_default(k)
    for row in db.query(Setting).all():
        if row.key not in DEFAULTS:
            continue
        val = row.value
        if row.key in SECRET_KEYS and isinstance(val, str) and val:
            try:
                val = decrypt(val)
            except ValueError:
                val = ""
        if val is None or val == "":
            if row.key in SECRET_KEYS or row.key in ("llm_base_url", "llm_model"):
                # empty stored value -> keep env default
                continue
        out[row.key] = val
    return out


def get(db: Session, key: str) -> Any:
    return get_all(db)[key]


def update(db: Session, values: dict[str, Any]) -> None:
    for k, v in values.items():
        if k not in DEFAULTS:
            continue
        if k in SECRET_KEYS:
            if v is None or (isinstance(v, str) and "••••" in v):
                continue  # masked value echoed back; unchanged
            v = encrypt(v) if v else ""
        else:
            default = DEFAULTS[k]
            if v is None or (v == "" and not isinstance(default, str)):
                continue
            if isinstance(default, bool):
                v = bool(v)
            elif isinstance(default, int) and not isinstance(default, bool):
                v = int(v)
            elif isinstance(default, float):
                v = float(v)
        row = db.get(Setting, k)
        if row is None:
            db.add(Setting(key=k, value=v))
        else:
            row.value = v
    db.commit()


def public_view(db: Session) -> dict[str, Any]:
    vals = get_all(db)
    for k in SECRET_KEYS:
        vals[k] = mask(vals.get(k))
    return vals


def set_internal(db: Session, key: str, value: Any) -> None:
    """Internal (non-admin-editable) state such as last sync time."""
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value))
    else:
        row.value = value
    db.commit()


def get_internal(db: Session, key: str, default: Any = None) -> Any:
    row = db.get(Setting, key)
    return row.value if row else default
