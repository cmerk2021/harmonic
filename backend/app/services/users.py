from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..config import config
from ..crypto import decrypt
from ..models import User
from .subsonic import NavidromeClient

# Tests can override the HTTP transport used for Navidrome.
TRANSPORT = None


def client_for(user: User) -> NavidromeClient:
    return NavidromeClient(config.navidrome_url, user.username, decrypt(user.enc_password), transport=TRANSPORT)


def admin_user(db: Session) -> Optional[User]:
    return db.query(User).filter(User.is_admin.is_(True)).order_by(User.last_login.desc()).first()
