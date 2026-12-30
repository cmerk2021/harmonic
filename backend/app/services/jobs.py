"""Tiny in-process background job runner persisted to the `jobs` table.

Jobs always run on the application's main event loop. Callers may live on that loop
(async routes, the scheduler) or in a worker thread (FastAPI runs plain ``def``
routes in a threadpool); :class:`JobManager` hands work to the loop thread-safely
in both cases.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from typing import Any, Awaitable, Callable, Optional, Union

from ..db import session_scope
from ..models import Job, utcnow

log = logging.getLogger(__name__)

MAX_EVENTS = 200


class JobControl:
    """Handle passed to running jobs for progress, events and pause/cancel."""

    def __init__(self, job_id: int, loop: Optional[asyncio.AbstractEventLoop] = None):
        self.job_id = job_id
        self.loop = loop
        self.cancelled = False
        self._resume = asyncio.Event()
        self._resume.set()
        self.progress: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []
        self._dirty = False

    @property
    def paused(self) -> bool:
        return not self._resume.is_set()

    def _on_loop(self, fn: Callable[[], None]) -> None:
        """asyncio.Event is not thread-safe: mutate it on the job's loop."""
        if self.loop is None or _running_loop() is self.loop:
            fn()
        else:
            self.loop.call_soon_threadsafe(fn)

    def pause(self) -> None:
        _set_status(self.job_id, "paused")
        self._on_loop(self._resume.clear)

    def resume(self) -> None:
        _set_status(self.job_id, "running")
        self._on_loop(self._resume.set)

    def cancel(self) -> None:
        self.cancelled = True
        self._on_loop(self._resume.set)

    async def checkpoint(self) -> bool:
        """Wait while paused. Returns False if cancelled."""
        await self._resume.wait()
        return not self.cancelled

    def event(self, text: str, **extra: Any) -> None:
        self.events.append({"t": utcnow().isoformat(timespec="seconds"), "text": text, **extra})
        self.events = self.events[-MAX_EVENTS:]
        self.flush()

    def update(self, **progress: Any) -> None:
        self.progress.update(progress)
        self.flush()

    def flush(self) -> None:
        with session_scope() as db:
            j = db.get(Job, self.job_id)
            if j:
                j.progress = dict(self.progress)
                j.events = list(self.events)
                j.updated_at = utcnow()


def _set_status(job_id: int, status: str, **fields: Any) -> None:
    with session_scope() as db:
        j = db.get(Job, job_id)
        if j:
            j.status = status
            j.updated_at = utcnow()
            for k, v in fields.items():
                setattr(j, k, v)


def _running_loop() -> Optional[asyncio.AbstractEventLoop]:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


JobFn = Callable[[JobControl, dict[str, Any]], Awaitable[Optional[dict[str, Any]]]]


class JobManager:
    def __init__(self) -> None:
        self.controls: dict[int, JobControl] = {}
        self.tasks: dict[int, Union[asyncio.Task[None], concurrent.futures.Future[None]]] = {}
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Called once at startup with the application's event loop."""
        self.loop = loop

    def _target_loop(self) -> asyncio.AbstractEventLoop:
        running = _running_loop()
        if running is not None:
            return running
        if self.loop is None or self.loop.is_closed():
            raise RuntimeError("Job manager is not bound to an event loop (app not started?)")
        return self.loop

    def create(self, kind: str, params: dict[str, Any], user_id: Optional[int] = None) -> int:
        with session_scope() as db:
            j = Job(kind=kind, params=params, user_id=user_id, status="queued", progress={}, events=[])
            db.add(j)
            db.flush()
            return j.id

    def start(self, job_id: int, fn: JobFn, params: dict[str, Any]) -> JobControl:
        loop = self._target_loop()
        ctl = JobControl(job_id, loop)
        with session_scope() as db:
            j = db.get(Job, job_id)
            if j:
                ctl.progress = dict(j.progress or {})
                ctl.events = list(j.events or [])
        self.controls[job_id] = ctl
        _set_status(job_id, "running")

        async def runner() -> None:
            try:
                result = await fn(ctl, params)
                if ctl.cancelled:
                    _set_status(job_id, "cancelled", result=result)
                else:
                    _set_status(job_id, "done", result=result)
            except asyncio.CancelledError:
                _set_status(job_id, "cancelled")
                raise
            except Exception as exc:  # noqa: BLE001
                log.exception("job %s failed", job_id)
                ctl.event(f"Failed: {exc}", level="error")
                _set_status(job_id, "failed", error=str(exc))
            finally:
                self.controls.pop(job_id, None)
                self.tasks.pop(job_id, None)

        if _running_loop() is loop:
            self.tasks[job_id] = loop.create_task(runner())
        else:  # called from a worker thread (sync route)
            self.tasks[job_id] = asyncio.run_coroutine_threadsafe(runner(), loop)
        return ctl

    def submit(self, kind: str, fn: JobFn, params: dict[str, Any], user_id: Optional[int] = None) -> int:
        jid = self.create(kind, params, user_id)
        self.start(jid, fn, params)
        return jid

    def active(self, kind: str) -> Optional[int]:
        with session_scope() as db:
            j = db.query(Job).filter(Job.kind == kind, Job.status.in_(["queued", "running", "paused"])).order_by(Job.id.desc()).first()
            return j.id if j else None


manager = JobManager()
