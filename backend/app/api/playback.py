from __future__ import annotations

import mimetypes
import re
import stat
from datetime import datetime, timezone
from email.utils import formatdate
from os import stat_result
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import bindparam, delete, literal, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session
from starlette.types import Send

from app.config import get_settings
from app.db import get_db
from app.deps import optional_auth, require_auth
from app.models import Library, MediaItem, PlaybackProgress, PlaybackSession
from app.schemas import (
    ContinueWatchingVisibilityIn,
    PlayInfo,
    PlaybackSessionOut,
    ProgressIn,
    ProgressOut,
    ProgressResetOut,
    SubtitleTrack,
)
from app.services.auth import (
    append_stream_signature,
    verify_image_signature,
    verify_stream_signature,
)
from app.services.card_images import card_bytes
from app.services.scanner import resolve_library_root
from app.services.subtitles import build_subtitle_tracks, mime_for_subtitle, resolve_sidecar_file

router = APIRouter()
_RESET_SEQUENCE = -1
_VIDEO_CHUNK_SIZE = 1024 * 1024
_PLAY_INFO = select(MediaItem.filename, MediaItem.path, MediaItem.strm_target).where(
    MediaItem.id == bindparam("media_id")
)
_STREAM_FILE = (
    select(MediaItem.filename, MediaItem.path, Library.path.label("library_path"))
    .outerjoin(Library, MediaItem.library_id == Library.id)
    .where(MediaItem.id == bindparam("media_id"))
)


def _local_subtitles(media_id: int, path: Path) -> list[SubtitleTrack]:
    """Discover sidecar tracks when the media file is present; never fail play_info."""
    try:
        if not path.is_file():
            return []
        return [SubtitleTrack.model_validate(t) for t in build_subtitle_tracks(media_id, path)]
    except Exception:  # noqa: BLE001
        return []


def _stream_file(db: Session, media_id: int, *, subtitle: bool = False) -> tuple[Path, stat_result]:
    # Return the connection before filesystem I/O or a slow client can hold it for the entire video.
    with db.begin():
        item = db.execute(_STREAM_FILE, {"media_id": media_id}).one_or_none()
    if item is None:
        raise HTTPException(404, "media not found")
    if (item.filename or "").lower().endswith(".strm"):
        raise HTTPException(400, "subtitles not available for strm" if subtitle else "use /play for strm files")
    if item.library_path is None:
        raise HTTPException(404, "library missing")
    root = resolve_library_root(item.library_path)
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
    try:
        st = path.stat()
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise HTTPException(404, f"file missing: {path}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise HTTPException(404, f"file missing: {path}")
    return path, st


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


async def _read_range(path: Path, start: int, length: int):
    async with await anyio.open_file(path, "rb") as file:
        if start:
            await file.seek(start)
        while length:
            chunk = await file.read(min(_VIDEO_CHUNK_SIZE, length))
            if not chunk:
                break
            length -= len(chunk)
            yield chunk


class _VideoFileResponse(FileResponse):
    chunk_size = _VIDEO_CHUNK_SIZE


class _RangeResponse(StreamingResponse):
    def __init__(self, path: Path, start: int, length: int, content_type: str, headers: dict[str, str]):
        self._range = _read_range(path, start, length)
        super().__init__(self._range, status_code=206, media_type=content_type, headers=headers)

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            # A disconnected client can stop iteration while it is paused at a yield.
            with anyio.CancelScope(shield=True):
                await self._range.aclose()


@router.get("/media/{media_id}/play", response_model=PlayInfo)
def play_info(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> PlayInfo:
    with db.begin():
        item = db.execute(_PLAY_INFO, {"media_id": media_id}).one_or_none()
    if item is None:
        raise HTTPException(404, "media not found")

    is_strm = (item.filename or "").lower().endswith(".strm") or bool(item.strm_target)
    if not is_strm:
        return PlayInfo(
            play_url=append_stream_signature(f"/api/stream/{media_id}", media_id),
            kind="local",
            subtitles=_local_subtitles(media_id, Path(item.path)),
        )

    target = (item.strm_target or "").strip()
    if not target:
        from app.services.strm import read_strm_target

        target = read_strm_target(Path(item.path)) or ""

    if not target:
        raise HTTPException(404, "empty strm target")

    if target.lower().startswith("http://") or target.lower().startswith("https://"):
        return PlayInfo(play_url=target, kind="direct", subtitles=[])

    raise HTTPException(400, "不支持的 .strm 目标（仅支持 http/https 直链）")


@router.api_route("/stream/{media_id}", methods=["GET", "HEAD"])
def stream_media(
    media_id: int,
    request: Request,
    user: Annotated[dict | None, Depends(optional_auth)],
    exp: int | None = Query(None),
    sig: str | None = Query(None),
    db: Session = Depends(get_db),
):
    _require_stream_access(media_id, exp=exp, sig=sig, user=user)
    path, st = _stream_file(db, media_id)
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
        return _VideoFileResponse(path, media_type=content_type, filename=path.name, headers=base_headers, stat_result=st)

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

    return _RangeResponse(path, start, length, content_type, headers)


@router.get("/stream/{media_id}/subtitle")
def stream_subtitle(
    media_id: int,
    user: Annotated[dict | None, Depends(optional_auth)],
    file: str = Query(..., min_length=1, max_length=512),
    exp: int | None = Query(None),
    sig: str | None = Query(None),
    db: Session = Depends(get_db),
):
    """Serve a same-directory sidecar subtitle (signed URL when auth is enabled)."""
    _require_stream_access(media_id, exp=exp, sig=sig, user=user, sub_file=file)
    media_path, _ = _stream_file(db, media_id, subtitle=True)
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


def _require_progress_media(db: Session, media_id: int) -> None:
    if db.scalar(select(MediaItem.id).where(MediaItem.id == media_id)) is None:
        raise HTTPException(404, "media not found")


def _read_progress(db: Session, media_id: int) -> ProgressOut:
    progress = db.scalar(select(PlaybackProgress).where(PlaybackProgress.media_id == media_id))
    return ProgressOut.model_validate(progress) if progress else ProgressOut(media_id=media_id, position_sec=0)


@router.get("/media/{media_id}/progress", response_model=ProgressOut)
def get_progress(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> ProgressOut:
    _require_progress_media(db, media_id)
    return _read_progress(db, media_id)


def _replace_playback_session(db: Session, media_id: int, *, sequence: int = 0) -> str:
    session_id = uuid4().hex
    values = {"session_id": session_id, "last_sequence": sequence}
    statement = insert(PlaybackSession).from_select(
        ["media_id", *values],
        select(MediaItem.id, *(literal(value) for value in values.values())).where(MediaItem.id == media_id),
    ).on_conflict_do_update(index_elements=[PlaybackSession.media_id], set_=values)
    if not db.execute(statement).rowcount:
        raise HTTPException(404, "media not found")
    return session_id


def _set_continue_watching_visibility(db: Session, media_id: int, *, hidden: bool) -> None:
    db.execute(
        update(PlaybackProgress)
        .where(
            PlaybackProgress.media_id == media_id,
            PlaybackProgress.hidden_from_continue_watching.is_(not hidden),
        )
        .values(hidden_from_continue_watching=hidden, updated_at=PlaybackProgress.updated_at)
    )


@router.post("/media/{media_id}/progress/session", response_model=PlaybackSessionOut)
async def start_progress_session(
    media_id: int,
    request: Request,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> PlaybackSessionOut:
    return await anyio.to_thread.run_sync(
        _start_progress_session, db, media_id, limiter=request.app.state.progress_writes
    )


def _start_progress_session(db: Session, media_id: int) -> PlaybackSessionOut:
    with db.begin():
        session_id = _replace_playback_session(db, media_id)
        progress = _read_progress(db, media_id)
        if progress.hidden_from_continue_watching:
            _set_continue_watching_visibility(db, media_id, hidden=False)
            progress.hidden_from_continue_watching = False
    return PlaybackSessionOut(**progress.model_dump(), session_id=session_id)


@router.put("/media/{media_id}/progress", response_model=ProgressOut)
async def put_progress(
    media_id: int,
    body: ProgressIn,
    request: Request,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> ProgressOut:
    return await anyio.to_thread.run_sync(
        _put_progress, db, media_id, body, limiter=request.app.state.progress_writes
    )


def _put_progress(db: Session, media_id: int, body: ProgressIn) -> ProgressOut:
    # Commit or roll back before the next queued writer starts, including missing-media errors.
    with db.begin():
        return _update_progress(db, media_id, body)


def _update_progress(db: Session, media_id: int, body: ProgressIn) -> ProgressOut:
    if body.session_id is not None and body.sequence is not None:
        accepted = db.execute(
            update(PlaybackSession).where(
                PlaybackSession.media_id == media_id,
                PlaybackSession.session_id == body.session_id,
                PlaybackSession.last_sequence >= 0,
                PlaybackSession.last_sequence < body.sequence,
            ).values(last_sequence=body.sequence)
        ).rowcount
        if not accepted:
            _require_progress_media(db, media_id)
            return _read_progress(db, media_id)
    if body.completed:
        # Retain the last sequence so a delayed save cannot undo completion.
        db.execute(delete(PlaybackProgress).where(PlaybackProgress.media_id == media_id))
    else:
        values = {
            "position_sec": max(0.0, body.position_sec),
            "duration_sec": body.duration_sec,
            "updated_at": datetime.now(timezone.utc),
        }
        statement = insert(PlaybackProgress).from_select(
            ["media_id", *values],
            select(MediaItem.id, *(literal(value) for value in values.values())).where(MediaItem.id == media_id),
        ).on_conflict_do_update(index_elements=[PlaybackProgress.media_id], set_=values)
        if not db.execute(statement).rowcount:
            raise HTTPException(404, "media not found")
    return _read_progress(db, media_id)


@router.delete("/media/{media_id}/progress", status_code=204)
def delete_progress(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> None:
    """Clear playback progress and invalidate the current session."""
    db.execute(delete(PlaybackSession).where(PlaybackSession.media_id == media_id))
    db.execute(delete(PlaybackProgress).where(PlaybackProgress.media_id == media_id))
    db.commit()


@router.put("/media/{media_id}/progress/visibility", status_code=204)
def set_continue_watching_visibility(
    media_id: int,
    body: ContinueWatchingVisibilityIn,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> None:
    _set_continue_watching_visibility(db, media_id, hidden=body.hidden)
    _require_progress_media(db, media_id)
    db.commit()


@router.post("/media/{media_id}/progress/reset", response_model=ProgressResetOut)
def reset_progress(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> ProgressResetOut:
    undo_token = _replace_playback_session(db, media_id, sequence=_RESET_SEQUENCE)
    progress = _read_progress(db, media_id)
    db.execute(delete(PlaybackProgress).where(PlaybackProgress.media_id == media_id))
    db.commit()
    return ProgressResetOut(undo_token=undo_token, progress=progress)


@router.post("/media/{media_id}/progress/restore", response_model=ProgressOut)
def restore_progress(
    media_id: int,
    body: ProgressResetOut,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> ProgressOut:
    previous = body.progress
    if previous.media_id != media_id or previous.updated_at is None:
        raise HTTPException(422, "没有可恢复的观看记录")
    # The reset token is replaced by any new playback session, reset, or clear.
    matched = db.execute(
        delete(PlaybackSession).where(
            PlaybackSession.media_id == media_id,
            PlaybackSession.session_id == body.undo_token,
            PlaybackSession.last_sequence == _RESET_SEQUENCE,
        )
    ).rowcount
    if not matched:
        raise HTTPException(409, "观看记录已变更，无法撤销清除")
    restored = db.execute(
        insert(PlaybackProgress).values(**previous.model_dump())
        .on_conflict_do_nothing(index_elements=[PlaybackProgress.media_id])
    ).rowcount
    if not restored:
        raise HTTPException(409, "观看记录已变更，无法撤销清除")
    db.commit()
    return previous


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


def _scraped_source(name: str) -> Path:
    from app.services.images import scraped_image_path

    path = scraped_image_path(name)
    if path is None or not path.is_file():
        raise HTTPException(404, "scraped image not found")
    return path


@router.get("/images/scraped/{name}")
async def scraped_image(name: str, variant: Literal["card"] | None = None):
    path = await anyio.to_thread.run_sync(_scraped_source, name)
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    if variant == "card" and (small := await card_bytes(path)):
        return Response(content=small, media_type="image/webp", headers=headers)
    return FileResponse(path, headers=headers)


def _lookup_image(db: Session, url: str, user: dict | None, sig: str | None) -> tuple[str, bytes] | None:
    from app.services.image_backups import is_known_backup_url, read_saved_image, save_queued_image
    from app.services.images import cache_get, cache_remove, cache_set, image_content_type

    # Release the connection before waiting for a remote fetch or an encoder.
    with db.begin():
        if get_settings().auth_enabled:
            authed_user = bool(user) and not user.get("auth_disabled")
            if not (authed_user or verify_image_signature(url, sig) or is_known_backup_url(db, url)):
                raise HTTPException(403, "image proxy signature required")
        cached = cache_get(url)
        if cached:
            _, body = cached
            if content_type := image_content_type(body):
                save_queued_image(db, url, body, from_cache=True)
                return content_type, body
            cache_remove(url)
        saved = read_saved_image(db, url)
        if saved:
            cache_set(url, *saved)
        return saved


def _save_image(db: Session, url: str, body: bytes) -> None:
    from app.services.image_backups import save_queued_image

    with db.begin():
        save_queued_image(db, url, body)


@router.get("/images/proxy")
async def proxy_image(
    user: Annotated[dict | None, Depends(optional_auth)],
    url: str = Query(..., min_length=8),
    sig: str | None = Query(None),
    variant: Literal["card"] | None = None,
    db: Session = Depends(get_db),
):
    """Site image proxy sharing permanent library backups (signed when auth is enabled)."""
    import httpx

    from app.services.images import cache_set, fetch_image, original_image_url, validate_proxy_url

    try:
        url = validate_proxy_url(original_image_url(url) or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    headers = {"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"}
    saved = await anyio.to_thread.run_sync(_lookup_image, db, url, user, sig)
    if saved:
        content_type, body = saved
    else:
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
        await anyio.to_thread.run_sync(_save_image, db, url, body)
    if variant == "card" and (small := await card_bytes(body)):
        return Response(content=small, media_type="image/webp", headers=headers)
    return Response(content=body, media_type=content_type, headers=headers)
