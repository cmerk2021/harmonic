from __future__ import annotations

from typing import Optional

from fastapi import Cookie, Depends, HTTPException
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner
from sqlalchemy.orm import Session

from .crypto import app_secret
from .db import get_db
from .models import User

COOKIE = "harmonic_session"
MAX_AGE = 60 * 60 * 24 * 30


def signer() -> TimestampSigner:
    return TimestampSigner(app_secret(), salt="harmonic-session")


def make_session(user_id: int) -> str:
    return signer().sign(str(user_id)).decode()


def current_user(harmonic_session: Optional[str] = Cookie(default=None), db: Session = Depends(get_db)) -> User:
    if not harmonic_session:
        raise HTTPException(401, "Not logged in")
    try:
        uid = int(signer().unsign(harmonic_session, max_age=MAX_AGE).decode())
    except (BadSignature, SignatureExpired, ValueError):
        raise HTTPException(401, "Session expired")
    user = db.get(User, uid)
    if not user:
        raise HTTPException(401, "Unknown user")
    return user


def admin_required(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Admin only")
    return user
