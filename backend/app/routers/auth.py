from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import config
from ..crypto import encrypt
from ..db import get_db
from ..deps import COOKIE, MAX_AGE, current_user, make_session
from ..models import User, utcnow
from ..services import users as users_svc
from ..services.subsonic import AuthError, NavidromeClient, SubsonicError

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(body: LoginIn, response: Response, db: Session = Depends(get_db)) -> dict:
    if not config.navidrome_url:
        raise HTTPException(503, "NAVIDROME_URL is not configured")
    client = NavidromeClient(config.navidrome_url, body.username.strip(), body.password, transport=users_svc.TRANSPORT, retries=0)
    try:
        await client.ping()
        info = await client.get_user()
    except AuthError:
        raise HTTPException(401, "Wrong username or password")
    except SubsonicError as exc:
        raise HTTPException(502, str(exc))
    user = db.query(User).filter(User.username == body.username.strip()).first()
    if not user:
        user = User(username=body.username.strip(), enc_password="")
        db.add(user)
    user.enc_password = encrypt(body.password)
    user.is_admin = bool(info.get("adminRole"))
    user.last_login = utcnow()
    db.commit()
    response.set_cookie(COOKIE, make_session(user.id), max_age=MAX_AGE, httponly=True, samesite="lax", secure=False, path="/")
    first_stats = user.stats_synced_at is None
    if first_stats:
        import asyncio

        asyncio.create_task(_safe_stats(user.id))
    return {"username": user.username, "is_admin": user.is_admin}


async def _safe_stats(uid: int) -> None:
    from ..services.sync import sync_user_stats

    try:
        await sync_user_stats(uid)
    except Exception:  # noqa: BLE001
        pass


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"username": user.username, "is_admin": user.is_admin}
