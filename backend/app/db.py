from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
SessionLocal: sessionmaker[Session] = sessionmaker(expire_on_commit=False)


def init_engine(url: str) -> Engine:
    global _engine
    _engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30}, future=True)

    @event.listens_for(_engine, "connect")
    def _pragma(dbapi_conn, _rec):  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

    SessionLocal.configure(bind=_engine)
    return _engine


def engine() -> Engine:
    assert _engine is not None, "DB not initialised"
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


# ---- Versioned migrations -------------------------------------------------
# Each migration is a callable receiving a connection. Version 1 creates the
# initial schema from the models; later versions append ALTERs.

def _m1(conn) -> None:  # type: ignore[no-untyped-def]
    from . import models  # noqa: F401  (register tables)
    Base.metadata.create_all(conn)


MIGRATIONS = [_m1]


def migrate() -> None:
    eng = engine()
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"))
        row = conn.execute(text("SELECT version FROM schema_version")).fetchone()
        current = row[0] if row else 0
        if row is None:
            conn.execute(text("INSERT INTO schema_version (version) VALUES (0)"))
        for i, mig in enumerate(MIGRATIONS, start=1):
            if i > current:
                log.info("Applying migration %s", i)
                mig(conn)
                conn.execute(text("UPDATE schema_version SET version=:v"), {"v": i})
