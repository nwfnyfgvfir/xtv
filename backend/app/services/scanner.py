from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, reserve_sqlite_writer
from app.models import Library, MediaItem
from app.services.actors import delete_orphan_actors
from app.services.jobs import ScanJob, job_store
from app.services.library_revision import bump_revision
from app.services.naming import source_name, subtitle_flag
from app.services.scrape import scrape_media_item
from app.services.strm import read_strm_target
from app.services.scan_files import FileMove, apply_source_name, file_identity, iter_files, scan_scope_reason
from app.services.subtitles import plan_sidecar_renames

logger = logging.getLogger(__name__)


def resolve_library_path(lib: Library) -> Path:
    return resolve_library_root(lib.path)


def resolve_library_root(path: str) -> Path:
    settings = get_settings()
    p = Path(path)
    if not p.is_absolute():
        p = settings.media_root_path / p
    return p.resolve()


def _is_media_file(path: Path, exts: set[str]) -> bool:
    ext = path.suffix.lower().lstrip(".")
    if not ext or ext not in exts:
        return False
    if not path.is_file():
        return False

    return True


def _normalize_abs(path: Path | str) -> str:
    return str(Path(path).resolve())


def scan_library_sync(db: Session, lib: Library, job: ScanJob | None = None) -> ScanJob:
    settings = get_settings()
    root = resolve_library_path(lib)
    if job is None:
        job = job_store.create(lib.id)
    job.status = "running"
    job.library_id = lib.id

    if not root.exists():
        # Do not prune when the library root is missing — avoid wiping the DB on mount glitches.
        job.status = "error"
        job.message = f"Path not found: {root}"
        job.errors.append(job.message)
        return job

    exts = settings.extension_set
    seen_paths: set[str] = set()
    for path in iter_files(root, None):
        if not _is_media_file(path, exts):
            continue
        ext = path.suffix.lower().lstrip(".")
        if ext not in exts:
            continue
        try:
            item = _ingest_file(db, lib, path, job, auto_scrape=False)
            seen_paths.add(item.path)
            job.scanned += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception("ingest failed %s", path)
            job.errors.append(f"{path.name}: {exc}")

    # Remove DB rows for files that disappeared from disk.
    existing = db.query(MediaItem).filter(MediaItem.library_id == lib.id).all()
    for item in existing:
        if Path(item.path).suffix.casefold() == ".ts":
            continue
        if item.path not in seen_paths and not scan_scope_reason(Path(item.path), root):
            db.delete(item)
            job.removed += 1

    if job.removed:
        db.flush()
        delete_orphan_actors(db)

    db.commit()
    if job.created or job.removed:
        bump_revision(lib.id)

    job.message = (
        f"scanning done scanned={job.scanned} created={job.created} "
        f"removed={job.removed}; scraping…"
    )
    if settings.auto_scrape:
        items = (
            db.query(MediaItem)
            .filter(MediaItem.library_id == lib.id, MediaItem.number.isnot(None), MediaItem.scraped_at.is_(None))
            .all()
        )
        total_scrape = len(items)
        scraped_before = job.scraped
        for idx, item in enumerate(items, start=1):
            if scan_scope_reason(Path(item.path), root) or not _is_media_file(Path(item.path), exts):
                continue
            try:
                job.message = f"scraping {idx}/{total_scrape}: {item.number}"
                ok = asyncio.run(scrape_media_item(db, item, force=False))
                if ok:
                    job.scraped += 1
            except Exception as exc:  # noqa: BLE001
                job.errors.append(f"scrape {item.number}: {exc}")
        # Cover/metadata updates should also nudge clients.
        if job.scraped > scraped_before:
            bump_revision(lib.id)

    job.status = "done"
    job.message = (
        f"scanned={job.scanned} created={job.created} "
        f"removed={job.removed} scraped={job.scraped}"
    )
    return job


def ingest_path(library_id: int, path: str | Path, *, scrape: bool | None = None) -> dict:
    """Ingest a single media file into the library (Jellyfin-style path refresh)."""
    settings = get_settings()
    p = Path(os.path.abspath(path))
    result = {"ok": False, "created": 0, "scanned": 0, "scraped": 0, "message": ""}

    db = SessionLocal()
    try:
        lib = db.get(Library, library_id)
        if not lib:
            result["message"] = "library not found"
            return result
        if scan_scope_reason(p, resolve_library_path(lib)) or not _is_media_file(p, settings.extension_set):
            result["message"] = "not a root-level media file"
            return result
        job = ScanJob(job_id="path", library_id=library_id)
        do_scrape = settings.auto_scrape if scrape is None else scrape
        _ingest_file(db, lib, p, job, auto_scrape=do_scrape)
        db.commit()
        if job.created or job.scraped:
            bump_revision(library_id)
        result.update(
            ok=True,
            created=job.created,
            scanned=1,
            scraped=job.scraped,
            message="ingested",
        )
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("ingest_path failed %s", path)
        db.rollback()
        result["message"] = str(exc)
        return result
    finally:
        db.close()


def remove_path(library_id: int, path: str | Path) -> dict:
    """Remove DB row for a path that no longer exists on disk."""
    target = Path(os.path.abspath(path))
    result = {"ok": False, "removed": 0, "message": ""}

    db = SessionLocal()
    try:
        lib = db.get(Library, library_id)
        if not lib or scan_scope_reason(target, resolve_library_path(lib)) or target.suffix.casefold() == '.ts':
            result["message"] = "not a scanned root-level path"
            return result
        abs_path = _normalize_abs(target)
        if Path(abs_path).exists():
            result["message"] = "still exists"
            return result
        q = db.query(MediaItem).filter(MediaItem.library_id == library_id, MediaItem.path == abs_path)
        n = q.delete(synchronize_session=False)
        # Also try unresolved / alternate path forms
        if n == 0:
            n = (
                db.query(MediaItem)
                .filter(MediaItem.library_id == library_id, MediaItem.path == str(path))
                .delete(synchronize_session=False)
            )
        if n:
            delete_orphan_actors(db)
        db.commit()
        if n:
            bump_revision(library_id)
        result.update(ok=True, removed=int(n), message="removed" if n else "not found")
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("remove_path failed %s", path)
        db.rollback()
        result["message"] = str(exc)
        return result
    finally:
        db.close()


def refresh_paths(library_id: int, paths: list[str] | set[str]) -> dict:
    """
    Refresh root-level files, or the library root, without visiting subdirectories.
    """
    settings = get_settings()
    exts = settings.extension_set
    summary = {
        "ok": True,
        "scanned": 0,
        "created": 0,
        "removed": 0,
        "scraped": 0,
        "errors": [],
    }
    if not paths:
        return summary

    db = SessionLocal()
    try:
        lib = db.get(Library, library_id)
        if not lib:
            summary["ok"] = False
            summary["errors"].append("library not found")
            return summary
        root = resolve_library_path(lib)
        job = ScanJob(job_id="paths", library_id=library_id)

        file_targets: list[Path] = []
        dir_targets: list[Path] = []
        missing: list[str] = []

        for raw in paths:
            p = Path(os.path.abspath(raw))
            if scan_scope_reason(p, root) or p.suffix.casefold() == '.ts':
                continue
            if p.exists() and p.is_dir():
                if p == root:
                    dir_targets.append(p)
            elif p.exists() and p.is_file():
                if _is_media_file(p, exts):
                    file_targets.append(p)
            else:
                missing.append(str(p))

        # Ingest files
        for p in file_targets:
            try:
                _ingest_file(db, lib, p, job, auto_scrape=False)
                job.scanned += 1
            except Exception as exc:  # noqa: BLE001
                logger.exception("refresh ingest failed %s", p)
                summary["errors"].append(f"{p.name}: {exc}")

        # Enumerate the root only; preserve records outside the current scan scope.
        for d in dir_targets:
            seen: set[str] = set()
            try:
                for path in iter_files(root, [str(d)]):
                    if not _is_media_file(path, exts):
                        continue
                    try:
                        item = _ingest_file(db, lib, path, job, auto_scrape=False)
                        seen.add(item.path)
                        job.scanned += 1
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("refresh dir ingest failed %s", path)
                        summary["errors"].append(f"{path.name}: {exc}")
                prefix = str(d.resolve())
                # Normalize prefix separator for SQL LIKE
                rows = (
                    db.query(MediaItem)
                    .filter(MediaItem.library_id == library_id, MediaItem.path.like(prefix + "%"))
                    .all()
                )
                for item in rows:
                    if scan_scope_reason(Path(item.path), root) or Path(item.path).suffix.casefold() == '.ts':
                        continue
                    if item.path not in seen:
                        # Only prune if truly under this dir and missing on disk
                        if not Path(item.path).exists():
                            db.delete(item)
                            job.removed += 1
            except Exception as exc:  # noqa: BLE001
                logger.exception("refresh dir failed %s", d)
                summary["errors"].append(f"{d}: {exc}")

        # Explicit missing paths → remove
        for m in missing:
            candidates = {m}
            try:
                candidates.add(_normalize_abs(m))
            except Exception:  # noqa: BLE001
                pass
            n = 0
            for cand in candidates:
                n = (
                    db.query(MediaItem)
                    .filter(MediaItem.library_id == library_id, MediaItem.path == cand)
                    .delete(synchronize_session=False)
                )
                if n:
                    break
            job.removed += int(n)

        if job.removed:
            delete_orphan_actors(db)
        db.commit()

        # Optional scrape for newly created items only
        if settings.auto_scrape and job.created:
            items = (
                db.query(MediaItem)
                .filter(
                    MediaItem.library_id == library_id,
                    MediaItem.number.isnot(None),
                    MediaItem.scraped_at.is_(None),
                )
                .order_by(MediaItem.id.desc())
                .limit(max(job.created * 2, 10))
                .all()
            )
            for item in items:
                if scan_scope_reason(Path(item.path), root) or not _is_media_file(Path(item.path), exts):
                    continue
                try:
                    ok = asyncio.run(scrape_media_item(db, item, force=False))
                    if ok:
                        job.scraped += 1
                except Exception as exc:  # noqa: BLE001
                    summary["errors"].append(f"scrape {item.number}: {exc}")

        if job.created or job.removed or job.scraped:
            bump_revision(library_id)

        summary.update(
            scanned=job.scanned,
            created=job.created,
            removed=job.removed,
            scraped=job.scraped,
        )
        return summary
    except Exception as exc:  # noqa: BLE001
        logger.exception("refresh_paths failed library=%s", library_id)
        db.rollback()
        summary["ok"] = False
        summary["errors"].append(str(exc))
        return summary
    finally:
        db.close()


def _rename_source_missing(item: MediaItem, root: Path) -> bool:
    source = Path(item.path)
    if source.parent != root:
        return False
    try:
        source.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def _find_renamed_media(
    db: Session, lib: Library, root: Path, file_stat: os.stat_result, source_type: str,
    move: FileMove | None,
) -> MediaItem | None:
    identity = file_identity(file_stat)
    if identity is None:
        return None
    matching = db.query(MediaItem).filter_by(library_id=lib.id, source_type=source_type)
    mtime = str(file_stat.st_mtime_ns)
    if move and move["identity"] == identity:
        previous = matching.filter_by(path=move["source"]).one_or_none()
        if previous is not None and _rename_source_missing(previous, root):
            if previous.file_identity == identity or (
                previous.file_identity is None and previous.file_mtime_ns == mtime
                and previous.file_size == file_stat.st_size
            ):
                return previous

    # A manual scan cannot distinguish a move from a set of hard links or
    # multiple previously indexed names for the same file.
    if file_stat.st_nlink != 1:
        return None
    candidates = matching.filter_by(
        file_identity=identity, file_mtime_ns=mtime, file_size=file_stat.st_size,
    ).limit(2).all()
    if len(candidates) == 1 and _rename_source_missing(candidates[0], root):
        return candidates[0]
    return None


def _ingest_file(
    db: Session, lib: Library, path: Path, job: ScanJob, auto_scrape: bool, *, move: FileMove | None = None,
) -> MediaItem:
    root = resolve_library_path(lib)
    resolved = path.resolve()
    if path.parent != root or resolved.parent != root:
        raise ValueError("仅处理媒体库根目录中的文件")
    if path.suffix.lower().lstrip('.') not in get_settings().extension_set:
        raise ValueError("不在扫描扩展名白名单中")
    file_stat = path.stat()
    abs_path = str(resolved)
    existing = (
        db.query(MediaItem)
        .filter(MediaItem.library_id == lib.id, MediaItem.path == abs_path)
        .one_or_none()
    )
    query = source_name(path.name)
    size = file_stat.st_size

    source_type = "local"
    strm_target = None
    if path.suffix.lower() == ".strm":
        strm_target = read_strm_target(path)
        source_type = "strm"

    renamed = False
    if existing is None:
        existing = _find_renamed_media(db, lib, root, file_stat, source_type, move)
        renamed = existing is not None

    if existing is None:
        item = MediaItem(
            library_id=lib.id,
            path=abs_path,
            filename=path.name,
            number=query,
            title=query,
            source_type=source_type,
            strm_target=strm_target,
            file_size=size,
        )
        db.add(item)
        db.flush()
        job.created += 1
    else:
        item = existing
        item.path = abs_path
        item.filename = path.name
        item.file_size = size
        item.source_type = source_type
        item.strm_target = strm_target
        if not item.title:
            item.title = query
        db.add(item)
        db.flush()

    apply_source_name(item, path, renamed=renamed)
    item.file_mtime_ns = str(file_stat.st_mtime_ns)
    item.file_identity = file_identity(file_stat)
    if not item.title:
        item.title = item.number or path.stem
    if auto_scrape and item.number and not item.scraped_at:
        if asyncio.run(scrape_media_item(db, item, force=False)):
            job.scraped += 1

    return item


def run_scan_job(job_id: str, library_id: int) -> None:
    job = job_store.get(job_id)
    if not job:
        return
    db = SessionLocal()
    try:
        lib = db.get(Library, library_id)
        if not lib:
            job.status = "error"
            job.message = "library not found"
            return
        scan_library_sync(db, lib, job)
    except Exception as exc:  # noqa: BLE001
        logger.exception("scan job failed")
        job.status = "error"
        job.message = str(exc)
        job.errors.append(str(exc))
    finally:
        db.close()


def run_rescrape_pending_job(job_id: str, library_id: int) -> None:
    """Background: scrape all unscraped items that have a number in the library."""
    job = job_store.get(job_id)
    if not job:
        return
    job.status = "running"
    job.library_id = library_id
    db = SessionLocal()
    try:
        lib = db.get(Library, library_id)
        if not lib:
            job.status = "error"
            job.message = "library not found"
            job.errors.append(job.message)
            return

        items = (
            db.query(MediaItem)
            .filter(
                MediaItem.library_id == library_id,
                MediaItem.number.isnot(None),
                MediaItem.scraped_at.is_(None),
            )
            .order_by(MediaItem.id.asc())
            .all()
        )
        total = len(items)
        job.scanned = total
        if total == 0:
            job.status = "done"
            job.message = "no pending items (need number + unscraped)"
            return

        scraped_ok = 0
        for idx, item in enumerate(items, start=1):
            number = item.number or "?"
            job.message = f"scraping {idx}/{total}: {number}"
            try:
                ok = asyncio.run(scrape_media_item(db, item, force=False))
                if ok:
                    scraped_ok += 1
                    job.scraped = scraped_ok
            except Exception as exc:  # noqa: BLE001
                logger.exception("pending scrape failed %s", number)
                job.errors.append(f"scrape {number}: {exc}")

        if scraped_ok:
            bump_revision(library_id)

        job.status = "done"
        job.scraped = scraped_ok
        job.message = f"pending scrape done: scraped={scraped_ok}/{total}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("rescrape pending job failed")
        job.status = "error"
        job.message = str(exc)
        job.errors.append(str(exc))
    finally:
        db.close()


def update_media_path(item: MediaItem, old_path: Path, new_path: Path) -> None:
    """Keep media identity, manual metadata, playback and favorites across disk moves."""
    item.filename = new_path.name
    item.path = str(new_path.resolve())
    if old_path.name != new_path.name:
        apply_source_name(item, new_path, renamed=True)
        if subtitle_flag(old_path.name) and not subtitle_flag(new_path.name):
            try:
                tags = json.loads(item.tags_json or "[]")
            except ValueError:
                tags = []
            if not isinstance(tags, list) or not {"中文字幕", "中字"}.intersection(str(tag) for tag in tags):
                item.subtitle_flag = None
    file_stat = new_path.stat()
    item.file_mtime_ns = str(file_stat.st_mtime_ns)
    item.file_identity = file_identity(file_stat)


def rename_media_item(db: Session, library_id: int, media_id: int, new_filename: str) -> dict:
    """Rename a media file on disk and update DB path/filename.

    ``new_filename`` may be a bare stem or a full name with extension.
    Extension is preserved from the original file when omitted; path
    traversal / separators are rejected.
    """
    reserve_sqlite_writer(db)
    lib = db.get(Library, library_id)
    if not lib:
        return {"ok": False, "message": "library not found"}
    item = db.get(MediaItem, media_id, populate_existing=True)
    if not item:
        return {"ok": False, "message": "media not found"}
    if item.library_id != library_id:
        return {"ok": False, "message": "media not in library"}

    old_path = Path(item.path)
    old_path = old_path.parent.resolve() / old_path.name
    if not old_path.exists() or not old_path.is_file():
        return {"ok": False, "message": "file not found on disk"}

    raw = (new_filename or "").strip()
    if not raw:
        return {"ok": False, "message": "empty filename"}
    # Reject path separators / traversal — rename stays in the same directory.
    if any(sep in raw for sep in ("/", "\\")) or raw in (".", "..") or ".." in raw:
        return {"ok": False, "message": "invalid filename"}

    old_ext = old_path.suffix  # includes leading dot, e.g. ".mp4"
    # If user supplied an extension matching the original (case-insensitive), keep it;
    # otherwise force original extension so media type is not silently changed.
    candidate = Path(raw).name
    if candidate.lower().endswith(old_ext.lower()) and old_ext:
        new_name = candidate[: -len(old_ext)] + old_ext
    elif old_ext:
        # Strip any accidental extension the user typed, then re-attach original.
        stem = Path(candidate).stem or candidate
        new_name = f"{stem}{old_ext}"
    else:
        new_name = candidate

    if not new_name or new_name in (".", ".."):
        return {"ok": False, "message": "invalid filename"}

    new_path = old_path.with_name(new_name)
    if new_path.resolve() == old_path.resolve():
        return {"ok": False, "message": "same filename"}
    if os.path.lexists(new_path) or db.query(MediaItem.id).filter_by(library_id=lib.id, path=str(new_path)).first():
        return {"ok": False, "message": "target already exists"}

    # Stay inside the library root.
    try:
        root = resolve_library_path(lib)
        old_path.resolve().relative_to(root)
        new_path.relative_to(root)
    except ValueError:
        return {"ok": False, "message": "target outside library"}

    moved: list[tuple[Path, Path]] = []
    try:
        renames = plan_sidecar_renames(old_path, new_path)
        for source, destination in [(old_path, new_path), *renames]:
            if os.path.lexists(destination):
                raise FileExistsError(f"已存在同名目标文件 {destination.name}")
            source.rename(destination)
            moved.append((source, destination))
        update_media_path(item, old_path, new_path)
        resolved_destination = item.path
        db.commit()
    except Exception as exc:  # noqa: BLE001
        for source, destination in reversed(moved):
            try:
                if os.path.lexists(source):
                    raise FileExistsError(source)
                destination.rename(source)
            except OSError:
                logger.exception("Could not restore renamed file %s", destination)
        db.rollback()
        logger.exception("rename_media_item failed")
        return {"ok": False, "message": str(exc)}
    bump_revision(library_id)
    return {"ok": True, "new_path": resolved_destination, "new_filename": new_path.name}
