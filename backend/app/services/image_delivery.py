"""One response policy for artwork on every media and performer page."""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.services.image_backups import local_image_urls, preload_backup_map
from app.services.images import prefer_local_images, rewrite_image_url, site_image_path

MEDIA_IMAGE_FIELDS = ("cover_url", "thumb_url", "backdrop_url")
ACTOR_IMAGE_FIELDS = ("image_url",)


def preload_media_backups(db: Session | None, items: Iterable[object]) -> dict[str, str]:
    return preload_backup_map(db, items, MEDIA_IMAGE_FIELDS)


def preload_actor_backups(db: Session | None, actors: Iterable[object]) -> dict[str, str]:
    return preload_backup_map(db, actors, ACTOR_IMAGE_FIELDS)


def _card_url(url: str) -> str:
    # Never append TV parameters to an external provider's signed URL.
    if not site_image_path(url):
        return url
    return url + ("&" if "?" in url else "?") + "variant=card"


def media_image_urls(item, *, backup_map: dict[str, str] | None = None) -> dict[str, str | list[str] | bool | None]:
    backups = local_image_urls(item, MEDIA_IMAGE_FIELDS, backup_map=backup_map)
    local_first = prefer_local_images()
    urls = {}
    candidates = []
    for field in MEDIA_IMAGE_FIELDS:
        primary = rewrite_image_url(
            getattr(item, field, None),
            provider=item.provider,
            provider_id=item.provider_id,
        )
        local = backups[field]
        urls[field] = primary
        urls[field.removesuffix("_url") + "_local_url"] = local
        # Keep both sources for the same cover ahead of different artwork.
        candidates.extend((local, primary) if local_first else (primary, local))
    cards = [_card_url(url) for url in dict.fromkeys(candidates) if url]
    return {**urls, "prefer_local_images": local_first, "card_image_urls": cards}


def attach_media_images(data, item, *, backup_map: dict[str, str] | None = None) -> None:
    for field, url in media_image_urls(item, backup_map=backup_map).items():
        setattr(data, field, url)


def actor_image_urls(actor, *, backup_map: dict[str, str] | None = None) -> dict[str, str | bool | None]:
    # MetaTube primary requires a movie ID, so portraits use the general URL route.
    return {
        "prefer_local_images": prefer_local_images(),
        "image_url": rewrite_image_url(actor.image_url),
        "image_local_url": local_image_urls(actor, ACTOR_IMAGE_FIELDS, backup_map=backup_map)[
            "image_url"
        ],
    }
