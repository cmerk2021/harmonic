"""The single Navidrome / Subsonic API client used by Harmonic.

All network traffic to Navidrome goes through :class:`NavidromeClient`. A
process-wide semaphore limits concurrent requests so we stay gentle with the
server.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from .. import __version__

log = logging.getLogger(__name__)

API_VERSION = "1.16.1"
CLIENT_NAME = "harmonic"
_SEM = asyncio.Semaphore(4)
_SEM_LOOP: asyncio.AbstractEventLoop | None = None


def _semaphore() -> asyncio.Semaphore:
    """Semaphore bound to the running loop (tests create several loops)."""
    global _SEM, _SEM_LOOP
    loop = asyncio.get_running_loop()
    if _SEM_LOOP is not loop:
        _SEM = asyncio.Semaphore(4)
        _SEM_LOOP = loop
    return _SEM


class SubsonicError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class AuthError(SubsonicError):
    pass


class UnreachableError(SubsonicError):
    pass


def make_token(password: str, salt: str | None = None) -> tuple[str, str]:
    """Subsonic token auth: t = md5(password + salt)."""
    salt = salt or secrets.token_hex(6)
    token = hashlib.md5((password + salt).encode("utf-8")).hexdigest()
    return token, salt


def auth_params(username: str, password: str, salt: str | None = None) -> dict[str, str]:
    token, salt = make_token(password, salt)
    return {"u": username, "t": token, "s": salt, "v": API_VERSION, "c": CLIENT_NAME, "f": "json"}


@dataclass
class NavidromeClient:
    base_url: str
    username: str
    password: str
    timeout: float = 30.0
    retries: int = 2
    transport: httpx.AsyncBaseTransport | None = None

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(timeout or self.timeout, connect=10.0),
            transport=self.transport,
            headers={"User-Agent": f"Harmonic/{__version__}"},
            follow_redirects=True,
        )

    # ----------------------------------------------------------------- core
    async def call(self, endpoint: str, params: dict[str, Any] | list[tuple[str, Any]] | None = None, *, post: bool = False) -> dict[str, Any]:
        url = f"{self.base_url}/rest/{endpoint}"
        base = auth_params(self.username, self.password)
        items: list[tuple[str, Any]] = list(base.items())
        if isinstance(params, dict):
            for k, v in params.items():
                if v is None:
                    continue
                if isinstance(v, (list, tuple)):
                    items.extend((k, x) for x in v)
                else:
                    items.append((k, v))
        elif params:
            items.extend(params)
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                async with _semaphore():
                    async with self._client() as c:
                        if post:
                            form: dict[str, list[str]] = {}
                            for k, v in items:
                                form.setdefault(k, []).append(str(v))
                            r = await c.post(url, data=form)
                        else:
                            r = await c.get(url, params=items)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_exc = UnreachableError(f"Cannot reach Navidrome at {self.base_url}: {exc.__class__.__name__}")
            except httpx.TimeoutException:
                last_exc = UnreachableError(f"Navidrome timed out on {endpoint}")
            except httpx.HTTPError as exc:
                last_exc = SubsonicError(f"HTTP error talking to Navidrome: {exc}")
            else:
                if r.status_code >= 500:
                    last_exc = SubsonicError(f"Navidrome returned HTTP {r.status_code} for {endpoint}")
                elif r.status_code == 401:
                    raise AuthError("Wrong username or password", 40)
                elif r.status_code >= 400:
                    raise SubsonicError(f"Navidrome returned HTTP {r.status_code} for {endpoint}")
                else:
                    try:
                        data = r.json()["subsonic-response"]
                    except Exception as exc:  # noqa: BLE001
                        raise SubsonicError(f"Unexpected response from {url} — is NAVIDROME_URL correct?") from exc
                    if data.get("status") != "ok":
                        err = data.get("error", {}) or {}
                        code = err.get("code")
                        msg = err.get("message", "Unknown Subsonic error")
                        if code in (40, 41, 44):
                            raise AuthError("Wrong username or password" if code == 40 else msg, code)
                        raise SubsonicError(msg, code)
                    return data
            if attempt < self.retries:
                await asyncio.sleep(0.5 * (2 ** attempt))
        assert last_exc is not None
        raise last_exc

    # -------------------------------------------------------------- methods
    async def ping(self) -> dict[str, Any]:
        return await self.call("ping")

    async def get_user(self) -> dict[str, Any]:
        data = await self.call("getUser", {"username": self.username})
        return data.get("user", {})

    async def iter_songs(self, page_size: int = 500) -> AsyncIterator[list[dict[str, Any]]]:
        """Pages through all songs via search3 with an empty query (Navidrome supports this)."""
        offset = 0
        while True:
            data = await self.call(
                "search3",
                {"query": "", "songCount": page_size, "songOffset": offset, "artistCount": 0, "albumCount": 0},
            )
            songs = (data.get("searchResult3") or {}).get("song") or []
            if not songs:
                return
            yield songs
            if len(songs) < page_size:
                return
            offset += page_size

    async def get_playlists(self) -> list[dict[str, Any]]:
        data = await self.call("getPlaylists")
        return (data.get("playlists") or {}).get("playlist") or []

    async def get_playlist(self, playlist_id: str) -> dict[str, Any]:
        data = await self.call("getPlaylist", {"id": playlist_id})
        pl = data.get("playlist") or {}
        pl.setdefault("entry", [])
        return pl

    async def create_playlist(self, name: str, song_ids: list[str]) -> dict[str, Any]:
        data = await self.call("createPlaylist", {"name": name, "songId": song_ids}, post=True)
        return data.get("playlist") or {}

    async def replace_playlist_tracks(self, playlist_id: str, song_ids: list[str]) -> None:
        """createPlaylist with playlistId replaces the full track list (Subsonic spec)."""
        await self.call("createPlaylist", {"playlistId": playlist_id, "songId": song_ids}, post=True)

    async def update_playlist(
        self,
        playlist_id: str,
        *,
        name: str | None = None,
        comment: str | None = None,
        add: list[str] | None = None,
        remove_indexes: list[int] | None = None,
    ) -> None:
        params: dict[str, Any] = {"playlistId": playlist_id, "name": name, "comment": comment}
        if add:
            params["songIdToAdd"] = add
        if remove_indexes:
            params["songIndexToRemove"] = [str(i) for i in remove_indexes]
        await self.call("updatePlaylist", params, post=True)

    async def get_cover_art(self, cover_id: str, size: int | None = None) -> tuple[bytes, str]:
        params = auth_params(self.username, self.password)
        params.update({"id": cover_id})
        if size:
            params["size"] = str(size)
        async with _semaphore():
            async with self._client() as c:
                r = await c.get(f"{self.base_url}/rest/getCoverArt", params=params)
        if r.status_code != 200 or r.headers.get("content-type", "").startswith(("application/json", "text/xml")):
            raise SubsonicError("Cover art not available")
        return r.content, r.headers.get("content-type", "image/jpeg")

    async def _fetch(self, endpoint: str, extra: dict[str, Any], dest: Path, max_bytes: int) -> str:
        """GET a binary endpoint into ``dest``; returns the response content-type."""
        params = auth_params(self.username, self.password)
        params.update({k: str(v) for k, v in extra.items()})
        async with _semaphore():
            async with self._client(timeout=600) as c:
                async with c.stream("GET", f"{self.base_url}/rest/{endpoint}", params=params) as r:
                    ctype = r.headers.get("content-type", "")
                    if r.status_code != 200 or "json" in ctype or "xml" in ctype:
                        detail = ""
                        if "json" in ctype:
                            try:
                                detail = ": " + (__import__("json").loads(await r.aread())["subsonic-response"]["error"]["message"])
                            except Exception:  # noqa: BLE001
                                pass
                        raise SubsonicError(f"{endpoint} failed (HTTP {r.status_code}){detail}")
                    size = 0
                    with dest.open("wb") as f:
                        async for chunk in r.aiter_bytes(65536):
                            size += len(chunk)
                            if size > max_bytes:
                                raise SubsonicError("File too large to analyze")
                            f.write(chunk)
                    if size == 0:
                        raise SubsonicError(f"{endpoint} returned an empty file")
                    return ctype

    async def download(self, song_id: str, dest: Path, max_bytes: int = 400 * 1024 * 1024) -> Path:
        """Original file bytes (download endpoint, falling back to stream?format=raw)."""
        last: Exception | None = None
        for endpoint, extra in (("download", {"id": song_id}), ("stream", {"id": song_id, "format": "raw"})):
            try:
                await self._fetch(endpoint, extra, dest, max_bytes)
                return dest
            except SubsonicError as exc:
                last = exc
            except httpx.HTTPError as exc:
                last = UnreachableError(f"Download failed: {exc}")
        raise last or SubsonicError("Download failed")

    async def download_transcoded(self, song_id: str, dest: Path, fmt: str = "mp3", bitrate: int = 320,
                                  max_bytes: int = 400 * 1024 * 1024) -> Path:
        """Ask the server to transcode (Subsonic stream?format=...). Needs ffmpeg on the Navidrome side."""
        try:
            await self._fetch("stream", {"id": song_id, "format": fmt, "maxBitRate": bitrate, "estimateContentLength": "false"}, dest, max_bytes)
        except httpx.HTTPError as exc:
            raise UnreachableError(f"Transcoded download failed: {exc}") from exc
        return dest

    # ------------------------------------------------------- native API
    async def native_token(self) -> str:
        async with self._client() as c:
            r = await c.post(f"{self.base_url}/auth/login", json={"username": self.username, "password": self.password})
        if r.status_code != 200:
            raise AuthError(f"Native login failed (HTTP {r.status_code})")
        tok = r.json().get("token")
        if not tok:
            raise AuthError("Native login returned no token")
        return tok

    async def upload_playlist_cover(self, playlist_id: str, png: bytes) -> None:
        """Navidrome >= 0.61: POST /api/playlist/{id}/image (multipart field 'image')."""
        token = await self.native_token()
        async with _semaphore():
            async with self._client() as c:
                r = await c.post(
                    f"{self.base_url}/api/playlist/{playlist_id}/image",
                    headers={"x-nd-authorization": f"Bearer {token}"},
                    files={"image": ("cover.png", png, "image/png")},
                )
        if r.status_code in (404, 405, 501):
            raise SubsonicError("This Navidrome version does not support uploading playlist covers", r.status_code)
        if r.status_code >= 400:
            raise SubsonicError(f"Cover upload failed (HTTP {r.status_code})", r.status_code)
