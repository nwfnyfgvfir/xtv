from __future__ import annotations

import mimetypes
import os
import re
from collections import Counter
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from app.config import get_settings

SubtitleType = Literal["srt", "vtt", "ass"]

SUBTITLE_EXTS = frozenset({"srt", "vtt", "ass"})

# Prefer Chinese-style tracks as default (filename tokens).
_CN_TOKENS = re.compile(
    r"(?i)(?:^|[.\-_])"
    r"(?:zh|chs|chi|cn|sc|simplified|中|中文|简|简体)"
    r"(?:$|[.\-_])"
    r"|中文字幕|中字"
)
# FOO-001-C.srt / FOO-001.C.srt / FOO-001_C.srt habit for Chinese subs.
_C_FLAG = re.compile(r"(?i)(?:^|[.\-_])C(?:$|[.\-_])")

_MIME: dict[str, str] = {
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "ass": "text/x-ssa; charset=utf-8",
}


def subtitle_type(path: Path) -> SubtitleType:
    ext = path.suffix.lower().lstrip(".")
    if ext not in SUBTITLE_EXTS:
        raise ValueError(f"unsupported subtitle extension: {ext}")
    return ext  # type: ignore[return-value]


def mime_for_subtitle(path: Path) -> str:
    return _MIME.get(path.suffix.lower().lstrip("."), "text/plain; charset=utf-8")


def is_sidecar_match(media_stem: str, filename: str) -> bool:
    """True if filename is a same-dir sidecar for media stem S."""
    if not media_stem or not filename:
        return False
    name = Path(filename).name
    if name != filename:
        return False
    if any(sep in name for sep in ("/", "\\")) or ".." in name:
        return False
    path = Path(name)
    ext = path.suffix.lower().lstrip(".")
    if ext not in SUBTITLE_EXTS:
        return False
    t = path.stem
    s = media_stem
    if t.casefold() == s.casefold():
        return True
    tl, sl = t.casefold(), s.casefold()
    return tl.startswith(sl + ".") or tl.startswith(sl + "-") or tl.startswith(sl + "_")


def _media_stems(media_path: Path, entries: list[Path], *, replacing: Path | None = None) -> Counter[str]:
    stem = media_path.stem.casefold()
    stems = Counter({stem: 1})
    extensions = get_settings().extension_set | {"strm", "ts"}
    for path in entries:
        sibling = path.stem.casefold()
        if path == media_path or path == replacing or not (
            sibling == stem or sibling.startswith((stem + ".", stem + "-", stem + "_"))
        ):
            continue
        if path.suffix.lower().lstrip(".") in extensions or (mimetypes.guess_type(path.name)[0] or "").startswith("video/"):
            if not path.is_dir():
                stems[sibling] += 1
    return stems


def _owned_prefix(media_path: Path, sub: Path, stems: Counter[str]) -> int | None:
    """Return the length of the unique, most specific media basename in a sidecar name."""
    if not is_sidecar_match(media_path.stem, sub.name):
        return None
    name = sub.stem
    target = media_path.stem.casefold()
    boundaries = [m.start() for m in re.finditer(r"[.\-_]", name)]
    for end in (len(name), *reversed(boundaries)):
        prefix = name[:end].casefold()
        count = stems.get(prefix, 0)
        if count:
            return end if prefix == target and count == 1 else None
    return None


def _resolved_subtitle(path: Path) -> Path | None:
    candidate = path.resolve()
    if (candidate.parent == path.parent and candidate.suffix.lower().lstrip(".") in SUBTITLE_EXTS
            and candidate.is_file()):
        return candidate
    return None


def _owned_sidecars(media_path: Path, entries: list[Path]) -> list[tuple[Path, int]]:
    stems = _media_stems(media_path, entries)
    owned = []
    for path in entries:
        length = _owned_prefix(media_path, path, stems)
        if length is not None and _resolved_subtitle(path):
            owned.append((path, length))
    return owned


def _sidecar_candidates(media_path: Path) -> list[Path]:
    # Only matching prefixes can own a track. Keep competing video names for _media_stems.
    prefix = media_path.stem.casefold()
    with os.scandir(media_path.parent) as entries:
        return [Path(entry.path) for entry in entries if entry.name.casefold().startswith(prefix)]


def discover_sidecar_subtitles(media_path: Path) -> list[Path]:
    """List sidecars that belong to this file among all sibling media files."""
    try:
        media_path = media_path.resolve()
        owned = _owned_sidecars(media_path, _sidecar_candidates(media_path))
    except (OSError, RuntimeError):
        return []
    return sorted((path for path, _ in owned), key=lambda path: (path.name.casefold(), path.name))


def plan_sidecar_renames(media_path: Path, new_path: Path) -> list[tuple[Path, Path]]:
    entries = list(media_path.parent.iterdir())
    owned = _owned_sidecars(media_path, entries)
    if not owned:
        return []
    if media_path.parent != new_path.parent:
        entries = list(new_path.parent.iterdir())
    new_stems = _media_stems(new_path, entries, replacing=media_path)
    renames = []
    destinations = set()
    for path, length in owned:
        destination = new_path.with_name(new_path.stem + path.name[length:])
        if destination == path:
            continue
        if (os.path.lexists(destination) or destination in destinations
                or _owned_prefix(new_path, destination, new_stems) is None):
            raise ValueError(f"字幕重命名冲突，无法使用 {destination.name}")
        renames.append((path, destination))
        destinations.add(destination)
    return renames


def is_chinese_subtitle_name(filename: str) -> bool:
    name = Path(filename).name
    stem = Path(name).stem
    if _CN_TOKENS.search(stem) or _CN_TOKENS.search(name):
        return True
    # FOO-001-C → middle token C after media stem is treated as Chinese.
    if _C_FLAG.search(stem) or re.search(r"(?i)-C(?:-|$)", stem):
        return True
    return False


def subtitle_display_name(media_stem: str, path: Path) -> str:
    """Human label for UI: 中文 / 默认 / raw middle token (distinct for multi-track switch)."""
    t = path.stem
    s = media_stem
    middle = ""
    if t.casefold() == s.casefold():
        middle = ""
    elif t.casefold().startswith(s.casefold()):
        rest = t[len(s) :]
        if rest and rest[0] in ".-_":
            middle = rest[1:]
        else:
            middle = rest
    else:
        middle = t

    # Same basename as video: FOO-001.srt → 默认 (vs FOO-001-C.srt → 中文)
    if not middle:
        return "默认"
    if is_chinese_subtitle_name(path.name) or is_chinese_subtitle_name(f"x-{middle}.srt"):
        # Single C marker
        if re.fullmatch(r"(?i)C", middle) or re.fullmatch(r"(?i)C(?:[.\-_].*)?", middle):
            return "中文"
        low = middle.casefold()
        if any(tok in low for tok in ("zh", "chs", "chi", "cn", "sc", "中", "简")) or "中" in middle:
            return "中文"
        if any(tok in low for tok in ("cht", "tc", "繁")) or "繁" in middle:
            return "繁体"
        return "中文"
    if re.fullmatch(r"(?i)cht|tc|traditional", middle) or "繁" in middle:
        return "繁体"
    return middle


def sort_and_pick_default(paths: list[Path]) -> list[tuple[Path, bool]]:
    """Stable sort by name; mark one default (Chinese preferred)."""
    ordered = sorted(paths, key=lambda p: p.name.casefold())
    default_idx = 0
    for i, p in enumerate(ordered):
        if is_chinese_subtitle_name(p.name):
            default_idx = i
            break
    return [(p, i == default_idx) for i, p in enumerate(ordered)]


def resolve_sidecar_file(media_path: Path, filename: str) -> Path:
    """
    Resolve a safe sibling subtitle path.
    Raises ValueError on invalid / non-matching / missing files.
    """
    media_path = Path(media_path).resolve()
    raw = (filename or "").strip()
    if not raw:
        raise ValueError("empty filename")
    # basename only — reject separators and ..
    if "/" in raw or "\\" in raw or raw in (".", "..") or ".." in raw:
        raise ValueError("path traversal rejected")
    base = Path(raw).name
    if base != raw:
        raise ValueError("path traversal rejected")

    path = media_path.with_name(base)
    try:
        stems = _media_stems(media_path, _sidecar_candidates(media_path))
        if _owned_prefix(media_path, path, stems) is not None:
            candidate = _resolved_subtitle(path)
            if candidate is not None:
                return candidate
    except (OSError, RuntimeError) as exc:
        raise ValueError("subtitle could not be resolved") from exc
    raise ValueError("subtitle missing or does not belong to this media file")


def build_subtitle_tracks(media_id: int, media_path: Path) -> list[dict]:
    """Build serializable track dicts for PlayInfo (url relative to API root)."""
    from app.services.auth import append_stream_signature

    paths = discover_sidecar_subtitles(media_path)
    if not paths:
        return []
    stem = Path(media_path).stem
    tracks: list[dict] = []
    for sub_path, is_default in sort_and_pick_default(paths):
        typ = subtitle_type(sub_path)
        raw_url = f"/api/stream/{media_id}/subtitle?file={quote(sub_path.name)}"
        signed_url = append_stream_signature(raw_url, media_id, sub_file=sub_path.name)
        tracks.append(
            {
                "name": subtitle_display_name(stem, sub_path),
                "url": signed_url,
                "type": typ,
                "filename": sub_path.name,
                "default": is_default,
            }
        )
    return tracks
