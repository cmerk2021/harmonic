from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    enc_password: Mapped[str] = mapped_column(Text)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    stats_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)


class Song(Base):
    __tablename__ = "songs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # navidrome id
    title: Mapped[str] = mapped_column(String(512), default="", index=True)
    artist: Mapped[str] = mapped_column(String(512), default="", index=True)
    artist_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    album: Mapped[str] = mapped_column(String(512), default="")
    album_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    album_artist: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    track: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    disc: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    duration: Mapped[int] = mapped_column(Integer, default=0)
    tag_genres: Mapped[list] = mapped_column(JSON, default=list)
    suffix: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    bitrate: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    play_count: Mapped[int] = mapped_column(Integer, default=0)  # from sync user (admin)
    last_played: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    rating: Mapped[int] = mapped_column(Integer, default=0)
    cover_art: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    musicbrainz_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    removed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # --- learning state
    status: Mapped[str] = mapped_column(String(16), default="unlearned", index=True)  # unlearned|learning|learned|failed
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    learned_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # --- enrichment
    bpm: Mapped[Optional[float]] = mapped_column(Float, nullable=True, index=True)
    key: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    scale: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    camelot: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    energy: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    danceability: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    valence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    loudness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    instrumentalness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    moods: Mapped[list] = mapped_column(JSON, default=list)
    genres: Mapped[list] = mapped_column(JSON, default=list)
    subgenres: Mapped[list] = mapped_column(JSON, default=list)
    api_tags: Mapped[list] = mapped_column(JSON, default=list)
    classifier: Mapped[dict] = mapped_column(JSON, default=dict)
    vibe_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decade: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    language: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    sources: Mapped[dict] = mapped_column(JSON, default=dict)


class UserSongStat(Base):
    __tablename__ = "user_song_stats"
    __table_args__ = (UniqueConstraint("user_id", "song_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    song_id: Mapped[str] = mapped_column(String(64), index=True)
    play_count: Mapped[int] = mapped_column(Integer, default=0)
    last_played: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    rating: Mapped[int] = mapped_column(Integer, default=0)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # sync|learn|build|edit|cover
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued|running|paused|done|failed|cancelled
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    progress: Mapped[dict] = mapped_column(JSON, default=dict)
    events: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PlaylistHistory(Base):
    __tablename__ = "playlist_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(16))  # create|extend|edit
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|saved|applied
    name: Mapped[str] = mapped_column(String(512), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    tracks: Mapped[list] = mapped_column(JSON, default=list)  # ordered song ids
    transitions: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    navidrome_playlist_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    cover_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    cover_uploaded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PlaylistSnapshot(Base):
    __tablename__ = "playlist_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    playlist_id: Mapped[str] = mapped_column(String(64), index=True)
    history_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tracks: Mapped[list] = mapped_column(JSON, default=list)
    restored: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PendingRemoval(Base):
    __tablename__ = "pending_removals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    history_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    playlist_id: Mapped[str] = mapped_column(String(64), index=True)
    song_id: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|approved|rejected|applied
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
