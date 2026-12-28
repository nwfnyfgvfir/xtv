from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_auth
from app.models import Library, MediaItem
from app.schemas import BrowseDirEntry, BrowseDirsOut, LibraryCreate, LibraryOrder, LibraryOut, LibraryUpdate, TaskOut
from app.services.actors import delete_orphan_actors
from app.services.fs_browse import BrowseError, list_subdirectories
from app.services import task_store
from app.api.tasks import conflict
from app.services.library_revision import get_revision
from app.services.watcher import reload_watches, watcher_status

router = APIRouter()


def _library_outputs(db: Session, libraries: list[Library]) -> list[LibraryOut]:
    if not libraries:
        return []
    counts = db.query(MediaItem.library_id, func.count()).group_by(MediaItem.library_id)
    if len(libraries) == 1:
        counts = counts.filter(MediaItem.library_id == libraries[0].id)
    media_counts = dict(counts.all())
    states = {entry["id"]: entry for entry in watcher_status().get("libraries", [])}
    result = []
    for lib in libraries:
        data = LibraryOut.model_validate(lib)
        state = states.get(lib.id)
        if state:
            data.watch_mode, data.watch_error = state["mode"], state["error"]
        data.media_count = media_counts.get(lib.id, 0)
        data.content_revision = get_revision(lib.id)
        result.append(data)
    return result


@router.get("/browse", response_model=BrowseDirsOut)
def browse_directories(
    _: Annotated[dict, Depends(require_auth)],
    path: str = "",
) -> BrowseDirsOut:
    """List subdirectories under MEDIA_ROOT for the library path picker."""
    try:
        result = list_subdirectories(path)
    except BrowseError as e:
        raise HTTPException(e.status_code, e.message) from e
    return BrowseDirsOut(
        path=result.path,
        parent=result.parent,
        directories=[BrowseDirEntry(name=d.name, path=d.path) for d in result.directories],
    )


@router.get("", response_model=list[LibraryOut])
def list_libraries(
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> list[LibraryOut]:
    libs = db.query(Library).order_by(Library.sort_order.asc(), Library.id.asc()).all()
    return _library_outputs(db, libs)


@router.get("/query/{cache_buster}", response_model=list[LibraryOut])
def query_libraries_with_cache_buster(
    cache_buster: str,
    user: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> list[LibraryOut]:
    """List libraries under a request-specific URL."""
    return list_libraries(user, db)


@router.put("/order", response_model=list[LibraryOut])
def order_libraries(
    body: LibraryOrder,
    user: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> list[LibraryOut]:
    if len(set(body.ids)) != len(body.ids):
        raise HTTPException(422, "媒体库排序不能包含重复项")
    libraries = {lib.id: lib for lib in db.query(Library).all()}
    if set(body.ids) != set(libraries):
        raise HTTPException(409, "媒体库列表已变化，请刷新后重新排序")
    for position, library_id in enumerate(body.ids):
        libraries[library_id].sort_order = position
    db.commit()
    return list_libraries(user, db)


@router.post("", response_model=LibraryOut)
def create_library(
    body: LibraryCreate,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> LibraryOut:
    last_order = db.query(func.max(Library.sort_order)).scalar()
    lib = Library(**body.model_dump(), sort_order=(last_order + 1 if last_order is not None else 0))
    db.add(lib)
    db.commit()
    db.refresh(lib)
    reload_watches()
    return _library_outputs(db, [lib])[0]


@router.patch("/{library_id}", response_model=LibraryOut)
def update_library(
    library_id: int,
    body: LibraryUpdate,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> LibraryOut:
    lib = db.get(Library, library_id)
    if not lib:
        raise HTTPException(404, "library not found")
    data = body.model_dump(exclude_unset=True)
    for key in ("name", "path", "type", "enabled", "auto_scan_enabled"):
        if key in data and data[key] is None:
            raise HTTPException(422, f"{key} cannot be null")
    if "path" in data and data["path"] != lib.path and task_store.active_for_library(db, library_id):
        raise HTTPException(409, "请先取消或等待该媒体库的后台任务完成，再修改目录")
    for k, v in data.items():
        setattr(lib, k, v)
    db.add(lib)
    db.commit()
    db.refresh(lib)
    reload_watches()
    return _library_outputs(db, [lib])[0]


@router.delete("/{library_id}", status_code=204)
def delete_library(
    library_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> None:
    lib = db.get(Library, library_id)
    if not lib:
        raise HTTPException(404, "library not found")
    if task_store.active_for_library(db, library_id):
        raise HTTPException(409, "请先取消或等待该媒体库的后台任务完成，再删除媒体库")
    db.delete(lib)
    db.flush()
    delete_orphan_actors(db)
    db.commit()
    reload_watches()


@router.post("/{library_id}/scan", response_model=TaskOut, status_code=202)
def scan_library(
    library_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> TaskOut:
    lib = db.get(Library, library_id)
    if not lib:
        raise HTTPException(404, "library not found")
    try:
        return task_store.task_out(db, task_store.enqueue(db, "scan", lib))
    except task_store.TaskConflict as exc:
        raise conflict(exc) from exc


@router.post("/{library_id}/rescrape-pending", response_model=TaskOut, status_code=202)
def rescrape_pending_library(
    library_id: int,
    _: Annotated[dict, Depends(require_auth)],
    db: Session = Depends(get_db),
) -> TaskOut:
    """Scrape all unscraped items (with number) in the library — no filesystem scan."""
    lib = db.get(Library, library_id)
    if not lib:
        raise HTTPException(404, "library not found")
    try:
        return task_store.task_out(db, task_store.enqueue(db, "rescrape_pending", lib))
    except task_store.TaskConflict as exc:
        raise conflict(exc) from exc
