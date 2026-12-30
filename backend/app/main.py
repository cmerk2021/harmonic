from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import config
from .db import init_engine, migrate
from .logging_setup import setup_logging
from .routers import auth, library, playlists, presets, settings

log = logging.getLogger("harmonic")

SETUP_PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Harmonic — setup required</title><style>body{font-family:system-ui,sans-serif;background:#0b0b10;color:#e8e8f0;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:560px;padding:2rem;border:1px solid #2a2a38;border-radius:1rem;background:#14141c}code{background:#222230;padding:.1rem .4rem;border-radius:.3rem}h1{margin-top:0}</style></head>
<body><main><h1>Harmonic needs a Navidrome server</h1><p>The <code>NAVIDROME_URL</code> environment variable is not set.</p>
<p>Set it to your Navidrome base URL (for example <code>http://navidrome:4533</code>) in your compose file and restart the container.</p>
<p>See the README for all configuration options.</p></main></body></html>"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_logging(config.log_level)
    config.ensure_dirs()
    init_engine(f"sqlite:///{config.db_path}")
    migrate()
    from .services.jobs import manager

    manager.bind_loop(asyncio.get_running_loop())
    tasks: list[asyncio.Task[None]] = []
    if config.navidrome_url:
        from .services.enrich import resume_after_restart
        from .services.sync import scheduler_loop

        resume_after_restart()
        tasks.append(asyncio.create_task(scheduler_loop()))
    else:
        log.error("NAVIDROME_URL is not set — serving setup page")
    log.info("Harmonic %s started", __version__)
    yield
    for t in tasks:
        t.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="Harmonic", version=__version__, lifespan=lifespan)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "version": __version__, "navidrome_configured": bool(config.navidrome_url)}

    @app.get("/api/config")
    def public_config() -> dict:
        return {"navidrome_configured": bool(config.navidrome_url), "navidrome_url": config.navidrome_url, "version": __version__}

    @app.middleware("http")
    async def setup_guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        if not config.navidrome_url and request.url.path not in ("/healthz", "/api/config"):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "NAVIDROME_URL is not configured"}, status_code=503)
            return HTMLResponse(SETUP_PAGE, status_code=503)
        return await call_next(request)

    for r in (auth.router, library.router, playlists.router, presets.router, settings.router):
        app.include_router(r)

    static = config.static_dir
    if (static / "index.html").exists():
        if (static / "assets").exists():
            app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):  # type: ignore[no-untyped-def]
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            f = (static / path).resolve()
            if path and f.is_file() and static.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})
    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=config.port, log_level=config.log_level.lower(), proxy_headers=True)


if __name__ == "__main__":
    run()
