from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path

from sqlalchemy import or_
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.db import SessionLocal, reserve_sqlite_writer
from app.models import BackgroundJob, BackgroundJobItem, Library, MediaItem, utcnow
from app.services import task_store as store
from app.services import task_control
from app.services.actors import delete_orphan_actors
from app.services.jobs import ScanJob
from app.services.library_revision import bump_revision
from app.services.scanner import _ingest_file, _is_media_file, resolve_library_path
from app.services.scrape import scrape_media_item
from app.services.scan_files import file_identity, iter_files, scan_scope_reason
from app.services.naming import SOURCE_NAME_VERSION, subtitle_flag

logger = logging.getLogger(__name__)


class TaskStopped(Exception):
    def __init__(self, cancelled: bool):
        self.cancelled = cancelled


def _check_stop(factory, job_id: str, stop: threading.Event | None) -> None:
    if task_control.requested(job_id):
        raise TaskStopped(True)
    with factory() as db:
        job = db.get(BackgroundJob, job_id)
        if job is None or job.cancel_requested:
            raise TaskStopped(True)
    if stop is not None and stop.is_set():
        raise TaskStopped(False)


class StopCheck:
    def __init__(self, factory, job_id, stop):
        self.factory, self.job_id, self.stop = factory, job_id, stop
        self.last_poll = float('-inf')

    def __call__(self, *, force=False):
        if task_control.local_requested(self.job_id):
            raise TaskStopped(True)
        if self.stop is not None and self.stop.is_set():
            raise TaskStopped(False)
        now = time.monotonic()
        if force or now - self.last_poll >= 0.2:
            _check_stop(self.factory, self.job_id, self.stop)
            self.last_poll = now


async def _scrape_interruptible(factory, job_id, stop, coroutine):
    work = asyncio.create_task(coroutine)
    try:
        while not work.done():
            _check_stop(factory, job_id, stop)
            await asyncio.wait({work}, timeout=0.2)
        return work.result()
    finally:
        if not work.done():
            work.cancel()
            try:
                await work
            except asyncio.CancelledError:
                pass


def _safe_error(exc: Exception) -> str:
    value = str(exc)[:1000]
    settings = get_settings()
    for key in ("metatube_token", "stash_api_key", "translate_ai_api_key", "translate_deepl_api_key"):
        secret = getattr(settings, key, "")
        if secret:
            value = value.replace(secret, "[redacted]")
    return value[:400] or type(exc).__name__


def _manifest(factory, job_id: str, stop: threading.Event | None) -> None:
    with factory() as db:
        check_stop = StopCheck(factory, job_id, stop)
        last_commit = time.monotonic()
        def checkpoint():
            nonlocal last_commit
            check_stop()
            if time.monotonic() - last_commit >= 0.25:
                db.commit()
                last_commit = time.monotonic()
                check_stop(force=True)
        job = db.get(BackgroundJob, job_id)
        if job.manifest_ready:
            return
        lib = db.get(Library, job.library_id)
        if lib is None:
            raise ValueError("媒体库已不存在")
        # Incomplete discovery has no executed items; safely rebuild it after resume.
        db.query(BackgroundJobItem).filter_by(job_id=job_id).delete()
        job.total, job.scanned = 0, 0
        job.phase, job.message = "discovering", "正在建立任务清单"
        db.commit()
        if job.kind == "scan":
            root = resolve_library_path(lib)
            try:
                root_stat = root.stat()
            except OSError as exc:
                raise ValueError(f"媒体库目录不可访问：{root}") from exc
            if not stat.S_ISDIR(root_stat.st_mode):
                raise ValueError(f"媒体库目录不可访问：{root}")
            root_identity = {"root_dev": root_stat.st_dev, "root_ino": root_stat.st_ino}
            params = json.loads(job.params_json)
            raw_paths = params["inputs"].get("paths")
            settings = get_settings().model_copy(update=params["settings"])
            paths = None
            if raw_paths is not None:
                paths = []
                for raw in raw_paths:
                    checkpoint()
                    target = Path(os.path.abspath(raw))
                    if target.suffix.casefold() == ".ts" or scan_scope_reason(target, root):
                        continue
                    paths.append(str(target))
                # Filtering all event paths must never turn an empty batch into
                # an unintended full-library scan.
                if not paths:
                    job.scan_manifest_json = json.dumps({"missing": [], **root_identity})
                    job.manifest_ready = True
                    db.commit()
                    return
            scopes = set()
            for scope in paths or []:
                checkpoint()
                scopes.add(Path(scope).resolve())
            query = db.query(MediaItem.id, MediaItem.path, MediaItem.filename, MediaItem.file_size,
                MediaItem.file_mtime_ns, MediaItem.file_identity, MediaItem.recognition_version, MediaItem.number, MediaItem.scraped_at,
                MediaItem.subtitle_flag).filter(MediaItem.library_id == lib.id)
            # Common file events fetch only their own index rows. Large bursts use
            # one query and bounded ancestor checks instead of huge SQLite OR trees.
            if scopes and root not in scopes and len(scopes) <= 100:
                query = query.filter(or_(*(condition for scope in scopes for condition in (
                    MediaItem.path == str(scope),
                    MediaItem.path.startswith(str(scope) + os.sep, autoescape=True),
                ))))
            def in_scope(path):
                return not scopes or path in scopes or any(parent in scopes for parent in path.parents)
            known = {}
            for media in query.yield_per(128):
                check_stop()
                if in_scope(Path(media.path)):
                    known[media.path] = media
            seen = set()
            for idx, path in enumerate(iter_files(root, paths, checkpoint=checkpoint)):
                if idx % 128 == 0:
                    db.commit()
                    _check_stop(factory, job_id, stop)
                if scan_scope_reason(path, root) or path.suffix.lower().lstrip(".") not in settings.extension_set:
                    continue
                absolute = str(path.resolve())
                seen.add(absolute)
                job.scanned += 1
                try:
                    file_stat = path.stat()
                except FileNotFoundError:
                    continue
                except OSError:
                    store.add_item(db, job, "index", "index:" + absolute, path.name, path=absolute)
                    continue
                media = known.get(absolute)
                inferred_subtitle = subtitle_flag(path.name)
                same = (
                    media and media.file_size == file_stat.st_size
                    and media.file_mtime_ns == str(file_stat.st_mtime_ns)
                    and media.file_identity == file_identity(file_stat)
                    and media.recognition_version == SOURCE_NAME_VERSION
                    and (not inferred_subtitle or media.subtitle_flag == inferred_subtitle)
                )
                if not same:
                    store.add_item(db, job, "index", "index:" + absolute, path.name, path=absolute)
                elif settings.auto_scrape and not media.scraped_at:
                    store.add_item(db, job, "scrape", f"scrape:{media.id}", media.filename, media_id=media.id)
            missing = []
            for absolute, media in known.items():
                checkpoint()
                path = Path(absolute)
                # Retiring a format must not erase its existing library entries.
                if path.suffix.casefold() == ".ts" or scan_scope_reason(path, root):
                    continue
                if absolute not in seen or path.suffix.lower().lstrip(".") not in settings.extension_set:
                    missing.append({"id": media.id, "path": absolute})
            job.scan_manifest_json = json.dumps({"missing": missing, **root_identity})
        elif job.kind == "rescrape_pending":
            rows = db.query(MediaItem.id, MediaItem.filename).filter(
                MediaItem.library_id == lib.id, MediaItem.scraped_at.is_(None),
            ).order_by(MediaItem.id).all()
            for idx, (media_id, filename) in enumerate(rows):
                checkpoint()
                if idx % 128 == 0:
                    db.commit()
                    _check_stop(factory, job_id, stop)
                store.add_item(db, job, "scrape", f"scrape:{media_id}", filename, media_id=media_id)
        else:
            media = db.get(MediaItem, job.media_id)
            if media is None or media.library_id != lib.id:
                raise ValueError("影片已不存在")
            store.add_item(db, job, "scrape", f"scrape:{media.id}", media.filename, media_id=media.id)
        job.manifest_ready = True
        db.commit()


def _followup(db, job: BackgroundJob, checkpoint=None) -> None:
    if job.kind != "scan" or job.followup_ready:
        return
    index_pending = db.query(BackgroundJobItem.id).filter(
        BackgroundJobItem.job_id == job.job_id, BackgroundJobItem.phase == "index",
        BackgroundJobItem.status.in_(("pending", "running")),
    ).first()
    if index_pending:
        return
    params = json.loads(job.params_json)
    keys = set()
    for key, in db.query(BackgroundJobItem.item_key).filter_by(job_id=job.job_id).yield_per(128):
        if checkpoint:
            checkpoint()
        keys.add(key)
    if not params.get("retry_only") and 'prune' not in keys:
        store.add_item(db, job, "prune", "prune", "核对已移除的文件")
    if params["settings"]["auto_scrape"]:
        query = db.query(MediaItem).filter(MediaItem.library_id == job.library_id,
            MediaItem.scraped_at.is_(None))
        successful_ids = db.query(BackgroundJobItem.media_id).filter_by(
            job_id=job.job_id, phase="index", status="succeeded")
        query = query.filter(MediaItem.id.in_(successful_ids))
        for index, media in enumerate(query.with_entities(MediaItem.id, MediaItem.filename).order_by(MediaItem.id).yield_per(128)):
            if checkpoint:
                checkpoint()
            key = f"scrape:{media.id}"
            if key not in keys:
                store.add_item(db, job, "scrape", key, media.filename, media_id=media.id)
                keys.add(key)
            if index % 128 == 127:
                db.commit()
    job.followup_ready = True
    db.commit()


def _prune(db, job, item, factory, stop) -> None:
    check_stop = StopCheck(factory, job.job_id, stop)
    lib = db.get(Library, job.library_id)
    if lib is None:
        raise ValueError("媒体库目录不可访问，已保留索引")
    root = resolve_library_path(lib)
    try:
        root_stat = root.stat()
    except OSError as exc:
        raise ValueError("媒体库目录不可访问，已保留索引") from exc
    if not stat.S_ISDIR(root_stat.st_mode):
        raise ValueError("媒体库目录不可访问，已保留索引")
    failed_index = db.query(BackgroundJobItem.id).filter_by(job_id=job.job_id, phase="index", status="failed").first()
    if failed_index:
        store.finish_item(db, job, item, "skipped", error="索引存在失败条目，已跳过清理以保留媒体记录")
        return
    manifest = json.loads(job.scan_manifest_json or "{}")
    root_identity = root_stat.st_dev, root_stat.st_ino
    if (manifest.get("root_dev", root_stat.st_dev), manifest.get("root_ino", root_stat.st_ino)) != root_identity:
        raise ValueError("媒体库挂载目录已改变，已保留索引")

    extensions = get_settings().extension_set
    candidates = []
    for entry in manifest.get("missing", []):
        check_stop()
        media = db.get(MediaItem, entry["id"])
        if media is None or media.library_id != lib.id or media.path != entry["path"]:
            continue
        media_path = Path(media.path)
        if media_path.suffix.casefold() == ".ts" or scan_scope_reason(media_path, root):
            continue
        try:
            media_path.stat()
        except (FileNotFoundError, NotADirectoryError):
            missing = True
        except OSError:
            continue
        else:
            missing = False
        if missing or media_path.suffix.lower().lstrip(".") not in extensions:
            candidates.append(media)
    if candidates:
        params = json.loads(job.params_json)
        inputs = params["inputs"]
        confirmed = inputs.get("prune_confirmation")
        empty_full_scan = inputs.get("paths") is None and job.scanned == 0 and not params.get("retry_only")
        indexed_count = db.query(MediaItem.id).filter_by(library_id=lib.id).count()
        if confirmed or empty_full_scan or len(candidates) == indexed_count:
            rows = sorted((media.id, media.path, str(media.created_at)) for media in candidates)
            fingerprint = hashlib.sha256(json.dumps([str(root), root_identity, rows]).encode()).hexdigest()
            if fingerprint != confirmed:
                manifest["prune_confirmation"] = fingerprint
                job.scan_manifest_json = json.dumps(manifest)
                job.prune_confirmation_count = len(candidates)
                store.finish_item(db, job, item, "skipped", error="已保留索引，请检查媒体库挂载并确认清理")
                return

        current_root = resolve_library_path(lib)
        current_stat = current_root.stat()
        if current_root != root or (current_stat.st_dev, current_stat.st_ino) != root_identity:
            raise ValueError("媒体库挂载目录已改变，已保留索引")
        for media in candidates:
            check_stop()
            db.delete(media)
        db.flush()
        delete_orphan_actors(db)
    store.finish_item(db, job, item, "succeeded", {"removed": len(candidates)})
    if candidates:
        bump_revision(job.library_id)


def _step(factory, job_id: str, item_id: int, stop) -> None:
    with factory() as db:
        job, item = db.get(BackgroundJob, job_id), db.get(BackgroundJobItem, item_id)
        if job.cancel_requested:
            raise TaskStopped(True)
        item.status, item.started_at = "running", utcnow()
        job.phase, job.current, job.updated_at = item.phase, item.label, utcnow()
        job.message = {"index": "正在扫描文件", "scrape": "正在刮削元数据", "prune": "正在核对文件"}[item.phase]
        db.commit()
        try:
            lib = db.get(Library, job.library_id)
            if lib is None:
                raise ValueError("媒体库已不存在")
            if item.phase == "index":
                reason = scan_scope_reason(Path(item.path), resolve_library_path(lib))
                if reason or Path(item.path).suffix.lower().lstrip('.') not in get_settings().extension_set:
                    store.finish_item(db, job, item, "skipped", error=reason or "不在扫描扩展名白名单中")
                    return
                if not Path(item.path).is_file():
                    store.finish_item(db, job, item, "skipped", error="文件已移除")
                    return
                counts = ScanJob(job_id=job_id)
                params = json.loads(job.params_json)
                move = params["inputs"].get("moves", {}).get(item.path)
                media = _ingest_file(db, lib, Path(item.path), counts, auto_scrape=False, move=move)
                item.media_id = media.id
                stats = {"created": counts.created}
                if params.get("retry_only"):
                    stats["scanned"] = 1
                store.finish_item(db, job, item, "succeeded", stats)
                bump_revision(lib.id)
            elif item.phase == "prune":
                _prune(db, job, item, factory, stop)
            else:
                media = db.get(MediaItem, item.media_id)
                if media is None or media.library_id != lib.id:
                    store.finish_item(db, job, item, "skipped", error="影片已移除")
                    return
                params = json.loads(job.params_json)
                forced = job.kind == "rescrape"
                reason = scan_scope_reason(Path(media.path), resolve_library_path(lib))
                if reason or not _is_media_file(Path(media.path), get_settings().extension_set):
                    store.finish_item(db, job, item, "skipped", error=reason or "文件已移除或扩展名不受支持")
                    return
                if not forced and media.scraped_at:
                    store.finish_item(db, job, item, "skipped", error="影片已完成刮削")
                    return
                inputs = params["inputs"] if forced else {}
                # Old queued overrides and locks no longer replace the source filename.
                db.commit()
                settings = get_settings().model_copy(update=params["settings"])
                ok = asyncio.run(_scrape_interruptible(factory, job_id, stop, scrape_media_item(db, media, force=forced,
                    provider_override=inputs.get("provider"),
                    source_override=inputs.get("scrape_source"),
                    url_override=inputs.get("url"), settings_override=settings)))
                # scrape_media_item may commit/rollback its own session; refresh job state.
                db.refresh(job)
                db.refresh(item)
                if ok:
                    store.finish_item(db, job, item, "succeeded", {"scraped": 1})
                    bump_revision(lib.id)
                else:
                    store.finish_item(db, job, item, "failed", error="未找到匹配元数据或刮削源执行失败，请检查来源配置与后端日志")
        except TaskStopped:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            logger.exception("Task item failed job=%s item=%s", job_id, item_id)
            job, item = db.get(BackgroundJob, job_id), db.get(BackgroundJobItem, item_id)
            if item.status not in {"pending", "running"}:
                raise
            store.finish_item(db, job, item, "failed", error=_safe_error(exc))


def _index_batch(factory, job_id: str, stop) -> None:
    """Bounded index-only transaction; network scraping keeps per-item checkpoints."""
    with factory() as db:
        check_stop = StopCheck(factory, job_id, stop)
        interruption = None
        job = db.get(BackgroundJob, job_id)
        lib = db.get(Library, job.library_id)
        if lib is None:
            raise ValueError("媒体库已不存在")
        rows = db.query(BackgroundJobItem).filter_by(job_id=job_id, phase="index", status="pending").order_by(BackgroundJobItem.id).limit(32).all()
        for item in rows:
            item.status, item.started_at = "running", utcnow()
        job.phase, job.message = "index", "正在增量索引文件"
        db.commit()
        # sqlite3's legacy mode does not BEGIN before SAVEPOINT. Reserve the
        # writer before taking a read snapshot, and keep released savepoints
        # inside the batch transaction so media and progress commit together.
        reserve_sqlite_writer(db)
        params = json.loads(job.params_json)
        moves = params["inputs"].get("moves", {})
        started = time.monotonic()
        for item in rows:
            stats, error, outcome = {}, None, "succeeded"
            try:
                check_stop()
                with db.begin_nested():
                    path = Path(item.path)
                    reason = scan_scope_reason(path, resolve_library_path(lib))
                    if reason or not _is_media_file(path, get_settings().extension_set):
                        outcome, error = "skipped", reason or "文件已移除或扩展名不受支持"
                    else:
                        counts = ScanJob(job_id=job_id)
                        media = _ingest_file(db, lib, path, counts, auto_scrape=False, move=moves.get(str(path)))
                        item.media_id = media.id
                        stats = {"created": counts.created}
                        if params.get("retry_only"):
                            stats["scanned"] = 1
                    check_stop()
            except TaskStopped as exc:
                interruption = exc
                break
            except Exception as exc:
                outcome, error = "failed", _safe_error(exc)
                logger.exception("Index failed job=%s path=%s", job_id, item.path)
            store.finish_item(db, job, item, outcome, stats, error=error, commit=False)
            job.current = item.label
            if time.monotonic() - started >= 0.25:
                break
        for item in rows:
            if item.status == "running":
                item.status = "pending"
        db.commit()
        bump_revision(lib.id)
        if interruption:
            raise interruption


def _parallel_steps(factory, job_id, item_ids, stop, pool):
    futures = {pool.submit(_step, factory, job_id, item_id, stop) for item_id in item_ids}
    pending = set(futures)
    try:
        while pending:
            _check_stop(factory, job_id, stop)
            done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
    finally:
        # Never finalize a cancelled job while its running items can still commit.
        for future in pending:
            future.cancel()
        wait([future for future in futures if not future.cancelled()])


def execute_job(job_id: str, factory=None, stop: threading.Event | None = None,
                *, step_pool=None, concurrency: int = 1) -> None:
    from app.services.task_events import notify_task_event

    factory = factory or SessionLocal
    with factory() as db:
        claimed = db.query(BackgroundJob).filter_by(job_id=job_id, status="pending").update(
            {"status": "running", "updated_at": utcnow()}, synchronize_session=False)
        db.commit()
        if not claimed:
            return
    notify_task_event()
    task_control.register(job_id)
    try:
        _check_stop(factory, job_id, stop)
        _manifest(factory, job_id, stop)
        notify_task_event()
        while True:
            _check_stop(factory, job_id, stop)
            with factory() as db:
                job = db.get(BackgroundJob, job_id)
                _followup(db, job, StopCheck(factory, job_id, stop))
                next_id = db.query(BackgroundJobItem.id).filter_by(job_id=job_id, status="pending").order_by(BackgroundJobItem.id).first()
                if next_id is None:
                    db.refresh(job)
                    if job.cancel_requested:
                        raise TaskStopped(True)
                    job.status = "error" if job.failed and not job.succeeded else "done"
                    job.active_key, job.current, job.finished_at = None, None, utcnow()
                    job.message = f"处理完成：成功 {job.succeeded}，失败 {job.failed}，跳过 {job.skipped}"
                    db.commit()
                    notify_task_event()
                    return
                item_id = next_id[0]
                phase = db.get(BackgroundJobItem, item_id).phase
                parallel_ids = [row[0] for row in db.query(BackgroundJobItem.id).filter_by(
                    job_id=job_id, status='pending', phase='scrape').order_by(BackgroundJobItem.id).limit(concurrency)] if phase == 'scrape' and step_pool else []
            if parallel_ids:
                _parallel_steps(factory, job_id, parallel_ids, stop, step_pool)
            elif phase == "index":
                _index_batch(factory, job_id, stop)
            else:
                _step(factory, job_id, item_id, stop)
    except TaskStopped as exc:
        with factory() as db:
            job = db.get(BackgroundJob, job_id)
            job.status = "cancelled" if exc.cancelled else "interrupted"
            if exc.cancelled:
                job.cancel_requested = True
            job.active_key, job.current, job.finished_at = None, None, utcnow()
            job.message = "已取消，可继续未完成条目" if exc.cancelled else "服务已停止，可继续未完成条目"
            db.query(BackgroundJobItem).filter_by(job_id=job_id, status="running").update({"status": "pending"})
            db.commit()
        notify_task_event()
    except Exception as exc:
        logger.exception("Task failed job=%s", job_id)
        with factory() as db:
            job = db.get(BackgroundJob, job_id)
            job.status, job.active_key, job.current, job.finished_at = "error", None, None, utcnow()
            db.query(BackgroundJobItem).filter_by(job_id=job_id, status="running").update({"status": "pending"})
            job.message = "执行失败：" + _safe_error(exc)
            db.commit()
        notify_task_event()
    finally:
        task_control.unregister(job_id)
        task_control.clear(job_id)


def recover_interrupted(factory=None) -> None:
    """Called only while holding the exclusive worker lock."""
    factory = factory or SessionLocal
    with factory() as db:
        for job in db.query(BackgroundJob).filter(BackgroundJob.status.in_(("running", "cancelling"))).all():
            if task_control.requested(job.job_id):
                job.cancel_requested = True
            for item in db.query(BackgroundJobItem).filter_by(job_id=job.job_id, status="running"):
                media = db.get(MediaItem, item.media_id) if item.media_id else None
                # Metadata may have committed immediately before the process stopped.
                if item.phase == "scrape" and media and media.scraped_at and item.started_at and media.scraped_at.replace(tzinfo=None) >= item.started_at.replace(tzinfo=None):
                    item.status, item.result_json = "succeeded", '{"scraped":1}'
                else:
                    item.status = "pending"
            db.flush()
            store.recount(db, job)
            job.status = "cancelled" if job.cancel_requested else "interrupted"
            job.active_key, job.current, job.finished_at = None, None, utcnow()
            job.message = "服务重启时任务中断，可继续未完成条目"
        db.commit()


class TaskRunner:
    def __init__(self):
        self.stop_event = threading.Event()
        self.is_owner = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name="persistent-task-worker", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        store.wakeup.set()
        if self.thread:
            self.thread.join(timeout=5)

    def _lock(self):
        database = make_url(get_settings().resolved_database_url).database
        path = Path(str(Path(database).resolve()) + ".tasks.lock")
        handle = path.open("a+b")
        try:
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            handle.close()
            return None

    def _loop(self) -> None:
        lock = None
        job_pool = step_pool = None
        active = {}
        concurrency = 0
        try:
            while not self.stop_event.is_set() and lock is None:
                lock = self._lock()
                if lock is None:
                    self.stop_event.wait(1)
            if lock is None:
                return
            self.is_owner.set()
            recover_interrupted()
            while not self.stop_event.is_set():
                try:
                    store.wakeup.clear()
                    for future in list(active):
                        if future.done():
                            active.pop(future)
                            future.result()
                    desired = max(1, min(8, get_settings().task_concurrency))
                    if desired != concurrency and not active:
                        if job_pool:
                            job_pool.shutdown(wait=True)
                            step_pool.shutdown(wait=True)
                        concurrency = desired
                        job_pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix='metadata-job')
                        step_pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix='metadata-item')
                    with SessionLocal() as db:
                        rows = db.query(BackgroundJob.job_id, BackgroundJob.library_id, BackgroundJob.kind).filter_by(status="pending").order_by(BackgroundJob.created_at, BackgroundJob.job_id).all()
                    if desired == concurrency:
                        for row in rows:
                            if len(active) >= concurrency or self.stop_event.is_set():
                                break
                            if any(current.job_id == row.job_id or current.library_id == row.library_id and
                                   (current.kind != 'rescrape' or row.kind != 'rescrape') for current in active.values()):
                                continue
                            future = job_pool.submit(execute_job, row.job_id, stop=self.stop_event,
                                step_pool=step_pool, concurrency=concurrency)
                            active[future] = row
                            future.add_done_callback(lambda _: store.wakeup.set())
                    store.wakeup.wait(0.2 if active else 30)
                except Exception:
                    logger.exception("Task worker will retry after a database error")
                    self.stop_event.wait(1)
        except Exception:
            logger.exception("Persistent task worker stopped unexpectedly")
        finally:
            self.stop_event.set()
            if job_pool:
                job_pool.shutdown(wait=True, cancel_futures=True)
            if step_pool:
                step_pool.shutdown(wait=True, cancel_futures=True)
            self.is_owner.clear()
            if lock is not None:
                lock.close()


runner = TaskRunner()
