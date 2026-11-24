from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.schemas import HealthOut
from app.services.metatube import MetaTubeClient
from app.services.stash import StashClient
from app.services.watcher import watcher_status

router = APIRouter()

_UPSTREAM_CACHE_TTL = 15.0
_upstream_cache: dict[str, tuple[float, dict[str, Any]]] = {}


@router.get("/health/live")
def health_live(db: Session = Depends(get_db)) -> dict[str, str]:
    """Lightweight container liveness probe (local DB check only, zero external HTTP)."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": get_settings().version}


async def _check_upstream(source: str, settings, *, force: bool = False) -> dict[str, Any]:
    cache_key = f"{source}:{settings.stash_base_url if source == 'stash' else settings.metatube_base_url}"
    now = time.monotonic()
    if not force:
        cached = _upstream_cache.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]
    try:
        client = StashClient(settings) if source == "stash" else MetaTubeClient(settings)
        data = await client.ping()
        result: dict[str, Any] = {"ok": True, "data": data}
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "error": str(exc)}
    _upstream_cache[cache_key] = (now + _UPSTREAM_CACHE_TTL, result)
    return result


@router.get("/health", response_model=HealthOut)
async def health(refresh: bool = Query(False)) -> HealthOut:
    settings = get_settings()
    metatube: dict | None = None
    stash: dict | None = None
    source = settings.scrape_source if settings.scrape_source == "stash" else "metatube"
    result = await _check_upstream(source, settings, force=refresh)
    if source == "stash":
        stash = result
    else:
        metatube = result
    watcher: dict | None = None
    try:
        watcher = watcher_status()
    except Exception:  # noqa: BLE001
        watcher = {"running": False}
    return HealthOut(
        status="ok",
        version=settings.version,
        metatube=metatube,
        stash=stash,
        scrape_source=source,
        auth_enabled=settings.auth_enabled,
        watcher=watcher,
    )
