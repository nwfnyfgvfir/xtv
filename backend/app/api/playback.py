from __future__ import annotations

from email.utils import formatdate
import mimetypes
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import optional_auth, require_auth
from app.models import MediaItem, PlaybackProgress
from app.schemas import PlayInfo, ProgressIn, ProgressOut, SubtitleTrack
from app.services.auth import (
    append_stream_signature,
    verify_image_signature,
    verify_stream_signature,
)
from app.services.scanner import resolve_library_path
from app.services.subtitles import build_subtitle_tracks, mime_for_subtitle, resolve_sidecar_file

router = APIRouter()


def _local_subtitles(item: MediaItem) -> list[SubtitleTrack]:
    """Discover sidecar tracks when the media file is present; never fail play_info."""
    try:
        path = Path(item.path)
        if not path.is_file():
            return []
        return [SubtitleTrack.model_validate(t) for t in build_subtitle_tracks(item.id, path)]
    except Exception:  # noqa: BLE001
        return []


def _ensure_path_in_library(item: MediaItem, db: Session) -> Path:
    from app.models import Library

    lib = db.get(Library, item.library_id)
    if not lib:
        raise HTTPException(404, "library missing")
    root = resolve_library_path(lib)
    path = Path(item.path).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        # also allow if path is under media_root
        media_root = get_settings().media_root_path
        try:
            path.relative_to(media_root)
        except ValueError:
            raise HTTPException(403, "path outside library root") from exc
    if not path.is_file():
        raise HTTPException(404, f"file missing: {path}")
    return path


def _require_stream_access(
    media_id: int,
    *,
    exp: int | None,
    sig: str | None,
    user: dict | None,
    sub_file: str = "",
) -> None:
    if not get_settings().auth_enabled:
        return
    if user and not user.get("auth_disabled"):
        return
    if verify_stream_signature(media_id, exp, sig, sub_file=sub_file):
        return
    raise HTTPException(401, "播放链接未授权或已过期，请返回页面重新获取")


def _read_slice(path: Path, offset: int, size: int) -> bytes:
    with path.open("rb") as f:
        f.seek(offset)
        return f.read(size)


@router.get("/media/{media_id}/play", response_model=PlayInfo)
async def play_info(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> PlayInfo:
    item = db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "media not found")

    is_strm = (item.filename or "").lower().endswith(".strm") or bool(item.strm_target)
    if not is_strm and item.source_type == "local":
        return PlayInfo(
            play_url=append_stream_signature(f"/api/stream/{item.id}", item.id),
            kind="local",
            subtitles=_local_subtitles(item),
        )

    target = (item.strm_target or "").strip()
    if not target and is_strm:
        from app.services.strm import read_strm_target

        target = read_strm_target(Path(item.path)) or ""

    if not target:
        # fallback to local stream if file is a real video
        if not is_strm:
            return PlayInfo(
                play_url=append_stream_signature(f"/api/stream/{item.id}", item.id),
                kind="local",
                subtitles=_local_subtitles(item),
            )
        raise HTTPException(404, "empty strm target")

    if target.lower().startswith("http://") or target.lower().startswith("https://"):
        return PlayInfo(play_url=target, kind="direct", subtitles=[])

    raise HTTPException(400, "不支持的 .strm 目标（仅支持 http/https 直链）")


@router.api_route("/stream/{media_id}", methods=["GET", "HEAD"])
async def stream_media(
    media_id: int,
    request: Request,
    user: Annotated[dict | None, Depends(optional_auth)],
    exp: int | None = Query(None),
    sig: str | None = Query(None),
    db: Session = Depends(get_db),
):
    _require_stream_access(media_id, exp=exp, sig=sig, user=user)
    item = db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "media not found")
    if (item.filename or "").lower().endswith(".strm"):
        raise HTTPException(400, "use /play for strm files")

    path = _ensure_path_in_library(item, db)
    st = path.stat()
    file_size = st.st_size
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    etag = f'W/"{st.st_mtime_ns:x}-{file_size:x}"'
    last_modified = formatdate(st.st_mtime, usegmt=True)
    base_headers = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Last-Modified": last_modified,
    }

    range_header = request.headers.get("range")
    if not range_header:
        inm = request.headers.get("if-none-match")
        if inm and etag in {part.strip() for part in inm.split(",")}:
            return Response(status_code=304, headers=base_headers)
        headers = {**base_headers, "Content-Length": str(file_size)}
        if request.method == "HEAD":
            return Response(status_code=200, media_type=content_type, headers=headers)
        return FileResponse(path, media_type=content_type, filename=path.name, headers=base_headers)

    m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not m or (not m.group(1) and not m.group(2)):
        raise HTTPException(416, "invalid range", headers={"Content-Range": f"bytes */{file_size}"})
    start_s, end_s = m.group(1), m.group(2)
    if file_size == 0:
        raise HTTPException(416, "empty file", headers={"Content-Range": "bytes */0"})

    if not start_s:
        # Suffix byte-range-spec: bytes=-N (last N bytes)
        suffix_len = int(end_s)
        if suffix_len <= 0:
            raise HTTPException(416, "invalid suffix range", headers={"Content-Range": f"bytes */{file_size}"})
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
        if start >= file_size or end < start:
            raise HTTPException(
                416,
                "range not satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        end = min(end, file_size - 1)

    length = end - start + 1
    headers = {
        **base_headers,
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(length),
    }
    if request.method == "HEAD":
        return Response(status_code=206, media_type=content_type, headers=headers)

    async def iterfile_async():
        offset = start
        remaining = length
        chunk = 1024 * 1024
        while remaining > 0:
            read_size = min(chunk, remaining)
            data = await anyio.to_thread.run_sync(_read_slice, path, offset, read_size)
            if not data:
                break
            offset += len(data)
            remaining -= len(data)
            yield data

    return StreamingResponse(iterfile_async(), status_code=206, media_type=content_type, headers=headers)


@router.get("/stream/{media_id}/subtitle")
async def stream_subtitle(
    media_id: int,
    user: Annotated[dict | None, Depends(optional_auth)],
    file: str = Query(..., min_length=1, max_length=512),
    exp: int | None = Query(None),
    sig: str | None = Query(None),
    db: Session = Depends(get_db),
):
    """Serve a same-directory sidecar subtitle (signed URL when auth is enabled)."""
    _require_stream_access(media_id, exp=exp, sig=sig, user=user, sub_file=file)
    item = db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "media not found")
    if (item.filename or "").lower().endswith(".strm"):
        raise HTTPException(400, "subtitles not available for strm")

    media_path = _ensure_path_in_library(item, db)
    try:
        sub_path = resolve_sidecar_file(media_path, file)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    return FileResponse(
        sub_path,
        media_type=mime_for_subtitle(sub_path),
        filename=sub_path.name,
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/media/{media_id}/progress", response_model=ProgressOut)
def get_progress(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> ProgressOut:
    item = db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "media not found")
    prog = db.query(PlaybackProgress).filter(PlaybackProgress.media_id == media_id).one_or_none()
    if not prog:
        return ProgressOut(media_id=media_id, position_sec=0, duration_sec=None, updated_at=None)
    return ProgressOut(
        media_id=media_id,
        position_sec=prog.position_sec,
        duration_sec=prog.duration_sec,
        updated_at=prog.updated_at,
    )


@router.put("/media/{media_id}/progress", response_model=ProgressOut)
def put_progress(
    media_id: int,
    body: ProgressIn,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> ProgressOut:
    item = db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "media not found")
    prog = db.query(PlaybackProgress).filter(PlaybackProgress.media_id == media_id).one_or_none()
    if not prog:
        prog = PlaybackProgress(media_id=media_id)
    prog.position_sec = max(0.0, body.position_sec)
    prog.duration_sec = body.duration_sec
    prog.updated_at = datetime.now(timezone.utc)
    db.add(prog)
    db.commit()
    db.refresh(prog)
    return ProgressOut(
        media_id=media_id,
        position_sec=prog.position_sec,
        duration_sec=prog.duration_sec,
        updated_at=prog.updated_at,
    )


@router.delete("/media/{media_id}/progress", status_code=204)
def delete_progress(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> None:
    """Clear playback progress (e.g. dismiss from Continue Watching or finished playback)."""
    prog = db.query(PlaybackProgress).filter(PlaybackProgress.media_id == media_id).one_or_none()
    if prog:
        db.delete(prog)
        db.commit()


@router.get("/images/backups")
def image_backups_status(
    _: Annotated[dict, Depends(require_auth)], db: Session = Depends(get_db),
):
    from app.services.image_backups import backup_status

    return backup_status(db)


@router.post("/images/backups/cleanup")
def cleanup_image_backups(
    _: Annotated[dict, Depends(require_auth)], db: Session = Depends(get_db),
):
    from app.services.image_backups import backup_status, cleanup_orphan_backups

    result = cleanup_orphan_backups(db)
    return {**result, "status": backup_status(db)}


@router.get("/images/scraped/{name}")
def scraped_image(name: str):
    from app.services.images import scraped_image_path

    path = scraped_image_path(name)
    if path is None or not path.is_file():
        raise HTTPException(404, "scraped image not found")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/images/proxy")
async def proxy_image(
    user: Annotated[dict | None, Depends(optional_auth)],
    url: str = Query(..., min_length=8),
    sig: str | None = Query(None),
    db: Session = Depends(get_db),
):
    """Site image proxy sharing permanent library backups (signed when auth is enabled)."""
    import httpx

    from app.services.image_backups import is_known_backup_url, read_saved_image, save_queued_image
    from app.services.images import (
        cache_get,
        cache_remove,
        cache_set,
        fetch_image,
        image_content_type,
        original_image_url,
        validate_proxy_url,
    )

    try:
        url = validate_proxy_url(original_image_url(url) or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    if get_settings().auth_enabled:
        authed_user = bool(user) and not user.get("auth_disabled")
        if not (authed_user or verify_image_signature(url, sig) or is_known_backup_url(db, url)):
            raise HTTPException(403, "image proxy signature required")

    headers = {"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"}

    cached = cache_get(url)
    if cached:
        _, body = cached
        ctype = image_content_type(body)
        if ctype:
            return Response(content=body, media_type=ctype, headers=headers)
        cache_remove(url)

    saved = read_saved_image(db, url)
    if saved:
        content_type, body = saved
        cache_set(url, content_type, body)
        return Response(content=body, media_type=content_type, headers=headers)

    try:
        content_type, body = await fetch_image(url)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            exc.response.status_code if exc.response.status_code >= 400 else 502,
            "upstream image error",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "upstream image fetch failed") from exc
    except ValueError as exc:
        raise HTTPException(502, str(exc)) from exc
    cache_set(url, content_type, body)
    save_queued_image(db, url, body)
    return Response(content=body, media_type=content_type, headers=headers)
