import asyncio
from contextlib import aclosing
from types import SimpleNamespace

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session


def test_task_overview_batches_running_counts_errors_and_targets(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from app.api.tasks import _build_overview_payload
    from app.db import Base
    from app.models import BackgroundJob, BackgroundJobItem, Library, MediaItem

    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(Library(id=1, name="Test library", path="local"))
            db.add(MediaItem(id=1, library_id=1, path="/media/test.mp4", filename="test.mp4"))
            db.add_all(BackgroundJob(job_id=f"scan-{i}", kind="scan", status="done", library_id=1) for i in range(44))
            db.add_all([
                BackgroundJob(job_id="working", kind="scan", status="running", library_id=1),
                BackgroundJob(job_id="failed", kind="scan", status="done", library_id=1, failed=12),
                BackgroundJob(job_id="retried", kind="scan", status="done", library_id=1, failed=1),
                BackgroundJob(job_id="retry-child", kind="scan", status="done", library_id=1, parent_id="retried"),
                BackgroundJob(job_id="present", kind="rescrape", status="interrupted", library_id=1, media_id=1),
                BackgroundJob(job_id="missing", kind="rescrape", status="cancelled", library_id=1, media_id=2),
            ])
            db.add_all(BackgroundJobItem(
                job_id="failed", phase="index", item_key=f"error-{i}", label=f"File {i}",
                status="failed", error="Failed",
            ) for i in range(12))
            db.add_all(BackgroundJobItem(
                job_id="working", phase=phase, item_key=f"running-{i}", label="File", status="running",
            ) for i, phase in enumerate(("scrape", "scrape", "index")))
            db.commit()

            statements = []

            @event.listens_for(engine, "before_cursor_execute")
            def record_select(_conn, _cursor, statement, _parameters, _context, _executemany):
                if statement.lstrip().upper().startswith("SELECT"):
                    statements.append(statement)

            payload = _build_overview_payload(db)
            tasks = {task["job_id"]: task for task in payload["tasks"]}
            assert len(tasks) == 50
            assert payload["tasks"][0]["job_id"] == "working"
            assert tasks["working"]["running_items"] == 2
            assert tasks["failed"]["errors"] == [f"File {i}: Failed" for i in range(10)]
            assert tasks["failed"]["retryable"]
            assert not tasks["retried"]["retryable"]
            assert tasks["present"]["resumable"] and not tasks["missing"]["resumable"]
            assert len(statements) <= 6
            assert all("scan_manifest_json" not in statement for statement in statements)
    finally:
        engine.dispose()


def test_task_stream_shares_snapshots_and_only_sends_heartbeats_when_idle(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from app.api import tasks
    from app.services.task_events import notify_task_event

    frames = 0
    value = 1

    def read_frame():
        nonlocal frames
        frames += 1
        return f"data: {value}\n\n"

    monkeypatch.setattr(tasks, "_read_overview_frame", read_frame)
    monkeypatch.setattr(tasks, "HEARTBEAT_INTERVAL", 0.08)
    monkeypatch.setattr(tasks, "SNAPSHOT_MAX_AGE", 0.04)

    async def is_disconnected():
        return False

    async def read_streams():
        nonlocal value
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()), is_disconnected=is_disconnected)
        first, second = await asyncio.gather(tasks.stream_tasks(request, 3), tasks.stream_tasks(request, 3))
        async with aclosing(first.body_iterator) as one, aclosing(second.body_iterator) as two:
            assert await asyncio.gather(anext(one), anext(two)) == ["data: 1\n\n"] * 2
            assert frames == 1
            assert await asyncio.gather(anext(one), anext(two)) == [": keepalive\n\n"] * 2

            value = 2
            # SQLite changes from another process can be detected at the idle recheck.
            assert await asyncio.gather(anext(one), anext(two)) == ["data: 2\n\n"] * 2
            before_update = frames
            value = 3
            notify_task_event()
            assert await asyncio.gather(anext(one), anext(two)) == ["data: 3\n\n"] * 2
            assert frames == before_update + 1

    asyncio.run(read_streams())
