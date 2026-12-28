from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
import time
from collections.abc import Iterable
from datetime import timedelta

import httpx
from sqlalchemy import event, func
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, object_session

from app.db import SessionLocal
from app.models import Actor, AppSetting, ImageBackup, MediaItem, utcnow
from app.services.http_client import close_loop_client, register_loop_client
from app.services.images import (
    MAX_IMAGE_BYTES,
    fetch_image,
    image_content_type,
    original_image_url,
    rewrite_image_url,
    scraped_image_path,
    site_image_path,
    site_image_url,
    store_image_bytes,
    stored_image_name,
    validate_proxy_url,
)

logger = logging.getLogger(__name__)

BACKFILL_DONE_KEY = "image_backups_backfilled_v1"
_SCRAPED_FILENAME_RE = re.compile(r"^[0-9a-f]{64}\.(?:jpg|png|webp|gif|avif)$")
_RECENT_FILE_GRACE_SEC = 60.0


def image_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


def queue_images(db, urls, *, provider=None, provider_id=None):
    rows = {}
    for value in urls:
        if not value:
            continue
        url = original_image_url(value)
        if url and url.startswith(("http://", "https://")):
            key = image_key(url)
            rows[key] = dict(
                url_hash=key,
                url=url,
                provider=provider,
                provider_id=provider_id,
                status="pending",
                attempts=0,
                retry_at=utcnow(),
                updated_at=utcnow(),
            )
    if rows:
        db.execute(
            insert(ImageBackup)
            .values(list(rows.values()))
            .on_conflict_do_nothing(index_elements=["url_hash"])
        )
        db.info["queued_image_backups"] = True


@event.listens_for(Session, "after_commit")
def notify_committed_backups(db):
    if db.info.pop("queued_image_backups", False):
        worker.notify()


@event.listens_for(Session, "after_rollback")
def discard_rolled_back_notification(db):
    db.info.pop("queued_image_backups", None)


def preload_backup_map(db: Session | None, items: Iterable[ object ], fields: tuple[str, ...]) -> dict[str, str]:
    """Batch-resolve local backup paths for a page of ORM items in a single SQL query."""
    if db is None:
        return {}
    keys: set[str] = set()
    for item in items:
        for field in fields:
            url = original_image_url(getattr(item, field, None))
            if url and url.startswith(("http://", "https://")):
                keys.add(image_key(url))
    if not keys:
        return {}
    rows = (
        db.query(ImageBackup.url_hash, ImageBackup.local_name)
        .filter(
            ImageBackup.url_hash.in_(keys),
            ImageBackup.status == "done",
            ImageBackup.local_name.isnot(None),
        )
        .all()
    )
    return {url_hash: f"/api/images/scraped/{local_name}" for url_hash, local_name in rows if local_name}


def local_image_urls(item, fields, *, backup_map: dict[str, str] | None = None):
    """Resolve all available backups for one ORM item (uses preloaded map when provided)."""
    values = {field: original_image_url(getattr(item, field, None)) for field in fields}
    if backup_map is not None:
        backups = backup_map
    else:
        db = object_session(item)
        keys = {
            image_key(url)
            for url in values.values()
            if url and url.startswith(("http://", "https://"))
        }
        backups = {}
        if db is not None and keys:
            backups = {
                row.url_hash: "/api/images/scraped/" + row.local_name
                for row in db.query(ImageBackup).filter(
                    ImageBackup.url_hash.in_(keys),
                    ImageBackup.status == "done",
                    ImageBackup.local_name.isnot(None),
                )
            }
    return {
        field: site_image_url(
            url
            if url and url.startswith("/api/images/scraped/")
            else backups.get(image_key(url))
            if url
            else None
        )
        for field, url in values.items()
    }


def is_known_backup_url(db: Session, url: str) -> bool:
    """Return True if url belongs to a registered library artwork backup entry."""
    return (
        db.query(ImageBackup.url_hash)
        .filter(ImageBackup.url_hash == image_key(url))
        .first()
        is not None
    )


def read_saved_image(db: Session, url: str) -> tuple[str, bytes] | None:
    """Let the site proxy reuse the same permanent backup as the browser fallback."""
    try:
        row = db.get(ImageBackup, image_key(url))
        if not row or row.status != "done" or not row.local_name:
            return None
        path = scraped_image_path(row.local_name)
        if path is None:
            return None
        with path.open("rb") as file:
            body = file.read(MAX_IMAGE_BYTES + 1)
        content_type = image_content_type(body)
        # A truncated file can retain a valid image header. Do not serve the
        # same broken bytes again when the browser falls back to the proxy.
        if content_type and stored_image_name(body) == row.local_name:
            return content_type, body
    except OSError:
        pass
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Could not read the image backup record")
    return None


def save_queued_image(db: Session, url: str, body: bytes, *, from_cache: bool = False) -> None:
    """Persist proxy responses for known library artwork, never arbitrary proxy URLs."""
    try:
        row = db.get(ImageBackup, image_key(url))
        if row is None:
            return
        if from_cache and row.status == "done":
            # Repair the same file only. The worker may have saved newer art.
            if row.local_name == stored_image_name(body):
                store_image_bytes(body)
            return
        local = store_image_bytes(body)
        if not local:
            return
        row.status, row.local_name = "done", local.rsplit("/", 1)[-1]
        row.updated_at = utcnow()
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Could not record the image backup")


def _extract_scraped_name(raw: str | None) -> str | None:
    if not raw:
        return None
    path = site_image_path(raw) or raw
    if path.startswith("/api/images/scraped/"):
        name = path.removeprefix("/api/images/scraped/").split("?", 1)[0]
        if _SCRAPED_FILENAME_RE.fullmatch(name):
            return name
    return None


def _collect_references(db: Session) -> tuple[set[str], set[str]]:
    """Return (referenced_url_hashes, directly_referenced_scraped_filenames)."""
    hashes: set[str] = set()
    direct_files: set[str] = set()

    for cover, thumb, backdrop in db.query(
        MediaItem.cover_url, MediaItem.thumb_url, MediaItem.backdrop_url
    ).yield_per(500):
        for raw in (cover, thumb, backdrop):
            if not raw:
                continue
            direct = _extract_scraped_name(raw)
            if direct:
                direct_files.add(direct)
                continue
            orig = original_image_url(raw)
            if orig and orig.startswith(("http://", "https://")):
                hashes.add(image_key(orig))

    for (img,) in db.query(Actor.image_url).filter(Actor.image_url.isnot(None)).yield_per(500):
        direct = _extract_scraped_name(img)
        if direct:
            direct_files.add(direct)
            continue
        orig = original_image_url(img)
        if orig and orig.startswith(("http://", "https://")):
            hashes.add(image_key(orig))

    return hashes, direct_files


def _scan_orphan_files(db: Session, referenced_hashes: set[str], direct_files: set[str]) -> list[tuple[str, int]]:
    from app.config import get_settings

    kept_files = set(direct_files)
    for url_hash, local_name, status in db.query(
        ImageBackup.url_hash, ImageBackup.local_name, ImageBackup.status
    ).yield_per(500):
        if local_name and (url_hash in referenced_hashes or status == "running"):
            kept_files.add(local_name)

    images_dir = get_settings().data_dir_path / "scraped-images"
    if not images_dir.is_dir():
        return []
    now = time.time()
    orphans: list[tuple[str, int]] = []
    try:
        for entry in images_dir.iterdir():
            if not _SCRAPED_FILENAME_RE.fullmatch(entry.name) or entry.name in kept_files:
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            if not entry.is_file() or (now - st.st_mtime) < _RECENT_FILE_GRACE_SEC:
                continue
            orphans.append((entry.name, st.st_size))
    except OSError:
        return []
    return orphans


def backup_status(db: Session) -> dict[str, int]:
    counts = dict(
        db.query(ImageBackup.status, func.count(ImageBackup.url_hash))
        .group_by(ImageBackup.status)
        .all()
    )
    ref_hashes, direct_files = _collect_references(db)
    orphans = _scan_orphan_files(db, ref_hashes, direct_files)
    return {
        "saved": counts.get("done", 0),
        "pending": counts.get("pending", 0),
        "running": counts.get("running", 0),
        "orphan_files": len(orphans),
        "orphan_bytes": sum(size for _, size in orphans),
    }


def cleanup_orphan_backups(db: Session) -> dict[str, int]:
    """Delete unreferenced ImageBackup rows and unreferenced /data/scraped-images files."""
    from app.config import get_settings
    from app.services.card_images import card_path

    ref_hashes, direct_files = _collect_references(db)
    all_rows = db.query(ImageBackup.url_hash, ImageBackup.status).all()
    orphan_hashes = [
        h for h, st in all_rows if st != "running" and h not in ref_hashes
    ]
    deleted_records = 0
    for offset in range(0, len(orphan_hashes), 400):
        chunk = orphan_hashes[offset : offset + 400]
        deleted_records += (
            db.query(ImageBackup)
            .filter(ImageBackup.url_hash.in_(chunk), ImageBackup.status != "running")
            .delete(synchronize_session=False)
        )
    db.commit()

    orphans = _scan_orphan_files(db, ref_hashes, direct_files)
    images_dir = get_settings().data_dir_path / "scraped-images"
    deleted_files = 0
    freed_bytes = 0
    for name, size in orphans:
        target = images_dir / name
        try:
            target.unlink()
            deleted_files += 1
            freed_bytes += size
            card_path(target).unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Failed to remove orphan image %s", name, exc_info=True)

    return {
        "deleted_records": deleted_records,
        "deleted_files": deleted_files,
        "freed_bytes": freed_bytes,
    }


async def download_image(url, *, provider=None, provider_id=None):
    original = validate_proxy_url(url)
    target = rewrite_image_url(original, provider=provider, provider_id=provider_id)
    if not target:
        raise ValueError("Image proxy configuration is invalid")
    if target.startswith("/") or site_image_path(target) is not None:
        target = original
    _, body = await fetch_image(target, referer_url=original)
    local = store_image_bytes(body)
    if not local:
        raise ValueError("Response is not a supported raster image")
    return local.rsplit("/", 1)[-1]


class ImageBackupWorker:
    def __init__(self, factory=SessionLocal, can_run=None):
        self.factory, self.can_run = factory, can_run
        self.thread = None
        self.loop = None
        self.event = None
        self.tasks = []
        self.stopped = threading.Event()

    def notify(self):
        if self.loop and self.event and not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self.event.set)
            except RuntimeError:
                pass  # The persisted queue remains available after shutdown.

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stopped.clear()
        self.thread = threading.Thread(target=self._run, name="image-backups", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        if self.loop and not self.loop.is_closed():
            for task in self.tasks:
                try:
                    self.loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    break
        if self.thread:
            self.thread.join(timeout=5)

    def backfill(self):
        with self.factory() as db:
            db.query(ImageBackup).filter_by(status="running").update({"status": "pending"})
            flag = db.get(AppSetting, BACKFILL_DONE_KEY)
            already_done = bool(flag and flag.value == "1")
            db.commit()
        if already_done:
            return
        for model, fields in (
            (MediaItem, ("cover_url", "thumb_url", "backdrop_url")),
            (Actor, ("image_url",)),
        ):
            cursor = 0
            while not self.stopped.is_set():
                with self.factory() as db:
                    rows = (
                        db.query(model)
                        .filter(model.id > cursor)
                        .order_by(model.id)
                        .limit(200)
                        .all()
                    )
                    if not rows:
                        break
                    for item in rows:
                        queue_images(
                            db,
                            [getattr(item, field) for field in fields],
                            provider=item.provider if model is MediaItem else None,
                            provider_id=item.provider_id if model is MediaItem else None,
                        )
                    cursor = rows[-1].id
                    db.commit()
        if not self.stopped.is_set():
            with self.factory() as db:
                db.merge(AppSetting(key=BACKFILL_DONE_KEY, value="1"))
                db.commit()

    def claim(self):
        with self.factory() as db:
            row = (
                db.query(ImageBackup)
                .filter(ImageBackup.status == "pending", ImageBackup.retry_at <= utcnow())
                .order_by(ImageBackup.retry_at)
                .first()
            )
            if row is None:
                return None
            result = (row.url_hash, row.url, row.provider, row.provider_id)
            row.status = "running"
            db.commit()
            return result

    async def process(self, entry):
        key, url, provider, provider_id = entry
        local = None
        try:
            local = await download_image(url, provider=provider, provider_id=provider_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            reason = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                reason = f"HTTP {exc.response.status_code}"
            elif isinstance(exc, ValueError) and str(exc) in {
                "Image exceeds the size limit",
                "Response is not a supported raster image",
                "Response is not a supported image",
                "Image proxy configuration is invalid",
                "Too many image redirects",
                "blocked ip",
                "blocked host",
            }:
                reason = str(exc)
            logger.warning("Image backup failed (%s); retry scheduled for image=%s", reason, key)
        finally:
            with self.factory() as db:
                row = db.get(ImageBackup, key)
                # A simultaneous site-proxy request may already have saved a valid copy.
                if row and (local or row.status != "done"):
                    row.status = "done" if local else "pending"
                    if local:
                        row.local_name = local
                    elif not self.stopped.is_set():
                        row.attempts += 1
                        row.retry_at = utcnow() + timedelta(
                            seconds=min(60 * 2 ** min(row.attempts - 1, 6), 3600)
                        )
                    row.updated_at = utcnow()
                    db.commit()

    async def consume(self):
        while not self.stopped.is_set():
            entry = self.claim()
            if entry:
                await self.process(entry)
            else:
                self.event.clear()
                try:
                    await asyncio.wait_for(self.event.wait(), timeout=30)
                except asyncio.TimeoutError:
                    pass

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        register_loop_client(self.loop)
        self.event = asyncio.Event()
        self.tasks = [asyncio.create_task(self.consume()) for _ in range(2)]
        try:
            await asyncio.gather(*self.tasks)
        finally:
            await close_loop_client(self.loop)

    def _run(self):
        from app.services.task_runner import runner

        can_run = self.can_run or runner.is_owner.is_set
        while not self.stopped.is_set() and not can_run():
            self.stopped.wait(1)
        if self.stopped.is_set():
            return
        try:
            self.backfill()
            asyncio.run(self.serve())
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Image backup worker stopped unexpectedly")


worker = ImageBackupWorker()
