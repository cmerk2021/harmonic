"""MusicBrainz + Last.fm tag lookups. All failures are swallowed by the caller."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

import httpx

from .. import __version__

log = logging.getLogger(__name__)

USER_AGENT = f"Harmonic/{__version__} ( https://github.com/cmerk2021/harmonic )"


class _RateLimiter:
    def __init__(self, interval: float):
        self.interval = interval
        self._last = 0.0
        self._lock: Optional[asyncio.Lock] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    async def wait(self) -> None:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._lock, self._loop = asyncio.Lock(), loop
        assert self._lock
        async with self._lock:
            delta = time.monotonic() - self._last
            if delta < self.interval:
                await asyncio.sleep(self.interval - delta)
            self._last = time.monotonic()


mb_limiter = _RateLimiter(1.1)
lastfm_limiter = _RateLimiter(0.25)


async def musicbrainz_tags(title: str, artist: str, mbid: Optional[str] = None) -> list[str]:
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}) as c:
        rec: Optional[dict[str, Any]] = None
        if mbid:
            await mb_limiter.wait()
            r = await c.get(f"https://musicbrainz.org/ws/2/recording/{mbid}", params={"inc": "tags+genres+artist-credits", "fmt": "json"})
            if r.status_code == 200:
                rec = r.json()
        if rec is None:
            await mb_limiter.wait()
            q = f'recording:"{title}" AND artist:"{artist}"'
            r = await c.get("https://musicbrainz.org/ws/2/recording", params={"query": q, "limit": 1, "fmt": "json"})
            if r.status_code != 200:
                return []
            recs = r.json().get("recordings") or []
            if not recs or int(recs[0].get("score", 0)) < 80:
                return []
            rec = recs[0]
            await mb_limiter.wait()
            r = await c.get(f"https://musicbrainz.org/ws/2/recording/{rec['id']}", params={"inc": "tags+genres+artists", "fmt": "json"})
            if r.status_code == 200:
                rec = r.json()
        tags = [g["name"] for g in sorted(rec.get("genres") or [], key=lambda g: -g.get("count", 0))]
        tags += [t["name"] for t in sorted(rec.get("tags") or [], key=lambda t: -t.get("count", 0)) if t["name"] not in tags]
        if not tags:
            # fall back to artist genres
            credits = rec.get("artist-credit") or []
            if credits and credits[0].get("artist", {}).get("id"):
                await mb_limiter.wait()
                r = await c.get(f"https://musicbrainz.org/ws/2/artist/{credits[0]['artist']['id']}", params={"inc": "genres", "fmt": "json"})
                if r.status_code == 200:
                    tags = [g["name"] for g in sorted(r.json().get("genres") or [], key=lambda g: -g.get("count", 0))]
        return tags[:10]


async def lastfm_tags(title: str, artist: str, api_key: str) -> list[str]:
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": USER_AGENT}) as c:
        await lastfm_limiter.wait()
        r = await c.get("https://ws.audioscrobbler.com/2.0/", params={
            "method": "track.gettoptags", "artist": artist, "track": title, "api_key": api_key, "format": "json", "autocorrect": 1})
        tags: list[str] = []
        if r.status_code == 200:
            tags = [t["name"] for t in (r.json().get("toptags") or {}).get("tag", []) if int(t.get("count", 0)) >= 10]
        if not tags:
            await lastfm_limiter.wait()
            r = await c.get("https://ws.audioscrobbler.com/2.0/", params={
                "method": "artist.gettoptags", "artist": artist, "api_key": api_key, "format": "json", "autocorrect": 1})
            if r.status_code == 200:
                tags = [t["name"] for t in (r.json().get("toptags") or {}).get("tag", []) if int(t.get("count", 0)) >= 10]
        return [t for t in tags if t.lower() not in {"seen live", "favorites", "favourite", "albums i own"}][:10]
