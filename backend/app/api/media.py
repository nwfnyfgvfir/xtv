from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session, joinedload

from app.api.tasks import conflict
from app.db import fts_media_id_query, get_db, reserve_sqlite_writer
from app.deps import require_auth
from app.models import (
    Actor,
    ActorFavorite,
    Favorite,
    Library,
    MediaActor,
    MediaItem,
    PlaybackProgress,
    utcnow,
)
from app.schemas import (
    BatchDeleteFailure,
    BatchDeleteIn,
    BatchDeleteResult,
    ContinueWatchingItem,
    MediaDetail,
    MediaFacetsOut,
    MediaListItem,
    MediaListQuery,
    MediaMetadataField,
    MediaMetadataUpdate,
    PaginatedDuplicateGroups,
    PaginatedMedia,
    RenameIn,
    RescrapeIn,
    TaskOut,
)
from app.services import task_store
from app.services.actors import normalize_actor_name, pick_canonical
from app.services.duplicates import list_duplicate_groups
from app.services.image_delivery import (
    actor_image_urls,
    attach_media_images,
    preload_actor_backups,
    preload_media_backups,
)
from app.services.images import MAX_IMAGE_BYTES, store_image_bytes
from app.services.library_revision import bump_revision
from app.services.media_delete import delete_media_item
from app.services.naming import source_name
from app.services.scanner import rename_media_item
from app.services.scrape import apply_translations, scrape_media_item
from app.services.sorting import media_order_by

router = APIRouter()

_IN_PROGRESS_MAX_RATIO = 0.97


def _cover_version(item: MediaItem) -> str:
    return sha256(json.dumps([item.cover_url, item.thumb_url]).encode()).hexdigest()


def _with_proxied_images(
    item: MediaItem,
    *,
    detail: bool = False,
    favorited: bool | None = None,
    backup_map: dict[str, str] | None = None,
    actor_backup_map: dict[str, str] | None = None,
) -> MediaListItem | MediaDetail:
    model = MediaDetail if detail else MediaListItem
    data = model.model_validate(item)
    data.number = source_name(item.filename)
    attach_media_images(data, item, backup_map=backup_map)
    if detail and isinstance(data, MediaDetail):
        data.cover_version = _cover_version(item)
        original_actors = {actor.id: actor for actor in item.actors}
        data.actors = [
            a.model_copy(
                update=actor_image_urls(original_actors[a.id], backup_map=actor_backup_map)
            )
            for a in data.actors
        ]
    if favorited is None:
        favorited = item.favorite is not None
    data.favorited = bool(favorited)
    return data


def _detail_response(db: Session, item: MediaItem, *, favorited: bool | None = None) -> MediaDetail:
    actor_backups = preload_actor_backups(db, item.actors)
    return _with_proxied_images(
        item, detail=True, favorited=favorited, actor_backup_map=actor_backups
    )  # type: ignore[return-value]


def _in_progress_condition():
    return (PlaybackProgress.position_sec >= 5.0) & (
        PlaybackProgress.duration_sec.is_(None)
        | (PlaybackProgress.duration_sec <= 0)
        | ((PlaybackProgress.position_sec / PlaybackProgress.duration_sec) < _IN_PROGRESS_MAX_RATIO)
    )


@router.get("/duplicates", response_model=PaginatedDuplicateGroups)
def list_duplicates(
    _: Annotated[dict, Depends(require_auth)],
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
) -> PaginatedDuplicateGroups:
    """List groups of media that share the same 番号 (case-insensitive)."""
    return list_duplicate_groups(db, page=page, page_size=page_size, q=q)


@router.get("/continue-watching", response_model=list[ContinueWatchingItem])
def list_continue_watching(
    _: Annotated[dict, Depends(require_auth)],
    library_id: int | None = None,
    limit: int = Query(12, ge=1, le=48),
    db: Session = Depends(get_db),
) -> list[ContinueWatchingItem]:
    """List recently watched in-progress media items."""
    query = (
        db.query(MediaItem, PlaybackProgress)
        .join(PlaybackProgress, PlaybackProgress.media_id == MediaItem.id)
        .options(joinedload(MediaItem.favorite))
        .filter(_in_progress_condition(), PlaybackProgress.hidden_from_continue_watching.is_(False))
    )
    if library_id is not None:
        query = query.filter(MediaItem.library_id == library_id)
    rows = query.order_by(PlaybackProgress.updated_at.desc(), MediaItem.id.desc()).limit(limit).all()
    media_objs = [m for m, _ in rows]
    backup_map = preload_media_backups(db, media_objs)
    out: list[ContinueWatchingItem] = []
    for item, prog in rows:
        base = _with_proxied_images(item, backup_map=backup_map)
        dur = prog.duration_sec if prog.duration_sec and prog.duration_sec > 0 else None
        pct = min(99.0, round((prog.position_sec / dur) * 100.0, 1)) if dur else 0.0
        out.append(
            ContinueWatchingItem(
                **base.model_dump(),
                position_sec=prog.position_sec,
                duration_sec=dur,
                progress_percent=pct,
                last_watched_at=prog.updated_at,
            )
        )
    return out


@router.get("/facets", response_model=MediaFacetsOut)
def get_media_facets(
    _: Annotated[dict, Depends(require_auth)],
    library_id: int | None = None,
    db: Session = Depends(get_db),
) -> MediaFacetsOut:
    """Return top studios and tags for filter dropdowns."""
    studio_q = db.query(func.trim(MediaItem.studio).label("s"), func.count(MediaItem.id).label("cnt")).filter(
        MediaItem.studio.isnot(None), func.trim(MediaItem.studio) != ""
    )
    tag_q = db.query(MediaItem.tags_json, func.count()).filter(
        MediaItem.tags_json.isnot(None), MediaItem.tags_json != "", MediaItem.tags_json != "[]"
    )
    if library_id is not None:
        studio_q = studio_q.filter(MediaItem.library_id == library_id)
        tag_q = tag_q.filter(MediaItem.library_id == library_id)

    studio_rows = (
        studio_q.group_by(func.trim(MediaItem.studio))
        .order_by(func.count(MediaItem.id).desc(), func.trim(MediaItem.studio).asc())
        .limit(100)
        .all()
    )
    studios = [str(s) for s, _ in studio_rows if s]

    tag_counter: Counter[str] = Counter()
    for raw_json, count in tag_q.group_by(MediaItem.tags_json).yield_per(500):
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                for t in parsed:
                    val = str(t).strip()
                    if val:
                        tag_counter[val] += count
        except (ValueError, TypeError):
            continue
    tags = [name for name, _ in sorted(tag_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:120]]
    return MediaFacetsOut(tags=tags, studios=studios)


@router.post("/batch-delete", response_model=BatchDeleteResult)
def batch_delete_media(
    body: BatchDeleteIn,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> BatchDeleteResult:
    """Delete selected media; local removes files, non-local drops index only."""
    deleted: list[int] = []
    failed: list[BatchDeleteFailure] = []
    # Dedupe while preserving order
    seen: set[int] = set()
    ids: list[int] = []
    for mid in body.ids:
        if mid not in seen:
            seen.add(mid)
            ids.append(mid)

    for media_id in ids:
        item = db.get(MediaItem, media_id)
        if not item:
            failed.append(BatchDeleteFailure(id=media_id, error="media not found"))
            continue
        try:
            delete_media_item(db, item)
            deleted.append(media_id)
        except HTTPException as exc:
            db.rollback()
            detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
            failed.append(BatchDeleteFailure(id=media_id, error=detail))
        except Exception as exc:  # noqa: BLE001 — partial success for batch
            db.rollback()
            failed.append(BatchDeleteFailure(id=media_id, error=str(exc)))
    return BatchDeleteResult(deleted=deleted, failed=failed)


def _list_media_page(
    db: Session,
    *,
    q: str | None = None,
    library_id: int | None = None,
    scraped: bool | None = None,
    favorited: bool | None = None,
    in_progress: bool | None = None,
    tag: str | None = None,
    studio: str | None = None,
    subtitle_flag: str | None = None,
    sort: str | None = None,
    page: int = 1,
    page_size: int = 40,
) -> PaginatedMedia:
    query = db.query(MediaItem)
    if library_id is not None:
        query = query.filter(MediaItem.library_id == library_id)
    if q and q.strip():
        clean_q = q.strip()
        fts_ids = fts_media_id_query(db, clean_q)
        if fts_ids is not None:
            query = query.filter(MediaItem.id.in_(fts_ids))
        else:
            like = f"%{clean_q}%"
            query = query.filter(
                or_(
                    MediaItem.title.ilike(like),
                    MediaItem.number.ilike(like),
                    MediaItem.filename.ilike(like),
                    MediaItem.studio.ilike(like),
                    MediaItem.tags_json.ilike(like),
                )
            )
    if scraped is True:
        query = query.filter(MediaItem.scraped_at.isnot(None))
    elif scraped is False:
        query = query.filter(MediaItem.scraped_at.is_(None))
    if favorited is True:
        query = query.join(Favorite, Favorite.media_id == MediaItem.id)
    elif favorited is False:
        query = query.outerjoin(Favorite, Favorite.media_id == MediaItem.id).filter(
            Favorite.id.is_(None)
        )
    if in_progress is True:
        query = query.join(PlaybackProgress, PlaybackProgress.media_id == MediaItem.id).filter(
            _in_progress_condition()
        )
    elif in_progress is False:
        query = query.outerjoin(
            PlaybackProgress, PlaybackProgress.media_id == MediaItem.id
        ).filter(PlaybackProgress.id.is_(None) | (~_in_progress_condition()))
    if tag and tag.strip():
        clean_tag = tag.strip()
        if db.get_bind().dialect.name == "sqlite":
            query = query.filter(
                MediaItem.tags_json.isnot(None),
                text(
                    "EXISTS (SELECT 1 FROM json_each("
                    "CASE WHEN json_valid(media_items.tags_json) THEN media_items.tags_json ELSE '[]' END"
                    ") WHERE json_each.value = :filter_tag)"
                ).bindparams(filter_tag=clean_tag),
            )
        else:
            query = query.filter(MediaItem.tags_json.ilike(f'%"{clean_tag}"%'))
    if studio and studio.strip():
        clean_studio = studio.strip().lower()
        query = query.filter(
            MediaItem.studio.isnot(None),
            func.lower(func.trim(MediaItem.studio)) == clean_studio,
        )
    if subtitle_flag:
        query = query.filter(MediaItem.subtitle_flag == subtitle_flag)

    total = query.with_entities(func.count(MediaItem.id)).scalar() or 0
    order = (
        [PlaybackProgress.updated_at.desc(), MediaItem.id.desc()]
        if in_progress is True and not sort
        else media_order_by(sort)
    )
    items = (
        query.options(joinedload(MediaItem.favorite))
        .order_by(*order)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    backup_map = preload_media_backups(db, items)
    return PaginatedMedia(
        items=[_with_proxied_images(i, backup_map=backup_map) for i in items],  # type: ignore[list-item]
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("", response_model=PaginatedMedia)
def list_media(
    _: Annotated[dict, Depends(require_auth)],
    q: str | None = None,
    library_id: int | None = None,
    scraped: bool | None = None,
    favorited: bool | None = None,
    in_progress: bool | None = None,
    tag: str | None = None,
    studio: str | None = None,
    subtitle_flag: str | None = Query(None, description="e.g. C for Chinese subtitle"),
    sort: str | None = Query(
        None,
        description="number_asc|number_desc|created_asc|created_desc|release_asc|release_desc",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(40, ge=1, le=200),
    db: Session = Depends(get_db),
) -> PaginatedMedia:
    return _list_media_page(
        db,
        q=q,
        library_id=library_id,
        scraped=scraped,
        favorited=favorited,
        in_progress=in_progress,
        tag=tag,
        studio=studio,
        subtitle_flag=subtitle_flag,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get("/query/{cache_buster}", response_model=PaginatedMedia)
def query_media_with_cache_buster(
    cache_buster: str,
    _: Annotated[dict, Depends(require_auth)],
    q: str | None = None,
    library_id: int | None = None,
    scraped: bool | None = None,
    favorited: bool | None = None,
    in_progress: bool | None = None,
    tag: str | None = None,
    studio: str | None = None,
    subtitle_flag: str | None = Query(None, description="e.g. C for Chinese subtitle"),
    sort: str | None = Query(
        None,
        description="number_asc|number_desc|created_asc|created_desc|release_asc|release_desc",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(40, ge=1, le=200),
    db: Session = Depends(get_db),
) -> PaginatedMedia:
    _ = cache_buster
    return _list_media_page(
        db,
        q=q,
        library_id=library_id,
        scraped=scraped,
        favorited=favorited,
        in_progress=in_progress,
        tag=tag,
        studio=studio,
        subtitle_flag=subtitle_flag,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.post("/query", response_model=PaginatedMedia)
def query_media(
    body: MediaListQuery,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> PaginatedMedia:
    return _list_media_page(
        db,
        q=body.q,
        library_id=body.library_id,
        scraped=body.scraped,
        favorited=body.favorited,
        in_progress=body.in_progress,
        tag=body.tag,
        studio=body.studio,
        subtitle_flag=body.subtitle_flag,
        sort=body.sort,
        page=body.page,
        page_size=body.page_size,
    )


@router.get("/{media_id}", response_model=MediaDetail)
def get_media(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> MediaDetail:
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite), joinedload(MediaItem.progress))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")
    return _detail_response(db, item)


def _sync_manual_actors(db: Session, item: MediaItem, actor_names: list[str]) -> None:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in actor_names:
        name = normalize_actor_name(raw)
        if not name or len(name) > 256:
            continue
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(name)

    resolved: list[Actor] = []
    for name in cleaned:
        matches = (
            db.query(Actor)
            .filter(func.lower(func.trim(Actor.name)) == name.casefold())
            .order_by(Actor.id.asc())
            .all()
        )
        if matches:
            resolved.append(pick_canonical(matches))
        else:
            actor = Actor(name=name)
            db.add(actor)
            db.flush()
            resolved.append(actor)

    item.actors = resolved
    db.flush()

    # Clean up unreferenced non-favorited actors
    orphans = (
        db.query(Actor)
        .outerjoin(MediaActor, MediaActor.actor_id == Actor.id)
        .outerjoin(ActorFavorite, ActorFavorite.actor_id == Actor.id)
        .filter(MediaActor.actor_id.is_(None), ActorFavorite.id.is_(None))
        .all()
    )
    for orphan in orphans:
        db.delete(orphan)


def _media_for_edit(db: Session, media_id: int) -> MediaItem:
    reserve_sqlite_writer(db)
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")
    return item


def _edit_value(item: MediaItem, field: MediaMetadataField):
    if field == "actors":
        return [actor.name for actor in item.actors]
    if field == "tags":
        try:
            tags = json.loads(item.tags_json or "[]")
        except ValueError:
            return []
        return [tag for tag in tags if isinstance(tag, str) and tag] if isinstance(tags, list) else []
    return getattr(item, field)


def _comparable_edit_value(field: MediaMetadataField, value):
    if field == "actors" and isinstance(value, list):
        return sorted(value)
    if field in {"actors", "tags"} and value is None:
        return []
    if isinstance(value, str):
        return value.strip() or None
    return value


def _check_edit_conflicts(
    item: MediaItem, body: MediaMetadataUpdate, *, expected_cover_version: str | None = None,
) -> None:
    fields = []
    for field, expected in (body.expected or {}).items():
        if field in body.model_fields_set:
            current = _comparable_edit_value(field, _edit_value(item, field))
            if current not in (
                _comparable_edit_value(field, expected),
                _comparable_edit_value(field, getattr(body, field)),
            ):
                fields.append(field)
    if expected_cover_version is not None and expected_cover_version != _cover_version(item):
        fields.append("cover")
    if fields:
        raise HTTPException(409, {"message": "影片信息已在另一处更新", "fields": fields})


def _apply_metadata(db: Session, item: MediaItem, body: MediaMetadataUpdate) -> None:
    fields_set = body.model_fields_set
    if "title" in fields_set:
        item.title = (body.title or "").strip() or None
    if "plot" in fields_set:
        item.plot = (body.plot or "").strip() or None
    if "studio" in fields_set:
        item.studio = (body.studio or "").strip() or None
    if "release_date" in fields_set:
        item.release_date = (body.release_date or "").strip() or None
    if "runtime" in fields_set:
        item.runtime = body.runtime
    if "score" in fields_set:
        item.score = round(body.score, 1) if body.score is not None else None
    if "tags" in fields_set:
        clean_tags: list[str] = []
        seen_tags: set[str] = set()
        for t in body.tags or []:
            val = str(t).strip()
            if val and len(val) <= 64 and val not in seen_tags:
                seen_tags.add(val)
                clean_tags.append(val)
        item.tags_json = json.dumps(clean_tags, ensure_ascii=False)
        if any(tok in clean_tags for tok in ("中文字幕", "中字")):
            item.subtitle_flag = "C"
    if "actors" in fields_set:
        _sync_manual_actors(db, item, body.actors or [])


def _commit_media_edit(db: Session, item: MediaItem) -> MediaDetail:
    if item.scraped_at is None and any(
        [item.title, item.plot, item.studio, item.release_date, item.cover_url]
    ):
        item.scraped_at = utcnow()
    item.updated_at = utcnow()
    media_id, library_id = item.id, item.library_id
    db.commit()
    bump_revision(library_id)

    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one()
    )
    return _detail_response(db, item)


@router.patch("/{media_id}", response_model=MediaDetail)
def update_media_metadata(
    media_id: int,
    body: MediaMetadataUpdate,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> MediaDetail:
    """Manually edit metadata fields, tags, and actors for a media item."""
    item = _media_for_edit(db, media_id)
    _check_edit_conflicts(item, body)
    _apply_metadata(db, item, body)
    return _commit_media_edit(db, item)


@router.post("/{media_id}/cover", response_model=MediaDetail)
def upload_media_cover(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    file: UploadFile = File(...),
    metadata: str | None = Form(default=None),
    expected_cover_version: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> MediaDetail:
    """Upload a custom cover and optionally save edited metadata in the same transaction."""
    raw = file.file.read(MAX_IMAGE_BYTES + 1)
    if not raw:
        raise HTTPException(400, "上传的图片文件为空")
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "图片体积超过 5 MiB 上限")

    try:
        body = MediaMetadataUpdate.model_validate_json(metadata) if metadata is not None else MediaMetadataUpdate()
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False, include_input=False)) from exc
    item = _media_for_edit(db, media_id)
    _check_edit_conflicts(item, body, expected_cover_version=expected_cover_version)

    stored_url = store_image_bytes(raw)
    if not stored_url:
        raise HTTPException(400, "不支持的图片格式（仅支持 JPG、PNG、WebP、GIF、AVIF）")

    item.cover_url = stored_url
    item.thumb_url = stored_url
    _apply_metadata(db, item, body)
    return _commit_media_edit(db, item)


@router.post("/{media_id}/rescrape-task", response_model=TaskOut, status_code=202)
def enqueue_rescrape(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    body: RescrapeIn | None = None,
    db: Session = Depends(get_db),
) -> TaskOut:
    from urllib.parse import urlsplit
    from app.config import get_settings

    item = db.get(MediaItem, media_id)
    if item is None:
        raise HTTPException(404, "media not found")
    body = body or RescrapeIn()
    inputs = body.model_dump(exclude_none=True)
    url = (body.url or "").strip()
    if url:
        if (body.scrape_source or get_settings().scrape_source) != "stash":
            raise HTTPException(400, "source URL scraping requires Stash")
        try:
            parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                raise ValueError()
        except ValueError:
            raise HTTPException(400, "invalid source URL") from None
        inputs["url"] = url
    try:
        return task_store.task_out(
            db,
            task_store.enqueue(
                db, "rescrape", db.get(Library, item.library_id), media_id=media_id, inputs=inputs
            ),
        )
    except task_store.TaskConflict as exc:
        raise conflict(exc) from exc


@router.post("/{media_id}/rescrape", response_model=MediaDetail, deprecated=True)
async def rescrape_media(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
    body: RescrapeIn | None = None,
) -> MediaDetail:
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")
    if task_store.active_for_library(db, item.library_id):
        raise HTTPException(409, "该媒体库已有后台任务，请先取消或等待完成")
    body = body or RescrapeIn()
    from app.config import get_settings

    settings = get_settings()
    if body.scrape_source:
        settings = settings.model_copy(update={"scrape_source": body.scrape_source})
    source_url = (body.url or "").strip()
    if source_url:
        from urllib.parse import urlsplit

        if settings.scrape_source != "stash":
            raise HTTPException(400, "source URL scraping requires Stash")
        try:
            parsed = urlsplit(source_url)
            valid_url = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        except ValueError:
            valid_url = False
        if not valid_url:
            raise HTTPException(400, "invalid source URL")
    ok = await scrape_media_item(
        db,
        item,
        force=True,
        provider_override=body.provider,
        url_override=source_url or None,
        settings_override=settings,
        source_override=body.scrape_source,
    )
    db.refresh(item)
    if not ok:
        raise HTTPException(502, "scrape failed or no results")
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one()
    )
    return _detail_response(db, item)


@router.post("/{media_id}/translate", response_model=MediaDetail)
async def translate_media(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> MediaDetail:
    """Translate existing title/plot/tags without re-scraping MetaTube.

    Always runs (ignores ``auto_translate``). Source text prefers
    ``title_original`` / ``plot_original``, then current display fields.
    """
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")

    src_title = (item.title_original or item.title or "").strip() or None
    src_plot = (item.plot_original or item.plot or "").strip() or None
    tags: list[str] = []
    if item.tags_json:
        try:
            raw = json.loads(item.tags_json)
            if isinstance(raw, list):
                tags = [str(t) for t in raw if str(t).strip()]
        except (json.JSONDecodeError, TypeError):
            tags = []

    if not src_title and not src_plot and not tags:
        raise HTTPException(400, "nothing to translate")

    # Reset display fields to source language so re-translate uses originals.
    if src_title:
        item.title = src_title
    if src_plot:
        item.plot = src_plot

    await apply_translations(
        db,
        item,
        src_title=src_title,
        src_plot=src_plot,
        tags=tags,
    )
    db.add(item)
    db.commit()
    bump_revision(item.library_id)

    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one()
    )
    return _detail_response(db, item)


@router.delete("/{media_id}", status_code=204)
def delete_media(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> None:
    """Delete local media file + index, or index-only for non-local (e.g. strm)."""
    item = db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "media not found")
    delete_media_item(db, item)


@router.post("/{media_id}/favorite", response_model=MediaDetail)
def favorite_media(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> MediaDetail:
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")
    if item.favorite is None:
        db.add(Favorite(media_id=media_id))
        db.commit()
        item = (
            db.query(MediaItem)
            .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
            .filter(MediaItem.id == media_id)
            .one()
        )
    return _detail_response(db, item)


@router.delete("/{media_id}/favorite", response_model=MediaDetail)
def unfavorite_media(
    media_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> MediaDetail:
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")
    fav = db.query(Favorite).filter(Favorite.media_id == media_id).one_or_none()
    if fav:
        db.delete(fav)
        db.commit()
        item = (
            db.query(MediaItem)
            .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
            .filter(MediaItem.id == media_id)
            .one()
        )
    return _detail_response(db, item, favorited=False)


@router.put("/{media_id}/rename", response_model=MediaDetail)
def rename_media(
    media_id: int,
    body: RenameIn,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> MediaDetail:
    """Rename a media file on disk and update DB path/filename."""
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(404, "media not found")

    result = rename_media_item(db, item.library_id, media_id, body.new_filename)
    if not result.get("ok"):
        raise HTTPException(400, result.get("message", "rename failed"))

    # Refresh and return
    item = (
        db.query(MediaItem)
        .options(joinedload(MediaItem.actors), joinedload(MediaItem.favorite))
        .filter(MediaItem.id == media_id)
        .one()
    )
    return _detail_response(db, item)
