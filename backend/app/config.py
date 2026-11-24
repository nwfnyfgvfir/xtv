from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root: backend/app/config.py -> parents[2] = repo root
ROOT_DIR = Path(__file__).resolve().parents[2]


@lru_cache
def _detect_git_version() -> str:
    """Nearest git tag for local dev; empty when git is unavailable (e.g. container)."""
    try:
        out = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(ROOT_DIR / 'data' / 'app.db').as_posix()}"
    media_root: str = str(ROOT_DIR / "media")
    metatube_base_url: str = "https://openai-proxy.caowxj.eu.org"
    metatube_token: str = ""
    metatube_provider: str = ""  # empty = auto
    metatube_provider_priority: str = ""  # JSON array string e.g. '["JavBus","FANZA"]'
    metatube_fallback: bool = True
    scrape_source: str = "metatube"  # metatube | stash
    scrape_source_priority: str = ""  # JSON array; empty uses scrape_source only
    stash_base_url: str = ""
    stash_api_key: str = ""
    stash_scraper: str = ""  # empty = auto
    stash_scraper_priority: str = ""  # JSON array of scraper IDs
    stash_fallback: bool = True
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    host: str = "0.0.0.0"
    port: int = 8000
    scan_extensions: str = "mp4,mkv,avi,wmv,m2ts,mov,strm"
    auto_scrape: bool = True
    task_concurrency: int = 3
    scan_event_debounce_seconds: int = 15
    auto_translate: bool = True
    translate_provider: str = "google"  # google | bing | deepl | ai
    # Google gtx only: optional HTTP(S)/SOCKS proxy; toggle off → direct
    translate_google_proxy: bool = False
    translate_google_proxy_url: str = ""  # e.g. http://127.0.0.1:7890
    # DeepL API (requires key from deepl.com/pro-api)
    translate_deepl_api_key: str = ""
    translate_deepl_api_url: str = ""  # empty = auto (free/pro by key)
    translate_deepl_free: bool = True  # api-free.deepl.com vs api.deepl.com
    translate_deepl_proxy: bool = False
    translate_deepl_proxy_url: str = ""
    # OpenAI-compatible Chat Completions API; key may be empty for local services.
    translate_ai_api_url: str = "https://api.openai.com/v1/chat/completions"
    translate_ai_api_key: str = ""
    translate_ai_model: str = ""
    image_proxy_mode: str = "site"  # site | external (shared remote template)
    image_external_proxy_url: str = ""  # {url}, optional {provider}, {id}, {quality}
    image_site_base_url: str = ""  # browser-facing base for TV image resources
    log_level: str = "INFO"
    debug: bool = False
    app_version: str = ""  # injected via APP_VERSION (Docker/CI); empty → auto-detect
    admin_password: str = ""
    jwt_secret: str = "tv-dev-secret-change-me"
    jwt_expire_hours: int = 72
    stream_sign_ttl_seconds: int = 86400
    auth_required: bool = True  # if admin_password empty, auth is effectively off

    @field_validator('image_site_base_url')
    @classmethod
    def validate_image_site_base_url(cls, value: str) -> str:
        from app.services.images import normalize_site_image_base_url

        return normalize_site_image_base_url(value)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def media_root_path(self) -> Path:
        p = Path(self.media_root)
        if not p.is_absolute():
            p = ROOT_DIR / p
        return p.resolve()

    @property
    def resolved_database_url(self) -> str:
        url = self.database_url
        if url.startswith("sqlite:///./") or url.startswith("sqlite://./"):
            rel = url.split("sqlite:///", 1)[-1].lstrip("./")
            return f"sqlite:///{(ROOT_DIR / rel).as_posix()}"
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
            raw = url[len("sqlite:///") :]
            p = Path(raw)
            if not p.is_absolute():
                return f"sqlite:///{(ROOT_DIR / p).as_posix()}"
        return url

    @property
    def data_dir_path(self) -> Path:
        """Directory holding app.db (Docker: /data); fallback ROOT_DIR/data."""
        url = self.resolved_database_url
        if url.startswith("sqlite:///"):
            raw = url[len("sqlite:///") :]
            # sqlite:////data/app.db → absolute /data/app.db
            if url.startswith("sqlite:////"):
                raw = "/" + url[len("sqlite:////") :]
            p = Path(raw)
            if not p.is_absolute():
                p = ROOT_DIR / p
            try:
                return p.resolve().parent
            except OSError:
                return p.parent
        return (ROOT_DIR / "data").resolve()

    @property
    def extension_set(self) -> set[str]:
        return {e.strip().lower().lstrip(".") for e in self.scan_extensions.split(",") if e.strip()} - {"ts"}

    @property
    def auth_enabled(self) -> bool:
        return bool(self.admin_password.strip()) and self.auth_required

    @property
    def resolved_jwt_secret(self) -> str:
        """Return explicit JWT_SECRET or persist a strong random secret in data_dir."""
        raw = (self.jwt_secret or "").strip()
        if raw and raw not in _PLACEHOLDER_JWT_SECRETS:
            return raw
        return _load_or_create_persisted_secret(self.data_dir_path)

    @property
    def version(self) -> str:
        """Resolved app version: APP_VERSION env → nearest git tag → 'dev'."""
        return self.app_version.strip() or _detect_git_version() or "dev"


_PLACEHOLDER_JWT_SECRETS = frozenset({
    "tv-dev-secret-change-me",
    "change-me-to-a-long-random-string",
})
_PERSISTED_SECRETS: dict[Path, str] = {}


def _load_or_create_persisted_secret(data_dir: Path) -> str:
    import os
    import secrets

    cached = _PERSISTED_SECRETS.get(data_dir)
    if cached:
        return cached
    secret_file = data_dir / ".jwt_secret"
    try:
        if secret_file.is_file():
            existing = secret_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                _PERSISTED_SECRETS[data_dir] = existing
                return existing
        data_dir.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_urlsafe(32)
        tmp = secret_file.with_suffix(".tmp")
        tmp.write_text(generated, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(secret_file)
        _PERSISTED_SECRETS[data_dir] = generated
        return generated
    except OSError:
        fallback = _PERSISTED_SECRETS.setdefault(data_dir, secrets.token_urlsafe(32))
        return fallback


@lru_cache
def get_settings() -> Settings:
    return Settings()
