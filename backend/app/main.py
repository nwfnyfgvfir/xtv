from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from anyio import CapacityLimiter
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api import api_router
from app.config import get_settings
from app.db import engine, init_db
from app.logging_setup import configure_logging
from app.services.watcher import start_watcher, stop_watcher
from app.services.task_runner import runner as task_runner
from app.services.image_backups import worker as image_backup_worker
from app.services.http_client import close_loop_client, register_loop_client

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Re-apply after uvicorn may have installed its own loggers/handlers.
    configure_logging()
    init_db()
    # SQLite has one writer. Queue playback saves before taking a worker thread or connection.
    _app.state.progress_writes = CapacityLimiter(1) if engine.dialect.name == "sqlite" else None
    # Apply UI-saved settings (scrape priority, translate engine, image proxy…)
    # before anything can scrape — otherwise a restart silently ignores them.
    from app.api.settings import apply_persisted_overrides

    apply_persisted_overrides()
    register_loop_client()
    settings = get_settings()
    settings.media_root_path.mkdir(parents=True, exist_ok=True)
    (settings.media_root_path / "local").mkdir(parents=True, exist_ok=True)
    (settings.media_root_path / "strm").mkdir(parents=True, exist_ok=True)
    if not settings.auth_enabled:
        logger.warning("ADMIN_PASSWORD empty — API auth is DISABLED (dev mode)")
    else:
        _ = settings.resolved_jwt_secret
    task_runner.start()
    image_backup_worker.start()
    try:
        start_watcher()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to start filesystem watcher")
    yield
    image_backup_worker.stop()
    task_runner.stop()
    try:
        stop_watcher()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to stop filesystem watcher")
    await close_loop_client()


settings = get_settings()
app = FastAPI(title="TV", version=settings.version, lifespan=lifespan)


class CatalogCompression:
    """Compress UI bundles and catalog JSON, leaving streams and binary files untouched."""

    # Starlette detects the gzip token even when the client gives it zero weight.
    _gzip_disabled = re.compile(r"(?:^|,)\s*gzip\s*;\s*q\s*=\s*0(?:\.0*)?\s*(?:,|$)", re.I)

    def __init__(self, app: ASGIApp):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=5)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "GET":
            path = scope["path"]
            bundle = path.startswith("/assets/") and path.endswith((".js", ".css"))
            catalog = path == "/api/files" or path.startswith(("/api/libraries", "/api/media", "/api/actors", "/api/favorites"))
            if bundle or catalog:
                headers = Headers(scope=scope)
                if "range" not in headers and not self._gzip_disabled.search(headers.get("accept-encoding", "")):
                    await self.gzip(scope, receive, send)
                    return
        await self.app(scope, receive, send)


class RuntimeCORS:
    """Refresh the policy after startup overrides or a settings save."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.policy: CORSMiddleware | None = None
        self.origins: str | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.policy is None or self.origins != settings.cors_origins:
            self.origins = settings.cors_origins
            allowed = settings.cors_origin_list or ["*"]
            self.policy = CORSMiddleware(
                self.app,
                allow_origins=allowed,
                allow_credentials="*" not in allowed,
                allow_methods=["*"],
                allow_headers=["*"],
            )
        await self.policy(scope, receive, send)


app.add_middleware(CatalogCompression)
app.add_middleware(RuntimeCORS)

_NO_STORE_API_PREFIXES = (
    "/api/files",
    "/api/auth",
    "/api/libraries",
    "/api/media",
    "/api/actors",
    "/api/favorites",
    "/api/settings",
    "/api/scan",
    "/api/tasks",
)


class CacheHeaders:
    """Adjust response headers without relaying media chunks through a second stream."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        asset = path.startswith("/assets/")
        no_store = path.startswith(_NO_STORE_API_PREFIXES) or (
            scope["method"] == "GET" and not asset and "text/html" in Headers(scope=scope).get("accept", "")
        )
        if not (asset or no_store):
            await self.app(scope, receive, send)
            return

        async def send_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if no_store:
                    headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                    headers["Pragma"] = "no-cache"
                    headers["Expires"] = "0"
                else:
                    headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
            await send(message)

        await self.app(scope, receive, send_headers)


app.add_middleware(CacheHeaders)


app.include_router(api_router)

static_dir = Path(__file__).resolve().parent / "static"
index_html = static_dir / "index.html"
if index_html.is_file():
    assets_dir = static_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path.startswith("api"):
            return {"detail": "Not Found"}
        file_path = static_dir / full_path
        if full_path and file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(index_html)
