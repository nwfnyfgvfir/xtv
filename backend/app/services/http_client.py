from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from threading import Lock
from typing import AsyncIterator

import httpx

_LOCK = Lock()
_LOOP_CLIENTS: dict[int, httpx.AsyncClient] = {}


def register_loop_client(loop: asyncio.AbstractEventLoop | None = None) -> httpx.AsyncClient:
    """Attach a reusable httpx.AsyncClient pool to a long-lived event loop."""
    target = loop or asyncio.get_running_loop()
    key = id(target)
    with _LOCK:
        existing = _LOOP_CLIENTS.get(key)
        if existing is not None and not existing.is_closed:
            return existing
        client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=24, keepalive_expiry=30.0),
            follow_redirects=False,
        )
        _LOOP_CLIENTS[key] = client
        return client


async def close_loop_client(loop: asyncio.AbstractEventLoop | None = None) -> None:
    """Close and detach the shared httpx.AsyncClient for the given (or current) loop."""
    target = loop or asyncio.get_running_loop()
    key = id(target)
    with _LOCK:
        client = _LOOP_CLIENTS.pop(key, None)
    if client is not None and not client.is_closed:
        await client.aclose()


@asynccontextmanager
async def borrow_http_client() -> AsyncIterator[httpx.AsyncClient]:
    """Yield the loop's shared client pool if registered, else a scoped client."""
    loop = asyncio.get_running_loop()
    with _LOCK:
        shared = _LOOP_CLIENTS.get(id(loop))
    if shared is not None and not shared.is_closed:
        yield shared
        return
    async with httpx.AsyncClient(follow_redirects=False) as temp_client:
        yield temp_client
