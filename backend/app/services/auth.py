from __future__ import annotations

import hashlib
import hmac
import math
import secrets
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from threading import Lock
from urllib.parse import urlencode

import jwt

from app.config import get_settings


def verify_password(password: str) -> bool:
    settings = get_settings()
    expected = settings.admin_password
    if not expected:
        return False
    return secrets.compare_digest(password, expected)


def create_access_token() -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "admin",
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_expire_hours),
    }
    return jwt.encode(payload, settings.resolved_jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    settings = get_settings()
    return jwt.decode(token, settings.resolved_jwt_secret, algorithms=["HS256"])


def _signing_key() -> bytes:
    return get_settings().resolved_jwt_secret.encode("utf-8")


def sign_stream_params(
    media_id: int,
    *,
    sub_file: str = "",
    ttl_seconds: int | None = None,
) -> tuple[int, str]:
    """Generate (exp, sig) for a 24h-default signed stream or subtitle URL."""
    ttl = ttl_seconds if ttl_seconds is not None else max(60, get_settings().stream_sign_ttl_seconds)
    exp = int(time.time()) + int(ttl)
    msg = f"stream:{media_id}:{sub_file}:{exp}".encode("utf-8")
    sig = hmac.new(_signing_key(), msg, hashlib.sha256).hexdigest()[:32]
    return exp, sig


def append_stream_signature(
    base_url: str,
    media_id: int,
    *,
    sub_file: str = "",
    ttl_seconds: int | None = None,
) -> str:
    """Append ?exp=...&sig=... (or &exp=...&sig=...) when auth is enabled."""
    if not get_settings().auth_enabled:
        return base_url
    exp, sig = sign_stream_params(media_id, sub_file=sub_file, ttl_seconds=ttl_seconds)
    sep = "&" if "?" in base_url else "?"
    return f"{base_url}{sep}{urlencode({'exp': exp, 'sig': sig})}"


def verify_stream_signature(
    media_id: int,
    exp: int | None,
    sig: str | None,
    *,
    sub_file: str = "",
) -> bool:
    if exp is None or not sig:
        return False
    if int(exp) < int(time.time()):
        return False
    msg = f"stream:{media_id}:{sub_file}:{int(exp)}".encode("utf-8")
    expected = hmac.new(_signing_key(), msg, hashlib.sha256).hexdigest()[:32]
    return secrets.compare_digest(sig, expected)


def sign_image_url(url: str) -> str:
    """Deterministic HMAC for /api/images/proxy so URLs remain HTTP-cacheable."""
    msg = f"imgproxy:{url}".encode("utf-8")
    return hmac.new(_signing_key(), msg, hashlib.sha256).hexdigest()[:32]


def verify_image_signature(url: str, sig: str | None) -> bool:
    if not sig or not url:
        return False
    return secrets.compare_digest(sig, sign_image_url(url))


class LoginRateLimiter:
    """Sliding-window brute-force limiter keyed by client IP."""

    def __init__(self, max_failures: int = 5, window_seconds: float = 300.0):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._lock = Lock()
        self._failures: dict[str, deque[float]] = {}

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._failures.get(key)
        if not q:
            return deque()
        cutoff = now - self.window_seconds
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            self._failures.pop(key, None)
        return q

    def retry_after(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            if len(q) < self.max_failures:
                return 0
            wait_sec = (q[0] + self.window_seconds) - now
            return max(1, math.ceil(wait_sec))

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            q.append(now)
            self._failures[key] = q
            if len(self._failures) > 4096:
                oldest_key = next(iter(self._failures))
                self._failures.pop(oldest_key, None)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._failures.clear()


login_limiter = LoginRateLimiter()
