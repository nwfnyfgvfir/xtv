"""Authenticated disk operations in the configured media directory."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import require_auth
from app.services.auth import append_stream_signature, verify_stream_signature
from app.services.files import checked_source, disk_changes, file_errors, list_directory, move_no_replace, new_target
from app.services.file_actions import FileAction, change_files, preview_files
from app.services.file_preview import content_type, preview_info

router = APIRouter()
protected = APIRouter(dependencies=[Depends(require_auth)])


class NewFolder(BaseModel):
    path: str = ""
    name: str = Field(min_length=1, max_length=255)


@router.get("", dependencies=[Depends(require_auth)])
def browse(path: str = "", folders_only: bool = False, db: Session = Depends(get_db)):
    with file_errors():
        return list_directory(db, path, folders_only)


@protected.post("/folders", status_code=201)
def mkdir(body: NewFolder):
    with file_errors(), disk_changes:
        new_target(body.path, body.name).mkdir()
    return {"name": body.name}


def _publish(temp: Path, path: str, name: str) -> None:
    with disk_changes:
        move_no_replace(temp, new_target(path, name))


@protected.put("/upload", status_code=201)
async def upload(request: Request, path: str, name: str, size: int = Query(ge=0)):
    """Stream directly to a hidden extensionless sibling. Never expose a partial video."""
    with file_errors():
        target = await anyio.to_thread.run_sync(new_target, path, name)
        temp = target.with_name(f".tv-upload-{uuid4().hex}")
        total = 0
        handle = await anyio.open_file(temp, "xb")
        try:
            async with handle:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > size:
                        raise HTTPException(400, "上传大小与文件不符")
                    await handle.write(chunk)
                if total != size:
                    raise HTTPException(400, "上传不完整，请重试")
            await anyio.to_thread.run_sync(_publish, temp, path, name)
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.Path(temp).unlink(missing_ok=True)
    return {"name": name, "size": total}


def file_source(path: str, version: str) -> Path:
    with file_errors():
        source = checked_source(path, version)
        if not source.is_file():
            raise HTTPException(400, "请选择单个文件")
        return source


@protected.get("/download-link")
def download_link(path: str, version: str):
    file_source(path, version)
    query = urlencode({"path": path, "version": version})
    return {"url": append_stream_signature(
        f"/api/files/download?{query}", 0, sub_file=f"files/{version}/{path}", ttl_seconds=120,
    )}


@router.get("/download")
def download(path: str, version: str, exp: int | None = None, sig: str | None = None):
    if get_settings().auth_enabled and (
        not sig or not sig.isascii() or not verify_stream_signature(0, exp, sig, sub_file=f"files/{version}/{path}")
    ):
        raise HTTPException(403, "下载链接无效或已过期")
    source = file_source(path, version)
    return FileResponse(source, filename=source.name, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff"})


@protected.get("/preview-info")
def get_preview(path: str, version: str):
    with file_errors():
        return preview_info(file_source(path, version), path, version)


@router.api_route("/content", methods=["GET", "HEAD"])
def preview_content(path: str, version: str, exp: int | None = None, sig: str | None = None):
    if get_settings().auth_enabled and (
        not sig or not sig.isascii() or not verify_stream_signature(0, exp, sig, sub_file=f"preview/{version}/{path}")
    ):
        raise HTTPException(403, "预览链接无效或已过期")
    source = file_source(path, version)
    return FileResponse(
        source, media_type=content_type(source), filename=source.name, content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"},
    )


@protected.post("/preview")
def preview(body: FileAction, db: Session = Depends(get_db)):
    with file_errors():
        return preview_files(db, body)


@protected.post("/apply")
def apply(body: FileAction, db: Session = Depends(get_db)):
    with file_errors(), disk_changes:
        return change_files(db, body)


router.include_router(protected)
