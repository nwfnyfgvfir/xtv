from __future__ import annotations

import json
import threading
import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import BackgroundJob, BackgroundJobItem, Library, MediaItem, utcnow
from app.schemas import TaskOut
from app.services import task_control

ACTIVE = ("pending", "running", "cancelling")
TERMINAL = ("done", "error", "cancelled", "interrupted")
wakeup = threading.Event()


class TaskConflict(Exception):
    def __init__(self, message: str, job_id: str | None = None):
        super().__init__(message)
        self.job_id = job_id


def source_snapshot() -> dict[str, Any]:
    settings = get_settings()
    # Connection credentials stay in settings, never in task rows or responses.
    fields = ["scrape_source", "scrape_source_priority", "auto_scrape", "scan_extensions"]
    fields.extend(("metatube_provider_priority", "stash_scraper_priority"))
    snapshot = {key: getattr(settings, key) for key in fields}
    snapshot["scrape_source"] = settings.scrape_source if settings.scrape_source in {"metatube", "stash"} else "metatube"
    try:
        priority = json.loads(settings.scrape_source_priority) if settings.scrape_source_priority else []
    except (TypeError, ValueError):
        priority = []
    snapshot["scrape_source_priority"] = json.dumps(
        list(dict.fromkeys(source for source in priority if source in {"metatube", "stash"})),
        ensure_ascii=False,
        separators=(",", ":"),
    ) if isinstance(priority, list) else ""
    return snapshot


def resource_key(kind: str, library_id: int | None, media_id: int | None) -> str:
    return f"{kind}:{media_id if kind == 'rescrape' else library_id}"


def active_for_library(db: Session, library_id: int) -> bool:
    return db.query(BackgroundJob.job_id).filter(
        BackgroundJob.library_id == library_id, BackgroundJob.status.in_(ACTIVE),
    ).first() is not None


def task_out(db: Session, job: BackgroundJob) -> TaskOut:
    return tasks_out(db, [job])[0]


def tasks_out(db: Session, jobs: Sequence[BackgroundJob]) -> list[TaskOut]:
    if not jobs:
        return []
    job_ids = [job.job_id for job in jobs]
    running_counts = dict(db.execute(
        select(BackgroundJobItem.job_id, func.count()).where(
            BackgroundJobItem.job_id.in_(job_ids), BackgroundJobItem.status == "running", BackgroundJobItem.phase == "scrape",
        ).group_by(BackgroundJobItem.job_id)
    ).all())

    # Seek the first ten failures per task using the (job_id, status, id) index.
    failed_ids = (
        select(BackgroundJobItem.id).where(
            BackgroundJobItem.job_id == BackgroundJob.job_id, BackgroundJobItem.status == "failed",
        ).order_by(BackgroundJobItem.id).limit(10).correlate(BackgroundJob)
    )
    errors: dict[str, list[str]] = defaultdict(list)
    for job_id, label, error in db.execute(
        select(BackgroundJob.job_id, BackgroundJobItem.label, BackgroundJobItem.error)
        .select_from(BackgroundJob).join(BackgroundJobItem, BackgroundJobItem.id.in_(failed_ids))
        .where(BackgroundJob.job_id.in_(job_ids)).order_by(BackgroundJobItem.id)
    ):
        errors[job_id].append(f"{label}: {error}")

    retry_ids = [job.job_id for job in jobs if job.library_id is not None and job.status in TERMINAL and job.failed > 0]
    retried = set(db.scalars(select(BackgroundJob.parent_id).where(BackgroundJob.parent_id.in_(retry_ids)))) if retry_ids else set()
    target_ids = {job.media_id for job in jobs if job.kind == "rescrape" and job.media_id is not None}
    existing_targets = set(db.scalars(select(MediaItem.id).where(MediaItem.id.in_(target_ids)))) if target_ids else set()

    tasks = []
    for job in jobs:
        fields = {key: getattr(job, key) for key in (
            "job_id", "kind", "status", "library_id", "library_name", "media_id", "media_label", "parent_id",
            "phase", "current", "total", "processed", "succeeded", "failed", "skipped",
            "scanned", "created", "scraped", "removed", "message", "cancel_requested",
            "created_at", "updated_at", "finished_at", "prune_confirmation_count",
        )}
        target_exists = job.library_id is not None and (job.kind != "rescrape" or job.media_id in existing_targets)
        tasks.append(TaskOut(
            **fields,
            running_items=running_counts.get(job.job_id, 0),
            errors=errors.get(job.job_id, []),
            retryable=target_exists and job.job_id in retry_ids and job.job_id not in retried,
            resumable=target_exists and (job.status in {"interrupted", "cancelled"} or job.status == "error" and job.failed == 0),
        ))
    return tasks


def enqueue(db: Session, kind: str, library: Library, *, media_id: int | None = None,
            inputs: dict[str, Any] | None = None) -> BackgroundJob:
    settings = source_snapshot()
    if kind == "rescrape" and inputs and inputs.get("scrape_source"):
        settings["scrape_source"] = inputs["scrape_source"]
    params = {"settings": settings, "inputs": inputs or {}, "library_path": library.path}
    key = resource_key(kind, library.id, media_id)
    existing = db.query(BackgroundJob).filter_by(active_key=key).first()
    if existing:
        if json.loads(existing.params_json) != params:
            raise TaskConflict("已有参数不同的任务正在执行，请先取消或等待完成", existing.job_id)
        return existing
    job = BackgroundJob(job_id=uuid.uuid4().hex, kind=kind, library_id=library.id,
        library_name=library.name, media_id=media_id, active_key=key,
        params_json=json.dumps(params, ensure_ascii=False, sort_keys=True), message="等待执行")
    if media_id:
        media = db.get(MediaItem, media_id)
        job.media_label = media.filename if media else None
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(BackgroundJob).filter_by(active_key=key).one_or_none()
        if existing is None:
            raise
        if json.loads(existing.params_json) != params:
            raise TaskConflict("已有参数不同的任务正在执行，请先取消或等待完成", existing.job_id)
        return existing
    wakeup.set()
    from app.services.task_events import notify_task_event

    notify_task_event()
    return job


def cancel(db: Session, job: BackgroundJob) -> BackgroundJob:
    if job.status not in ACTIVE:
        return job
    task_control.request_cancel(job.job_id)
    queued = BackgroundJob.status == 'pending'
    # Evaluate the current row atomically: a stale API read must not turn a
    # finished task back into an eternally "cancelling" task.
    db.query(BackgroundJob).filter(BackgroundJob.job_id == job.job_id,
        BackgroundJob.status.in_(ACTIVE)).update({
            'cancel_requested': True,
            'status': case((queued, 'cancelled'), else_='cancelling'),
            'active_key': case((queued, None), else_=BackgroundJob.active_key),
            'finished_at': case((queued, utcnow()), else_=BackgroundJob.finished_at),
            'updated_at': utcnow(),
            'message': case((queued, '已取消，未完成条目可继续'), else_='正在停止任务，已请求中断当前操作'),
        }, synchronize_session=False)
    db.commit()
    db.refresh(job)
    if job.status not in ACTIVE:
        task_control.clear(job.job_id)
    wakeup.set()
    from app.services.task_events import notify_task_event

    notify_task_event()
    return job


def confirm_scan_prune(db: Session, job: BackgroundJob) -> BackgroundJob:
    if job.kind != "scan" or job.status not in TERMINAL or not job.prune_confirmation_count:
        raise TaskConflict("此扫描任务没有待确认的清理")
    confirmation = json.loads(job.scan_manifest_json).get("prune_confirmation")
    library = db.get(Library, job.library_id) if job.library_id is not None else None
    if not confirmation or library is None or library.path != json.loads(job.params_json).get("library_path"):
        raise TaskConflict("媒体库目录已变更，请新建扫描任务")
    return enqueue(db, "scan", library, inputs={"prune_confirmation": confirmation})


def _require_free(db: Session, job: BackgroundJob) -> str:
    if job.library_id is None or db.get(Library, job.library_id) is None:
        raise TaskConflict("该任务的媒体库已不存在")
    if job.kind == "rescrape" and db.get(MediaItem, job.media_id) is None:
        raise TaskConflict("该任务的影片已不存在")
    if job.kind == "scan" and db.get(Library, job.library_id).path != json.loads(job.params_json).get("library_path"):
        raise TaskConflict("媒体库目录已变更，请新建扫描任务")
    key = resource_key(job.kind, job.library_id, job.media_id)
    existing = db.query(BackgroundJob).filter_by(active_key=key).first()
    if existing:
        raise TaskConflict("该资源已有任务正在执行，请先取消或等待完成", existing.job_id)
    return key


def resume(db: Session, job: BackgroundJob) -> BackgroundJob:
    if job.status in ACTIVE:
        return job
    if not task_out(db, job).resumable:
        raise TaskConflict("该任务无法继续，可重试失败条目")
    job.active_key = _require_free(db, job)
    task_control.clear(job.job_id)
    job.status, job.cancel_requested, job.finished_at = "pending", False, None
    db.query(BackgroundJobItem).filter_by(job_id=job.job_id, status="running").update({"status": "pending"})
    job.message = "等待继续未完成条目"
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise TaskConflict("该资源已有任务正在执行，请先取消或等待完成") from exc
    wakeup.set()
    from app.services.task_events import notify_task_event

    notify_task_event()
    return job


def retry_failed(db: Session, job: BackgroundJob) -> BackgroundJob:
    if job.status not in TERMINAL or job.failed == 0:
        raise TaskConflict("只有已结束任务的失败条目可以重试")
    existing = db.query(BackgroundJob).filter_by(parent_id=job.job_id).first()
    if existing:
        return existing
    key = _require_free(db, job)
    params = json.loads(job.params_json)
    params["retry_only"] = True
    retry = BackgroundJob(job_id=uuid.uuid4().hex, kind=job.kind, library_id=job.library_id,
        library_name=job.library_name, media_id=job.media_id, media_label=job.media_label, parent_id=job.job_id,
        active_key=key, params_json=json.dumps(params, ensure_ascii=False), manifest_ready=True,
        scan_manifest_json=job.scan_manifest_json,
        message="等待重试失败条目")
    try:
        db.add(retry)
        db.flush()
        failed_items = db.query(BackgroundJobItem).filter_by(job_id=job.job_id, status="failed").all()
        for item in failed_items:
            db.add(BackgroundJobItem(job_id=retry.job_id, item_key=item.item_key, phase=item.phase,
                label=item.label, path=item.path, media_id=item.media_id))
        retry.total = len(failed_items)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = db.query(BackgroundJob).filter_by(parent_id=job.job_id).first()
        if existing:
            return existing
        raise TaskConflict("该资源已有任务正在执行，请先取消或等待完成") from exc
    wakeup.set()
    from app.services.task_events import notify_task_event

    notify_task_event()
    return retry


def recount(db: Session, job: BackgroundJob) -> None:
    rows = db.query(BackgroundJobItem).filter_by(job_id=job.job_id).all()
    job.total = len(rows)
    job.succeeded = sum(item.status == "succeeded" for item in rows)
    job.failed = sum(item.status == "failed" for item in rows)
    job.skipped = sum(item.status == "skipped" for item in rows)
    job.processed = job.succeeded + job.failed + job.skipped
    for key in ("scanned", "created", "scraped", "removed"):
        if key == "scanned" and job.kind == "scan" and not json.loads(job.params_json).get("retry_only"):
            continue
        setattr(job, key, sum(json.loads(item.result_json or "{}").get(key, 0) for item in rows if item.status == "succeeded"))


def finish_item(db: Session, job: BackgroundJob, item: BackgroundJobItem,
                status: str, result: dict[str, int] | None = None, error: str | None = None, *, commit: bool = True) -> None:
    item.status, item.error = status, error
    item.result_json = json.dumps(result or {})
    db.flush()
    increments = {"processed": 1, status: 1, **(result or {})}
    updates = {key: getattr(BackgroundJob, key) + value for key, value in increments.items()}
    updates['updated_at'] = utcnow()
    db.query(BackgroundJob).filter_by(job_id=job.job_id).update(updates, synchronize_session=False)
    db.expire(job, [*increments, 'updated_at'])
    if commit:
        db.commit()
        from app.services.task_events import notify_task_event

        notify_task_event()


def add_item(db: Session, job: BackgroundJob, phase: str, key: str, label: str,
             *, path: str | None = None, media_id: int | None = None) -> None:
    db.add(BackgroundJobItem(job_id=job.job_id, item_key=key, phase=phase,
        label=label[:512], path=path, media_id=media_id))
    job.total += 1
