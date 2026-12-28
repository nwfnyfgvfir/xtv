from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class LibraryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    path: str = Field(min_length=1, max_length=1024)
    type: Literal["local", "strm", "mixed"] = "mixed"
    enabled: bool = True
    auto_scan_enabled: bool = True


class LibraryUpdate(BaseModel):
    name: str | None = None
    path: str | None = None
    type: Literal["local", "strm", "mixed"] | None = None
    enabled: bool | None = None
    auto_scan_enabled: bool | None = None


class LibraryOrder(BaseModel):
    ids: list[int] = Field(min_length=1)


class LibraryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sort_order: int = 0
    name: str
    path: str
    type: str
    enabled: bool
    auto_scan_enabled: bool = True
    watch_mode: str | None = None
    watch_error: str | None = None
    media_count: int = 0
    # In-process LibraryChanged generation (bumped on ingest/remove/scrape).
    content_revision: int = 0
    created_at: datetime


class BrowseDirEntry(BaseModel):
    name: str
    path: str  # relative to MEDIA_ROOT, posix


class BrowseDirsOut(BaseModel):
    path: str
    parent: str | None = None
    directories: list[BrowseDirEntry]


class ActorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    provider: str | None = None
    provider_id: str | None = None
    image_url: str | None = None
    image_local_url: str | None = None
    prefer_local_images: bool = False
    favorited: bool = False


class ActorListItem(ActorOut):
    media_count: int = 0
    first_release_date: str | None = None


class ActorDetail(ActorListItem):
    pass


class MediaListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    library_id: int
    filename: str
    number: str | None = None
    title: str | None = None
    cover_url: str | None = None
    thumb_url: str | None = None
    backdrop_url: str | None = None
    cover_local_url: str | None = None
    thumb_local_url: str | None = None
    backdrop_local_url: str | None = None
    prefer_local_images: bool = False
    card_image_urls: list[str] = Field(default_factory=list)
    source_type: str
    provider: str | None = None
    release_date: str | None = None
    score: float | None = None
    scraped_at: datetime | None = None
    favorited: bool = False
    subtitle_flag: str | None = None
    disc: str | None = None


class ProgressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    media_id: int
    position_sec: float = Field(ge=0, allow_inf_nan=False)
    duration_sec: float | None = Field(default=None, allow_inf_nan=False)
    hidden_from_continue_watching: bool = False
    updated_at: datetime | None = None


class MediaDetail(MediaListItem):
    path: str
    plot: str | None = None
    provider_id: str | None = None
    runtime: int | None = None
    studio: str | None = None
    strm_target: str | None = None
    tags_json: str | None = None
    file_size: int | None = None
    created_at: datetime
    updated_at: datetime
    actors: list[ActorOut] = []
    cover_version: str | None = None
    progress: ProgressOut | None = None


class MediaListQuery(BaseModel):
    q: str | None = None
    library_id: int | None = None
    scraped: bool | None = None
    favorited: bool | None = None
    in_progress: bool | None = None
    tag: str | None = None
    studio: str | None = None
    subtitle_flag: str | None = None
    sort: str | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=40, ge=1, le=200)


class ContinueWatchingItem(MediaListItem):
    position_sec: float = 0
    duration_sec: float | None = None
    progress_percent: float = 0
    last_watched_at: datetime | None = None


class MediaFacetsOut(BaseModel):
    tags: list[str] = []
    studios: list[str] = []


MediaMetadataField = Literal["title", "plot", "studio", "release_date", "runtime", "score", "tags", "actors"]


class MediaMetadataUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=512)
    plot: str | None = Field(default=None, max_length=20000)
    studio: str | None = Field(default=None, max_length=256)
    release_date: str | None = Field(default=None, max_length=32)
    runtime: int | None = Field(default=None, ge=0, le=100000)
    score: float | None = Field(default=None, ge=0, le=10)
    tags: list[str] | None = None
    actors: list[str] | None = None
    expected: dict[MediaMetadataField, str | int | float | list[str] | None] | None = None


class RescrapeIn(BaseModel):
    scrape_source: Literal["metatube", "stash"] | None = None
    provider: str | None = None
    url: str | None = Field(default=None, max_length=2048)


class PaginatedMedia(BaseModel):
    items: list[MediaListItem]
    total: int
    page: int
    page_size: int


class DuplicateMediaItem(MediaListItem):
    path: str
    file_size: int | None = None
    library_name: str = ""


class DuplicateGroup(BaseModel):
    number: str
    count: int
    items: list[DuplicateMediaItem]


class PaginatedDuplicateGroups(BaseModel):
    items: list[DuplicateGroup]
    total: int
    page: int
    page_size: int


class BatchDeleteIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)


class BatchDeleteFailure(BaseModel):
    id: int
    error: str


class BatchDeleteResult(BaseModel):
    deleted: list[int]
    failed: list[BatchDeleteFailure]


class PaginatedActors(BaseModel):
    items: list[ActorListItem]
    total: int
    page: int
    page_size: int


class SubtitleTrack(BaseModel):
    name: str
    url: str
    type: Literal["srt", "vtt", "ass"]
    filename: str
    default: bool = False


class PlayInfo(BaseModel):
    play_url: str
    kind: Literal["local", "direct"]
    headers: dict[str, str] | None = None
    subtitles: list[SubtitleTrack] = []


class ProgressIn(BaseModel):
    position_sec: float = Field(default=0, allow_inf_nan=False)
    duration_sec: float | None = Field(default=None, allow_inf_nan=False)
    session_id: str | None = Field(default=None, min_length=32, max_length=32)
    sequence: int | None = Field(default=None, ge=1, le=2**53 - 1)
    completed: bool = False

    @model_validator(mode="after")
    def validate_sequence(self) -> ProgressIn:
        if (self.session_id is None) != (self.sequence is None):
            raise ValueError("session_id and sequence must be provided together")
        if self.completed and self.session_id is None:
            raise ValueError("completed requires a playback session")
        return self


class PlaybackSessionOut(ProgressOut):
    session_id: str


class ContinueWatchingVisibilityIn(BaseModel):
    hidden: bool


class ProgressResetOut(BaseModel):
    undo_token: str = Field(min_length=32, max_length=32)
    progress: ProgressOut


class SettingsOut(BaseModel):
    scan_event_debounce_seconds: int
    jwt_expire_hours: int
    stream_sign_ttl_seconds: int
    log_level: str
    debug: bool
    task_concurrency: int = 3
    scrape_source: Literal["metatube", "stash"] = "metatube"
    scrape_source_priority: list[Literal["metatube", "stash"]] = []
    stash_base_url: str = ""
    stash_api_key_set: bool = False
    stash_scraper: str = ""
    stash_scraper_priority: list[str] = []
    stash_fallback: bool = True
    metatube_base_url: str
    metatube_token_set: bool
    metatube_provider: str = ""
    metatube_provider_priority: list[str] = []
    metatube_fallback: bool = True
    media_root: str
    auto_scrape: bool
    auto_translate: bool = True
    translate_provider: Literal["google", "bing", "deepl", "ai"] = "google"
    translate_google_proxy: bool = False
    translate_google_proxy_url: str = ""
    translate_deepl_api_key_set: bool = False
    translate_deepl_api_url: str = ""
    translate_deepl_free: bool = True
    translate_deepl_proxy: bool = False
    translate_deepl_proxy_url: str = ""
    translate_ai_api_url: str = "https://api.openai.com/v1/chat/completions"
    translate_ai_api_key_set: bool = False
    translate_ai_model: str = ""
    image_proxy_mode: Literal["site", "external"] = "site"
    image_external_proxy_url: str = ""
    image_site_base_url: str = ""
    scan_extensions: str
    cors_origins: str
    auth_enabled: bool = False
    movie_providers: list[str] = []
    movie_provider_labels: dict[str, str] = {}
    movie_providers_error: str | None = None
    movie_providers_from_cache: bool = False
    extra: dict[str, str] = {}


class SettingsUpdate(BaseModel):
    scan_event_debounce_seconds: int | None = Field(default=None, ge=0, le=60)
    jwt_expire_hours: int | None = Field(default=None, ge=1, le=8760)
    stream_sign_ttl_seconds: int | None = Field(default=None, ge=60, le=31536000)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] | None = None
    debug: bool | None = None
    cors_origins: str | None = Field(default=None, max_length=4096)
    task_concurrency: int | None = Field(default=None, ge=1, le=8)
    scrape_source: Literal["metatube", "stash"] | None = None
    scrape_source_priority: list[Literal["metatube", "stash"]] | None = Field(default=None, max_length=3)
    stash_base_url: str | None = None
    stash_api_key: str | None = None
    stash_scraper: str | None = None
    stash_scraper_priority: list[str] | None = None
    stash_fallback: bool | None = None
    metatube_base_url: str | None = None
    metatube_token: str | None = None
    metatube_provider: str | None = None
    metatube_provider_priority: list[str] | None = None
    metatube_fallback: bool | None = None
    auto_scrape: bool | None = None
    auto_translate: bool | None = None
    translate_provider: Literal["google", "bing", "deepl", "ai"] | None = None
    translate_google_proxy: bool | None = None
    translate_google_proxy_url: str | None = None
    translate_deepl_api_key: str | None = None
    translate_deepl_api_url: str | None = None
    translate_deepl_free: bool | None = None
    translate_deepl_proxy: bool | None = None
    translate_deepl_proxy_url: str | None = None
    translate_ai_api_url: str | None = None
    translate_ai_api_key: str | None = None
    translate_ai_model: str | None = None
    image_proxy_mode: Literal["site", "external"] | None = None
    image_external_proxy_url: str | None = None
    image_site_base_url: str | None = None
    scan_extensions: str | None = None
    extra: dict[str, str] | None = None

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "*":
            return None if value is None else "*"
        origins = []
        for entry in value.replace("\n", ",").split(","):
            origin = entry.strip().rstrip("/")
            if not origin:
                continue
            try:
                url = urlsplit(origin)
                port = url.port
                if (
                    url.scheme not in {"http", "https"} or not url.hostname
                    or url.username is not None or url.password is not None
                    or url.path or url.query or url.fragment or url.netloc.endswith(":")
                    or any(c.isspace() or c in "*\\?#%" for c in origin)
                ):
                    raise ValueError
                host = url.hostname.encode("idna").decode("ascii")
            except ValueError as exc:
                raise ValueError("跨域来源需要完整的 HTTP 或 HTTPS 源地址，不含路径、凭证或参数") from exc
            if ":" in host:
                host = f"[{host}]"
            if port is not None and port != (443 if url.scheme == "https" else 80):
                host += f":{port}"
            origins.append(f"{url.scheme}://{host}")
        if not origins:
            raise ValueError("请填写允许访问的来源，或单独填写 *")
        return ",".join(dict.fromkeys(origins))


class ScraperTestIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source: Literal["metatube", "stash"]
    query: str = Field(min_length=1, max_length=2048)
    provider: str | None = Field(default=None, max_length=256)


class ScraperTestOut(BaseModel):
    matched: bool
    source: Literal["metatube", "stash"]
    elapsed_ms: int
    result: dict[str, Any] | None = None


class RenameIn(BaseModel):
    new_filename: str = Field(min_length=1, max_length=512)


class ScanJobOut(BaseModel):
    job_id: str
    status: str
    library_id: int | None = None
    scanned: int = 0
    created: int = 0
    scraped: int = 0
    removed: int = 0
    errors: list[str] = []
    message: str | None = None


class TaskOut(ScanJobOut):
    running_items: int = 0
    prune_confirmation_count: int = 0
    kind: str

    media_id: int | None = None
    media_label: str | None = None
    library_name: str = ""
    parent_id: str | None = None
    phase: str = "queued"
    current: str | None = None
    total: int = 0
    processed: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    cancel_requested: bool = False
    retryable: bool = False
    resumable: bool = False
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class TaskItemOut(BaseModel):
    id: int
    phase: str
    label: str
    media_id: int | None = None
    status: str
    error: str | None = None


class HealthOut(BaseModel):
    status: str
    version: str = "dev"
    metatube: dict[str, Any] | None = None
    stash: dict[str, Any] | None = None
    scrape_source: Literal["metatube", "stash"] = "metatube"
    auth_enabled: bool = False
    watcher: dict[str, Any] | None = None


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    auth_enabled: bool = True


class AuthStatusOut(BaseModel):
    auth_enabled: bool
    authenticated: bool
