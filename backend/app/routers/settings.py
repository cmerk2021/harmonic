from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_required
from ..models import User
from ..services import settings as settings_svc
from ..services.llm import LLMSettings, OpenAIBackend, test_connection

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def get_settings(db: Session = Depends(get_db), user: User = Depends(admin_required)) -> dict:
    return settings_svc.public_view(db)


@router.put("")
def put_settings(body: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(admin_required)) -> dict:
    settings_svc.update(db, body)
    return settings_svc.public_view(db)


@router.post("/test-llm")
async def test_llm(body: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(admin_required)) -> dict:
    """Test with stored settings overlaid by unsaved form values (masked secrets ignored)."""
    st = settings_svc.get_all(db)
    for k, v in body.items():
        if k in st and v is not None and not (isinstance(v, str) and "••••" in v):
            st[k] = v
    try:
        backend = OpenAIBackend(LLMSettings.from_settings(st))
    except Exception as exc:  # noqa: BLE001
        return {"chat": False, "tools": False, "message": str(exc)}
    res = await test_connection(backend)
    if st.get("tagging_model") and res.get("chat"):
        try:
            await backend.chat([{"role": "user", "content": "Say ok"}], model=st["tagging_model"], temperature=0)
            res["tagging_model"] = "ok"
        except Exception as exc:  # noqa: BLE001
            res["tagging_model"] = f"failed: {exc}"
    return res
