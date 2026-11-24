"""Thread-safe pubsub notifier for background task & library revision SSE streams."""
from __future__ import annotations

import asyncio
import threading
from contextlib import contextmanager
from typing import Iterator

_lock = threading.Lock()
_seq = 0
_subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()


def current_seq() -> int:
    with _lock:
        return _seq


def notify_task_event() -> None:
    """Wake all active SSE subscribers from any thread."""
    global _seq
    with _lock:
        _seq += 1
        targets = list(_subscribers)
    for loop, ev in targets:
        if not loop.is_closed():
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass


@contextmanager
def subscribe_events() -> Iterator[asyncio.Event]:
    loop = asyncio.get_running_loop()
    ev = asyncio.Event()
    entry = (loop, ev)
    with _lock:
        _subscribers.add(entry)
    try:
        yield ev
    finally:
        with _lock:
            _subscribers.discard(entry)
