from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.polling import PollingObserver

from app.config import get_settings
from app.db import SessionLocal
from app.models import Library
from app.services.scan_files import FileMove, file_identity, root_path, scan_scope_reason
from app.services.task_store import enqueue, active_for_library, TaskConflict

logger = logging.getLogger(__name__)


def coalesce_paths(paths: set[str]) -> list[str]:
    kept: set[Path] = set()
    for path in sorted((Path(raw) for raw in paths), key=lambda p: (len(p.parts), str(p))):
        if not any(parent in kept for parent in path.parents):
            kept.add(path)
    return sorted(str(path) for path in kept)


def media_event_path(path: str) -> bool:
    target = Path(path)
    return target.suffix.lower().lstrip(".") in get_settings().extension_set


class Handler(FileSystemEventHandler):
    def __init__(self, manager, library_id):
        self.manager, self.library_id = manager, library_id

    def on_any_event(self, event):
        if event.is_directory or event.event_type in {"opened", "closed_no_write"}:
            return
        paths = []
        for raw in (getattr(event, "src_path", None), getattr(event, "dest_path", None)):
            if raw and media_event_path(str(raw)):
                path = Path(str(raw))
                paths.append(str(path))
        if not paths:
            return
        moves: dict[str, FileMove] = {}
        if event.event_type == "moved" and len(paths) == 2:
            source, destination = (os.path.abspath(path) for path in paths)
            try:
                identity = file_identity(Path(destination).stat())
            except OSError:
                identity = None
            if identity and source != destination:
                moves[destination] = {"source": source, "identity": identity}
        self.manager.schedule(self.library_id, paths, moves=moves)


@dataclass
class WatchState:
    library: Library
    fingerprint: tuple
    observer: object | None = None
    actual_mode: str = "unavailable"
    last_error: str | None = None


class AutoScanner:
    def __init__(self, factory=SessionLocal):
        self.factory = factory
        self.states: dict[int, WatchState] = {}
        self.pending: dict[int, set[str]] = {}
        self.pending_moves: dict[int, dict[str, FileMove]] = {}
        self.deadlines: dict[int, float] = {}
        self.first_events: dict[int, float] = {}
        self.generations: dict[int, int] = {}
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop_event = threading.Event()
        self.thread = None
        self.dirty = True
        self.next_config = 0.0

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name="incremental-auto-scanner", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=5)

    def reload(self):
        self.dirty = True
        self.wake.set()

    def schedule(self, library_id, paths, *, moves: dict[str, FileMove] | None = None, immediate=False, now=None):
        now = time.monotonic() if now is None else now
        state = self.states.get(library_id)
        paths = {os.path.abspath(path) for path in paths}
        if state:
            root = root_path(state.library)
            paths = {path for path in paths if not scan_scope_reason(Path(path), root)}
        if not paths:
            return
        with self.lock:
            self.pending.setdefault(library_id, set()).update(paths)
            for destination, move in (moves or {}).items():
                source = move["source"]
                if source in paths and destination in paths:
                    pending = self.pending_moves.setdefault(library_id, {})
                    earlier = pending.get(source)
                    if earlier is not None and earlier["identity"] == move["identity"]:
                        move = earlier
                    if move["source"] != destination:
                        pending[destination] = move
            self.generations[library_id] = self.generations.get(library_id, 0) + 1
            first = self.first_events.setdefault(library_id, now)
            self.deadlines[library_id] = now if immediate else min(now + get_settings().scan_event_debounce_seconds, first + 60)
        self.wake.set()

    def _refresh(self, now):
        with self.factory() as db:
            libs = db.query(Library).filter_by(enabled=True, auto_scan_enabled=True).all()
            for lib in libs:
                db.expunge(lib)
        wanted = {lib.id: lib for lib in libs}
        for library_id in list(self.states):
            if library_id not in wanted:
                self._unwatch(library_id)
        for library_id, lib in wanted.items():
            key = (lib.path,)
            old = self.states.get(library_id)
            if old and old.fingerprint == key and not (self.dirty and old.actual_mode == 'unavailable'):
                old.library = lib
                continue
            if old:
                self._unwatch(library_id, keep_pending=True)
            state = WatchState(lib, key)
            observer = None
            try:
                observer = Observer()
                if isinstance(observer, PollingObserver):
                    raise OSError('The operating system has no native file-event backend')
                observer.schedule(Handler(self, library_id), str(root_path(lib)), recursive=False)
                observer.start()
                state.observer, state.actual_mode = observer, "native"
            except Exception:
                if observer is not None:
                    observer.stop()
                    if observer.is_alive():
                        observer.join(timeout=2)
                logger.exception("File event monitoring unavailable for library=%s", library_id)
                state.last_error = "文件事件监听不可用，请检查目录与监听权限后重新保存扫描设置；期间可手动扫描"
            self.states[library_id] = state
        self.next_config, self.dirty = now + 60, False

    def _unwatch(self, library_id, keep_pending=False):
        state = self.states.pop(library_id)
        if state.observer:
            state.observer.stop()
            state.observer.join(timeout=2)
        if not keep_pending:
            with self.lock:
                self.pending.pop(library_id, None)
                self.pending_moves.pop(library_id, None)
                self.deadlines.pop(library_id, None)
                self.first_events.pop(library_id, None)
                self.generations.pop(library_id, None)

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        if self.dirty or now >= self.next_config:
            self._refresh(now)
        for library_id, state in list(self.states.items()):
            if state.actual_mode == 'native' and state.observer and not state.observer.is_alive():
                state.actual_mode = 'unavailable'
                state.last_error = '文件事件监听已停止，请检查后重新保存扫描设置；期间可手动扫描'
                logger.error('File event monitor stopped for library=%s', library_id)
        with self.lock:
            ready = [
                (library_id, set(paths), dict(self.pending_moves.get(library_id, {})), self.generations.get(library_id, 0))
                for library_id, paths in self.pending.items() if self.deadlines.get(library_id, now + 1) <= now
            ]
        for library_id, paths, moves, generation in ready:
            with self.factory() as db:
                lib = db.get(Library, library_id)
                if lib is None or not lib.enabled or not lib.auto_scan_enabled:
                    with self.lock:
                        self.pending.pop(library_id, None)
                        self.pending_moves.pop(library_id, None)
                        self.deadlines.pop(library_id, None)
                        self.first_events.pop(library_id, None)
                        self.generations.pop(library_id, None)
                    continue
                if active_for_library(db, library_id):
                    self.deadlines[library_id] = now + 30
                    continue
                try:
                    inputs = {"paths": coalesce_paths(paths)}
                    if moves:
                        inputs["moves"] = moves
                    enqueue(db, "scan", lib, inputs=inputs)
                    with self.lock:
                        # A repeated event for the same path can arrive while enqueue
                        # wakes the worker; retain it for a second readiness check.
                        if self.generations.get(library_id, 0) != generation:
                            continue
                        remaining = self.pending.get(library_id, set()) - paths
                        if remaining:
                            self.pending[library_id] = remaining
                        else:
                            self.pending.pop(library_id, None)
                            self.pending_moves.pop(library_id, None)
                            self.deadlines.pop(library_id, None)
                            self.first_events.pop(library_id, None)
                            self.generations.pop(library_id, None)
                except TaskConflict:
                    self.deadlines[library_id] = now + 30

    def _loop(self):
        from app.services.task_runner import runner
        try:
            while not self.stop_event.is_set():
                self.wake.clear()
                if runner.is_owner.is_set():
                    try:
                        self.tick()
                    except Exception:
                        logger.exception("Automatic scan tick failed; retrying later")
                self.wake.wait(5 if self.states or self.dirty else 30)
        finally:
            for library_id in list(self.states):
                self._unwatch(library_id)

    def status(self):
        states = list(self.states.items())
        with self.lock:
            pending = sorted(self.pending)
        return {"running": bool(self.thread and self.thread.is_alive()), "observer_type": "native",
            "watched_library_ids": sorted(key for key, _ in states), "pending_scans": pending,
            "libraries": [{"id": key, "name": state.library.name, "mode": state.actual_mode, "error": state.last_error}
                for key, state in states]}


manager = AutoScanner()
