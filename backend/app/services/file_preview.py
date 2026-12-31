"""Read-only previews for files, independent of the library index."""
from __future__ import annotations

import codecs
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException

from app.config import get_settings
from app.schemas import PlayInfo, SubtitleTrack
from app.services.auth import append_stream_signature
from app.services.files import IMAGE_TYPES, VIDEO_TYPES, file_kind, regular_entry, valid_name, version
from app.services.strm import read_strm_target
from app.services.subtitles import (
    discover_sidecar_subtitles, mime_for_subtitle, sort_and_pick_default, subtitle_display_name, subtitle_type,
)

TEXT_LIMIT = 512 * 1024


def content_type(source: Path) -> str:
    suffix = source.suffix[1:].lower()
    if file_kind(suffix) == "subtitle":
        return mime_for_subtitle(source)
    mime = VIDEO_TYPES.get(suffix) or IMAGE_TYPES.get(suffix)
    if not mime:
        raise HTTPException(415, "该文件不支持直接播放或显示")
    return mime


def _content_url(path: str, stamp: str) -> str:
    query = urlencode({"path": path, "version": stamp})
    return append_stream_signature(f"/api/files/content?{query}", 0, sub_file=f"preview/{stamp}/{path}")


def _subtitle_tracks(source: Path) -> list[SubtitleTrack]:
    root = get_settings().media_root_path
    available = {}
    for sub in discover_sidecar_subtitles(source):
        try:
            info = sub.lstat()
            if valid_name(sub.name) and regular_entry(info):
                available[sub] = version(info)
        except OSError:
            continue
    return [
        SubtitleTrack(
            name=subtitle_display_name(source.stem, sub), filename=sub.name, type=subtitle_type(sub),
            default=default, url=_content_url(sub.relative_to(root).as_posix(), available[sub]),
        )
        for sub, default in sort_and_pick_default(list(available))
    ]


def _text_preview(source: Path) -> dict:
    with source.open("rb") as stream:
        raw = stream.read(TEXT_LIMIT + 1)
    truncated = len(raw) > TEXT_LIMIT
    raw = raw[:TEXT_LIMIT]
    encodings = ("utf-8-sig", "gb18030")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encodings = ("utf-16",)
    for encoding in encodings:
        try:
            # Don't replace a multi-byte character cut off by the preview limit.
            text = codecs.getincrementaldecoder(encoding)().decode(raw, final=not truncated)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:
            break
        return {
            "kind": "text", "text": text, "truncated": truncated,
            "encoding": "UTF-8" if encoding == "utf-8-sig" else encoding.upper(),
        }
    raise HTTPException(415, "无法识别文本编码或文件包含二进制内容，请下载后查看")


def preview_info(source: Path, path: str, stamp: str) -> dict:
    kind = file_kind(source.suffix[1:].lower())
    if kind in ("text", "subtitle"):
        return _text_preview(source)
    if kind == "image":
        return {"kind": "image", "url": _content_url(path, stamp)}
    if kind == "video":
        play = PlayInfo(kind="local", play_url=_content_url(path, stamp), subtitles=_subtitle_tracks(source))
    elif kind == "strm":
        target = read_strm_target(source) or ""
        try:
            parts = urlsplit(target)
            valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(400, "STRM 文件中没有有效的 HTTP(S) 播放地址")
        play = PlayInfo(kind="direct", play_url=target)
    else:
        raise HTTPException(415, "暂不支持预览此格式，请下载后查看")
    return {"kind": "video", "play": play}
