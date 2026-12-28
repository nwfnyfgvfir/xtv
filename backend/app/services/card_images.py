"""On-demand WebP thumbnails of the full cover, keyed by the original content."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Lock
from uuid import uuid4

from PIL import Image, ImageOps

from app.services.images import MAX_IMAGE_BYTES, image_content_type, scraped_image_path, stored_image_name

logger = logging.getLogger(__name__)

# Keep decoding off the event loop and out of the video file reader pool.
_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="card-image")
_locks = [Lock() for _ in range(32)]
_MAX_PIXELS = 20_000_000
_TARGET_BYTES = 40_000


def card_path(source: Path) -> Path:
    return source.parent / "cards-v1" / (source.name + ".webp")


def _webp(image: Image.Image, quality: int) -> bytes:
    buf = BytesIO()
    image.save(buf, "WEBP", quality=quality, method=3)
    return buf.getvalue()


def _encode(source: Path | bytes) -> bytes | None:
    stream = source if isinstance(source, Path) else BytesIO(source)
    with Image.open(stream, formats=("JPEG", "PNG", "WEBP", "AVIF", "GIF")) as image:
        if image.width * image.height > _MAX_PIXELS or getattr(image, "is_animated", False):
            return None
        # Fit the complete artwork, including text at either edge. Never crop or upscale it.
        image.thumbnail((576, 576), Image.Resampling.LANCZOS)
        thumb = ImageOps.exif_transpose(image)
        data = _webp(thumb, 82)
        if len(data) > _TARGET_BYTES:
            data = _webp(thumb, 72)
        # High-detail artwork can exceed the budget even at lower quality.
        while len(data) > _TARGET_BYTES and max(thumb.size) > 128:
            scale = min(0.85, (_TARGET_BYTES / len(data)) ** 0.5)
            edge = max(128, int(max(thumb.size) * scale))
            thumb.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            data = _webp(thumb, 72)
        return data


def _write_card(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    path = target.with_name(f"{uuid4().hex}.tmp")
    try:
        path.write_bytes(data)
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)


def _card_bytes(source: Path | bytes) -> bytes | None:
    try:
        size = source.stat().st_size if isinstance(source, Path) else len(source)
        if size <= 20_000 or size > MAX_IMAGE_BYTES:
            return None
        if isinstance(source, Path):
            original = source
        else:
            name = stored_image_name(source)
            if not name:
                return None
            original = scraped_image_path(name)
        # An anonymous proxy request must never create a permanent file.
        if original is None or not original.is_file():
            data = _encode(source)
            return data if data and len(data) < size else None

        target = card_path(original)
        with _locks[hash(target) % len(_locks)]:
            if target.is_file() and target.stat().st_size < size:
                data = target.read_bytes()
                if image_content_type(data) == "image/webp" and int.from_bytes(data[4:8], "little") + 8 == len(data):
                    return data
            data = _encode(source)
            if not data or len(data) >= size:
                return None
            try:
                _write_card(target, data)
            except OSError:
                logger.warning("Cannot persist card image %s", target.name, exc_info=True)
            return data
    except (OSError, ValueError, SyntaxError, KeyError, Image.DecompressionBombError):
        # Keep the original image and normal fallback order for unsupported input.
        return None


async def card_bytes(source: Path | bytes) -> bytes | None:
    return await asyncio.get_running_loop().run_in_executor(_workers, _card_bytes, source)
