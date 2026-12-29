"""Plan disk changes and reconcile library rows in the same operation."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import reserve_sqlite_writer
from app.models import MediaItem
from app.services.actors import delete_orphan_actors
from app.services.files import (
    check_name, checked_source, libraries, move_no_replace, regular_entry, resolve_path, valid_name, version,
)
from app.services.library_revision import bump_revision
from app.services.scanner import update_media_path
from app.services.subtitles import discover_sidecar_subtitles, plan_sidecar_renames
from app.services.task_store import active_for_library

logger = logging.getLogger(__name__)


class Selection(BaseModel):
    path: str = Field(min_length=1)
    version: str = Field(min_length=1)


class FileAction(BaseModel):
    action: Literal["rename", "move", "delete"]
    items: list[Selection] = Field(min_length=1, max_length=100)
    destination: str | None = None
    name: str | None = None
    confirmation: str | None = None


@dataclass
class Plan:
    paths: dict[Path, Path | None] = field(default_factory=dict)
    rows: list[tuple[MediaItem, Path | None, int | None]] = field(default_factory=list)
    affected: set[int] = field(default_factory=set)
    extras: list[str] = field(default_factory=list)
    files: int = 0
    folders: int = 0
    size: int = 0
    fingerprint: Any = field(default_factory=hashlib.sha256)

    def inspect(self, path: Path) -> None:
        st = path.lstat()
        if not regular_entry(st) or not valid_name(path.name) or (stat.S_ISDIR(st.st_mode) and path.is_mount()):
            raise HTTPException(409, "选中项目包含链接、挂载点、隐藏或特殊文件，无法整体操作")
        self.fingerprint.update(f"{path}\0{version(st)}\0".encode())
        if stat.S_ISDIR(st.st_mode):
            self.folders += 1
            for child in sorted(path.iterdir(), key=lambda p: p.name):
                self.inspect(child)
        else:
            self.files += 1
            self.size += st.st_size

    def summary(self) -> dict:
        return {
            "files": self.files, "folders": self.folders, "size": self.size,
            "extras": self.extras, "indexed": len(self.rows),
            "removed": sum(lib_id is None for _, _, lib_id in self.rows),
            "confirmation": self.fingerprint.hexdigest(),
        }


def _target_library(roots: dict[int, Path], item: MediaItem, target: Path) -> int | None:
    direct = [lid for lid, root in roots.items() if target.parent == root]
    if item.library_id in direct:
        return item.library_id
    if len(direct) > 1:
        raise HTTPException(409, "多个媒体库共用目标目录，无法确定影片所属库")
    if direct:
        return direct[0]
    # Keep previously indexed subdirectory items when renaming them in place.
    if Path(item.path).parent == target.parent:
        return item.library_id
    return None


def _index_changes(db: Session, plan: Plan, roots: dict[int, Path]) -> None:
    folders = {p for p in plan.paths if p.is_dir()}
    filters = [MediaItem.path.in_([str(p) for p in plan.paths])]
    filters.extend(MediaItem.path.startswith(str(p) + os.sep, autoescape=True) for p in folders)
    targets = set()
    for item in db.query(MediaItem).filter(or_(*filters)).order_by(MediaItem.id):
        path = Path(item.path)
        base = path if path in plan.paths else next((p for p in folders if p in path.parents), None)
        if base is None:
            continue
        target = plan.paths[base]
        if target and base != path:
            target = target / path.relative_to(base)
        lib_id = _target_library(roots, item, target) if target else None
        if target and base in folders and base.parent == plan.paths[base].parent:
            lib_id = item.library_id
        if target and target.suffix.lower() != path.suffix.lower():
            raise HTTPException(409, "已入库影片改名时请保留原扩展名")
        if lib_id is not None:
            if (lib_id, target) in targets:
                raise HTTPException(409, "目标库会产生重复的影片记录")
            targets.add((lib_id, target))
            plan.affected.add(lib_id)
        plan.rows.append((item, target, lib_id))
        plan.affected.add(item.library_id)
        plan.fingerprint.update(f"{item.id}:{item.library_id}:{lib_id}:{path}\0".encode())

    destinations = [str(p) for p in plan.paths.values() if p is not None]
    if destinations:
        conflicts = [MediaItem.path.in_(destinations)]
        conflicts.extend(MediaItem.path.startswith(str(plan.paths[p]) + os.sep, autoescape=True) for p in folders)
        if db.query(MediaItem.id).filter(or_(*conflicts)).first():
            raise HTTPException(409, "目标位置已有关联的媒体记录，请先核对媒体库")
    if any(active_for_library(db, lid) for lid in plan.affected):
        raise HTTPException(409, "相关媒体库有进行中的任务，请等待任务完成后重试")


def _plan(db: Session, body: FileAction, *, applying: bool = False) -> Plan:
    selected = [checked_source(s.path, s.version) for s in body.items]
    if len(set(selected)) != len(selected) or len({p.parent for p in selected}) != 1:
        raise HTTPException(400, "请在同一目录中选择不同项目")
    dest = None
    if body.action == "move":
        if body.destination is None:
            raise HTTPException(400, "请选择目标目录")
        dest = resolve_path(body.destination, directory=True)
        if dest == selected[0].parent:
            raise HTTPException(409, "文件已在此目录")
    if body.action == "rename":
        if len(selected) != 1 or not body.name:
            raise HTTPException(400, "请选择一个项目并输入新名称")
        check_name(body.name)

    roots = libraries(db)
    plan = Plan()
    plan.fingerprint.update(body.action.encode())
    media_exts = get_settings().extension_set | {"strm", "ts"}
    for source in selected:
        target = None
        if body.action == "rename":
            target = source.with_name(body.name)
        elif dest:
            target = dest / source.name
        plan.paths[source] = target
        if source.is_dir():
            if any(root.is_relative_to(source) for root in roots.values()):
                raise HTTPException(409, "不能修改媒体库根目录或其上级文件夹")
            if target and target.is_relative_to(source):
                raise HTTPException(409, "不能将文件夹移入自身或其子目录")
        elif source.suffix[1:].lower() in media_exts:
            try:
                if target:
                    if source.suffix.lower() != target.suffix.lower():
                        raise HTTPException(409, "影片改名时请保留原扩展名")
                    related = plan_sidecar_renames(source, target)
                else:
                    related = [(s, None) for s in discover_sidecar_subtitles(source)]
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            for sub, new_sub in related:
                if sub not in selected:
                    plan.extras.append(sub.name)
                plan.paths[sub] = new_sub

    destinations = set()
    for source, target in plan.paths.items():
        if target:
            if target in destinations or os.path.lexists(target):
                raise HTTPException(409, f"目标已存在同名项目「{target.name}」")
            if any(root.is_relative_to(target) for root in roots.values()):
                raise HTTPException(409, "目标位置已配置为媒体库，请先核对目录")
            destinations.add(target)
        plan.inspect(source)
        plan.fingerprint.update(f"{target}\0".encode())
    if applying:
        # A directory preview may walk a large tree. Acquire SQLite's single writer
        # only after filesystem inspection, then recheck the current configuration.
        reserve_sqlite_writer(db)
        if roots != libraries(db):
            raise HTTPException(409, "媒体库目录已变化，请重新确认")
    _index_changes(db, plan, roots)
    return plan


def preview_files(db: Session, body: FileAction) -> dict:
    return _plan(db, body).summary()


def change_files(db: Session, body: FileAction) -> dict:
    plan = _plan(db, body, applying=True)
    result = plan.summary()
    if body.confirmation != result["confirmation"]:
        raise HTTPException(409, "操作范围或文件已变化，请重新预览并确认")

    # Hide deletions on the same filesystem until the database has committed.
    staged = []
    try:
        for source, target in plan.paths.items():
            destination = target or source.with_name(f".tv-delete-{uuid4().hex}")
            move_no_replace(source, destination)
            staged.append((source, destination))
        for item, target, lib_id in plan.rows:
            if lib_id is None:
                db.delete(item)
            else:
                item.library_id = lib_id
                update_media_path(item, Path(item.path), target)
        if result["removed"]:
            db.flush()
            delete_orphan_actors(db)
        db.commit()
    except Exception:
        for source, destination in reversed(staged):
            try:
                move_no_replace(destination, source)
            except OSError:
                logger.exception("Failed to restore %s from %s", source, destination)
        db.rollback()
        raise

    for lid in plan.affected:
        bump_revision(lid)
    warnings = []
    if body.action == "delete":
        for source, staged_path in staged:
            try:
                if staged_path.is_dir():
                    shutil.rmtree(staged_path)
                else:
                    staged_path.unlink()
            except OSError:
                logger.exception("Failed to purge %s", staged_path)
                warnings.append(f"「{source.name}」已移除，请在原目录手动清理 {staged_path.name}")
    return {**result, "warnings": warnings}
