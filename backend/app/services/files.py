"""File manager paths are always relative to MEDIA_ROOT, even for absolute libraries."""
from __future__ import annotations

import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from threading import Lock

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Library, MediaItem
from app.services.scan_files import root_path
from app.services.subtitles import SUBTITLE_EXTS

# Serialize the short publication steps with folder operations, never the upload stream.
disk_changes = Lock()

# The scan extension list is configurable. Only these formats may be served inline.
VIDEO_TYPES = {
    "mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "mkv": "video/x-matroska",
    "mov": "video/quicktime", "ogv": "video/ogg", "avi": "video/x-msvideo", "wmv": "video/x-ms-wmv",
    "ts": "video/mp2t", "m2ts": "video/mp2t", "mpeg": "video/mpeg", "mpg": "video/mpeg",
}
IMAGE_TYPES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
    "gif": "image/gif", "avif": "image/avif", "bmp": "image/bmp",
}
TEXT_TYPES = {"txt", "md", "nfo", "log", "csv", "json", "xml", "lrc", "ssa", "ini", "yaml", "yml"}


def file_kind(suffix: str) -> str:
    if suffix == "strm":
        return "strm"
    if suffix in SUBTITLE_EXTS:
        return "subtitle"
    if suffix in VIDEO_TYPES:
        return "video"
    if suffix in IMAGE_TYPES:
        return "image"
    if suffix in TEXT_TYPES:
        return "text"
    return "file"


@contextmanager
def file_errors():
    try:
        yield
    except FileNotFoundError as exc:
        raise HTTPException(404, "文件或目录不存在，请刷新后重试") from exc
    except FileExistsError as exc:
        raise HTTPException(409, "已存在同名文件或目录，请更换名称") from exc
    except PermissionError as exc:
        raise HTTPException(403, "没有权限或文件正被占用") from exc
    except OSError as exc:
        reasons = {
            errno.ENOSPC: "磁盘空间不足",
            errno.ENOTDIR: "路径不是目录",
            errno.EROFS: "目录为只读挂载",
            errno.EXDEV: "无法跨磁盘或挂载点移动，源文件已保留",
            errno.ENAMETOOLONG: "文件名或路径过长",
        }
        raise HTTPException(409, reasons.get(exc.errno, "操作失败，请检查文件状态及目录权限")) from exc


def valid_name(name: str) -> bool:
    return bool(
        name and not name.startswith(".") and not name.endswith((" ", "."))
        and not any(c in '/\\:\x00' or ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)
        and not PureWindowsPath(name).is_reserved()
        and (os.name != "nt" or not any(c in '<>"|?*' for c in name))
    )


def check_name(name: str) -> None:
    if not valid_name(name):
        raise HTTPException(400, "名称无效，不能使用隐藏名称、保留名、路径分隔符或结尾的空格和点")


def regular_entry(st: os.stat_result) -> bool:
    return (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)) and not (
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def resolve_path(raw: str, *, directory: bool = False) -> Path:
    """Check every component, including junctions on Windows. Never follow a user-selected link."""
    root = get_settings().media_root_path
    path = root
    if raw:
        for name in raw.split("/"):
            check_name(name)
            path = path / name
            if not regular_entry(path.lstat()):
                raise HTTPException(403, "不能操作链接或特殊文件")
    path = path.resolve(strict=True)
    if not path.is_relative_to(root):
        raise HTTPException(403, "路径超出媒体目录")
    if directory and not path.is_dir():
        raise HTTPException(400, "请选择文件夹")
    return path


def version(st: os.stat_result) -> str:
    return f"{st.st_dev:x}-{st.st_ino:x}-{st.st_mtime_ns:x}-{st.st_size:x}"


def checked_source(raw: str, expected: str) -> Path:
    if not raw:
        raise HTTPException(400, "不能操作媒体根目录")
    path = resolve_path(raw)
    if version(path.lstat()) != expected:
        raise HTTPException(409, "文件已变化，请刷新后重试")
    return path


def new_target(parent: str, name: str) -> Path:
    check_name(name)
    path = resolve_path(parent, directory=True) / name
    if os.path.lexists(path):
        raise FileExistsError(path)
    return path


def libraries(db: Session) -> dict[int, Path]:
    return {lib.id: root_path(lib) for lib in db.query(Library).populate_existing()}


def list_directory(db: Session, raw: str, folders_only: bool) -> dict:
    root = get_settings().media_root_path
    directory = resolve_path(raw, directory=True)
    libs = db.query(Library).order_by(Library.sort_order, Library.id).all()
    shortcuts = []
    protected = set()
    for lib in libs:
        location = root_path(lib)
        if not location.is_relative_to(root):
            continue
        protected.update([location, *location.parents])
        rel = location.relative_to(root).as_posix() if location != root else ""
        shortcuts.append({"id": lib.id, "name": lib.name, "path": rel})

    exts = get_settings().extension_set
    result = []
    files = {}
    skipped = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if not valid_name(entry.name):
                skipped += 1
                continue
            try:
                if folders_only and not entry.is_dir(follow_symlinks=False):
                    continue
                # Windows DirEntry.stat omits the volume and file IDs used in the version.
                info = os.lstat(entry.path) if os.name == "nt" else entry.stat(follow_symlinks=False)
            except OSError:
                skipped += 1
                continue
            if not regular_entry(info):
                skipped += 1
                continue
            path = Path(entry.path)
            folder = stat.S_ISDIR(info.st_mode)
            suffix = path.suffix[1:].lower()
            row = {
                "name": entry.name, "kind": "folder" if folder else file_kind(suffix), "version": version(info),
                "size": None if folder else info.st_size, "modified": int(info.st_mtime * 1000),
                "protected": path in protected, "media_id": None, "scannable": not folder and suffix in exts,
            }
            result.append(row)
            if not folder:
                files[path] = row

    # Match only rows in this folder. Avoid loading media artwork, plots or file contents.
    names = [str(path) for path in files]
    for i in range(0, len(names), 500):
        for mid, path in db.query(MediaItem.id, MediaItem.path).filter(MediaItem.path.in_(names[i:i + 500])):
            files[Path(path)]["media_id"] = mid
    return {"path": raw, "entries": result, "libraries": shortcuts, "skipped": skipped}


def move_no_replace(source: Path, target: Path) -> None:
    """Publish a complete file without replacing another writer's destination."""
    if os.path.lexists(target):
        raise FileExistsError(target)
    if os.name == "nt":
        source.rename(target)  # Windows rename always fails if target exists.
    elif source.is_dir():
        source.rename(target)
    else:
        os.link(source, target, follow_symlinks=False)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise
