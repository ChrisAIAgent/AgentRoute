import hmac
import ipaddress
import os
import secrets
import time
from collections import deque

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class Credentials(BaseModel):
    username: str = Field(max_length=256)
    password: str = Field(max_length=1024, repr=False)


def _source_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    if forwarded:
        try:
            trusted = ipaddress.ip_address(peer).is_private or ipaddress.ip_address(peer).is_loopback
        except ValueError:
            trusted = False
        if trusted:
            return forwarded
    return peer or "unknown"


def install_sessions(app: FastAPI) -> None:
    username = os.getenv("CHRISDISPATCH_AUTH_USER", "")
    password = os.getenv("CHRISDISPATCH_AUTH_PASSWORD", "")
    if bool(username) != bool(password):
        raise RuntimeError("Configure both ChrisDispatch login credentials")
    secure = os.getenv("CHRISDISPATCH_AUTH_SECURE") == "1"
    if secure and not username:
        raise RuntimeError("ChrisDispatch HTTPS requires login credentials")

    sessions: dict[str, float] = {}
    failures: dict[str, deque[float]] = {}
    blocked_until: dict[str, float] = {}
    lifetime = 8 * 60 * 60
    failure_window = 60
    lockout = 60
    max_failures = 5
    cookie = "__Host-chrisdispatch" if secure else "chrisdispatch_session"
    public_api = {"/api/health", "/api/session", "/api/session/login"}

    def authenticated(request: Request) -> bool:
        token = request.cookies.get(cookie, "")
        return not username or sessions.get(token, 0) > time.monotonic()

    @app.middleware("http")
    async def enforce_session(request: Request, call_next):
        path = request.url.path.rstrip("/")
        if path.startswith("/api/"):
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
                    return JSONResponse({"message": "Request origin denied"}, status_code=403)
            if path not in public_api and not authenticated(request):
                return JSONResponse({"code": "E_AUTH_REQUIRED", "message": "Authentication required"}, status_code=401)
        return await call_next(request)

    @app.get("/api/session")
    async def session(request: Request):
        return JSONResponse({"authenticated": authenticated(request), "enabled": bool(username)},
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/session/login")
    async def login(request: Request, credentials: Credentials):
        now = time.monotonic()
        ip = _source_ip(request)
        for key, expires in list(blocked_until.items()):
            if expires <= now:
                blocked_until.pop(key, None)
                failures.pop(key, None)
        if blocked_until.get(ip, 0) > now:
            retry = max(1, int(blocked_until[ip] - now + 0.999))
            return JSONResponse({"code": "E_RATE_LIMITED", "message": "Too many failed login attempts"}, status_code=429,
                                headers={"Retry-After": str(retry), "Cache-Control": "no-store"})
        valid_user = hmac.compare_digest(credentials.username.encode(), username.encode())
        valid_password = hmac.compare_digest(credentials.password.encode(), password.encode())
        if not username or not (valid_user and valid_password):
            recent = failures.setdefault(ip, deque())
            recent.append(now)
            while recent and recent[0] <= now - failure_window:
                recent.popleft()
            if len(recent) >= max_failures:
                blocked_until[ip] = now + lockout
                failures.pop(ip, None)
            return JSONResponse({"message": "Invalid credentials"}, status_code=401)
        failures.pop(ip, None)
        blocked_until.pop(ip, None)
        for token, expires in list(sessions.items()):
            if expires <= now:
                del sessions[token]
        sessions.pop(request.cookies.get(cookie, ""), None)
        if len(sessions) >= 256:
            sessions.pop(next(iter(sessions)))
        token = secrets.token_urlsafe(32)
        sessions[token] = now + lifetime
        response = JSONResponse({"authenticated": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(cookie, token, max_age=lifetime, httponly=True, secure=secure, samesite="lax")
        return response

    @app.post("/api/session/logout")
    async def logout(request: Request):
        sessions.pop(request.cookies.get(cookie, ""), None)
        response = JSONResponse({"authenticated": False}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(cookie, httponly=True, secure=secure, samesite="lax")
        return response
