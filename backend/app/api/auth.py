from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.config import get_settings
from app.deps import optional_auth, require_auth
from app.schemas import AuthStatusOut, LoginIn, LoginOut
from app.services.auth import create_access_token, login_limiter, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_key(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    if host in {"127.0.0.1", "::1"}:
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
    return host


@router.get("/status", response_model=AuthStatusOut)
def auth_status(user: Annotated[dict | None, Depends(optional_auth)]) -> AuthStatusOut:
    settings = get_settings()
    return AuthStatusOut(
        auth_enabled=settings.auth_enabled,
        authenticated=bool(user) and not user.get("auth_disabled"),
    )


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, request: Request) -> LoginOut:
    settings = get_settings()
    if not settings.auth_enabled:
        # Dev mode: still return a token so clients can store one
        return LoginOut(access_token=create_access_token(), auth_enabled=False)
    client_ip = _client_key(request)
    wait_seconds = login_limiter.retry_after(client_ip)
    if wait_seconds > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"密码错误次数过多，请在 {wait_seconds} 秒后重试",
            headers={"Retry-After": str(wait_seconds)},
        )
    if not verify_password(body.password):
        login_limiter.record_failure(client_ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码错误")
    login_limiter.reset(client_ip)
    return LoginOut(access_token=create_access_token(), auth_enabled=True)


@router.get("/me")
def me(user: Annotated[dict, Depends(require_auth)]) -> dict:
    return {"user": user.get("sub", "admin"), "auth_enabled": get_settings().auth_enabled}
