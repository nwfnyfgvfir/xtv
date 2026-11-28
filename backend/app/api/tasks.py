from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, defer

from app.db import SessionLocal, get_db
from app.deps import require_auth
from app.models import BackgroundJob, BackgroundJobItem
from app.schemas import TaskItemOut, TaskOut
from app.services import task_store as store
from app.services.library_revision import revisions_snapshot
from app.services.task_events import current_seq, notify_task_event, subscribe_events

HEARTBEAT_INTERVAL = 20.0
SNAPSHOT_MAX_AGE = 5.0


def prevent_caching(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/tasks", dependencies=[Depends(require_auth), Depends(prevent_caching)])


def require_job(db: Session, job_id: str) -> BackgroundJob:
    job = db.get(BackgroundJob, job_id)
    if job is None:
        raise HTTPException(404, "task not found")
    return job


def conflict(exc: store.TaskConflict) -> HTTPException:
    return HTTPException(409, str(exc), headers={"X-Task-Id": exc.job_id} if exc.job_id else None)


def _build_overview_payload(db: Session) -> dict[str, Any]:
    jobs = db.query(BackgroundJob).options(defer(BackgroundJob.scan_manifest_json), defer(BackgroundJob.params_json))
    recent = (
        jobs
        .order_by(BackgroundJob.created_at.desc(), BackgroundJob.job_id.desc())
        .limit(50)
        .all()
    )
    active = (
        jobs
        .filter(BackgroundJob.status.in_(store.ACTIVE))
        .order_by(BackgroundJob.created_at.desc(), BackgroundJob.job_id.desc())
        .limit(200)
        .all()
    )
    merged = {job.job_id: job for job in (*active, *recent)}
    tasks = [task.model_dump(mode="json") for task in store.tasks_out(db, list(merged.values()))]
    return {
        "tasks": tasks,
        "library_revisions": {str(k): v for k, v in revisions_snapshot().items()},
    }


def _read_overview_frame() -> str:
    with SessionLocal() as db:
        payload = _build_overview_payload(db)
    return f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


class TaskStreamSnapshot:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.sequence = -1
        self.expires = 0.0
        self.frame = ""

    async def get_frame(self) -> str:
        async with self.lock:
            sequence = current_seq()
            # The task worker can run in another process without our notifier.
            if sequence != self.sequence or time.monotonic() >= self.expires:
                self.frame = await run_in_threadpool(_read_overview_frame)
                self.sequence = sequence
                self.expires = time.monotonic() + SNAPSHOT_MAX_AGE
            return self.frame


@router.get("", response_model=list[TaskOut])
def list_tasks(
    db: Session = Depends(get_db),
    active_only: bool = False,
    library_id: int | None = None,
    media_id: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    query = db.query(BackgroundJob).options(defer(BackgroundJob.scan_manifest_json), defer(BackgroundJob.params_json))
    if active_only:
        query = query.filter(BackgroundJob.status.in_(store.ACTIVE))
    if library_id is not None:
        query = query.filter_by(library_id=library_id)
    if media_id is not None:
        query = query.filter_by(media_id=media_id)
    rows = (
        query.order_by(BackgroundJob.created_at.desc(), BackgroundJob.job_id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return store.tasks_out(db, rows)


@router.get("/overview")
def tasks_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Single-request snapshot combining active + recent tasks and library revisions."""
    return _build_overview_payload(db)


@router.get("/stream")
async def stream_tasks(
    request: Request,
    max_events: int | None = Query(None, ge=1, le=1000),
):
    """Server-Sent Events stream for task progress and library revision updates."""
    snapshot = getattr(request.app.state, "task_stream_snapshot", None)
    if snapshot is None:
        snapshot = request.app.state.task_stream_snapshot = TaskStreamSnapshot()

    async def event_generator():
        sent = 0
        last_frame = None
        heartbeat_at = time.monotonic() + HEARTBEAT_INTERVAL
        with subscribe_events() as ev:
            while not await request.is_disconnected():
                ev.clear()
                frame = await snapshot.get_frame()
                now = time.monotonic()
                if frame != last_frame:
                    last_frame = frame
                    heartbeat_at = now + HEARTBEAT_INTERVAL
                    yield frame
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        break
                elif now >= heartbeat_at:
                    heartbeat_at = now + HEARTBEAT_INTERVAL
                    yield ": keepalive\n\n"
                try:
                    await asyncio.wait_for(ev.wait(), timeout=max(0, heartbeat_at - time.monotonic()))
                except asyncio.TimeoutError:
                    continue
                # Coalesce rapid per-item bursts to ~3 updates/sec max.
                await asyncio.sleep(0.3)

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)


@router.delete("/history")
def clear_history(db: Session = Depends(get_db)):
    count = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.status.in_(store.TERMINAL))
        .delete(synchronize_session=False)
    )
    db.commit()
    notify_task_event()
    return {"deleted": count}


@router.delete("/{job_id}", status_code=204)
def delete_history_item(job_id: str, db: Session = Depends(get_db)):
    require_job(db, job_id)
    count = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.job_id == job_id, BackgroundJob.status.in_(store.TERMINAL))
        .delete(synchronize_session=False)
    )
    if not count:
        raise HTTPException(409, "请先取消并等待任务停止，再删除记录")
    db.commit()
    notify_task_event()


@router.get("/{job_id}", response_model=TaskOut)
def get_task(job_id: str, db: Session = Depends(get_db)):
    return store.task_out(db, require_job(db, job_id))


@router.get("/{job_id}/items", response_model=list[TaskItemOut])
def get_items(
    job_id: str,
    db: Session = Depends(get_db),
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    require_job(db, job_id)
    query = db.query(BackgroundJobItem).filter_by(job_id=job_id)
    if status:
        query = query.filter_by(status=status)
    return [
        TaskItemOut(
            id=row.id,
            phase=row.phase,
            label=row.label,
            media_id=row.media_id,
            status=row.status,
            error=row.error,
        )
        for row in query.order_by(BackgroundJobItem.id).offset(offset).limit(limit)
    ]


@router.post("/{job_id}/{action}", response_model=TaskOut)
def control_task(job_id: str, action: str, db: Session = Depends(get_db)):
    operation = {
        "cancel": store.cancel, "resume": store.resume, "retry": store.retry_failed,
        "confirm-prune": store.confirm_scan_prune,
    }.get(action)
    if operation is None:
        raise HTTPException(404, "unknown task action")
    try:
        job = operation(db, require_job(db, job_id))
        return store.task_out(db, job)
    except store.TaskConflict as exc:
        raise conflict(exc) from exc
