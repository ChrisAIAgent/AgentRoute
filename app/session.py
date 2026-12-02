import hmac
import ipaddress
import json
import os
import secrets
import time
from collections import deque

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.config import READONLY_TOKENS_ENV
from app.errors import AppError
from app.services import readonly
from app.services.plan_collaboration import Collaboration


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
    readonly_scopes = readonly.configured_scopes(os.getenv(READONLY_TOKENS_ENV, ''))
    username = os.getenv("CHRISDISPATCH_AUTH_USER", "")
    password = os.getenv("CHRISDISPATCH_AUTH_PASSWORD", "")
    if bool(username) != bool(password):
        raise RuntimeError("Configure both ChrisDispatch login credentials")
    configured = os.getenv('CHRISDISPATCH_AUTH_ACCOUNTS', '')
    accounts = json.loads(configured) if configured else ({username: password} if username else {})
    if not isinstance(accounts, dict) or any(
        not name.strip() or len(name)>256 or not isinstance(secret, str)
        or not secret or len(secret)>1024 for name, secret in accounts.items()
    ) or (configured and not accounts):
        raise RuntimeError('CHRISDISPATCH_AUTH_ACCOUNTS must contain account names and passwords')
    app.state.plan_collaboration = Collaboration() if len(accounts)>1 else None
    secure = os.getenv("CHRISDISPATCH_AUTH_SECURE") == "1"
    if secure and not accounts:
        raise RuntimeError("ChrisDispatch HTTPS requires login credentials")

    sessions: dict[str, tuple[float,str]] = {}
    failures: dict[str, deque[float]] = {}
    blocked_until: dict[str, float] = {}
    lifetime = 8 * 60 * 60
    failure_window = 60
    lockout = 60
    max_failures = 5
    cookie = "__Host-chrisdispatch" if secure else "chrisdispatch_session"
    public_api = {"/api/health", "/api/session", "/api/session/login"}

    def account(request: Request) -> str | None:
        token = request.cookies.get(cookie, "")
        entry = sessions.get(token)
        return entry[1] if entry and entry[0] > time.monotonic() else None

    def authenticated(request: Request) -> bool:
        return not accounts or account(request) is not None

    @app.middleware("http")
    async def enforce_session(request: Request, call_next):
        path = request.url.path.rstrip("/")
        if path.startswith("/api/"):
            authorization = request.headers.get('Authorization', '')
            if authorization.lower().startswith('bearer '):
                scope = readonly.match_token(readonly_scopes, authorization[7:])
                if (not scope or request.method not in {'GET', 'HEAD', 'OPTIONS'}
                    or not await run_in_threadpool(readonly.allowed, request, path, scope)):
                    return JSONResponse({'code':'E_READONLY_SCOPE','message':'Read-only scope denied'}, status_code=403)
                request.state.readonly_scope = scope
                if request.method == 'OPTIONS':
                    return Response(status_code=204, headers={'Allow':'GET, HEAD, OPTIONS', 'Cache-Control':'no-store'})
                head = request.method == 'HEAD'
                if head:
                    request.scope['method'] = 'GET'
                try:
                    response = await call_next(request)
                    response.headers['Cache-Control'] = 'no-store'
                    if head:
                        # Consume the response so the request's read-only connection closes.
                        async for _ in response.body_iterator:
                            pass
                        return Response(status_code=response.status_code, headers=dict(response.headers))
                    return response
                finally:
                    if head:
                        request.scope['method'] = 'HEAD'
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
                    return JSONResponse({"message": "Request origin denied"}, status_code=403)
            if path not in public_api and not authenticated(request):
                return JSONResponse({"code": "E_AUTH_REQUIRED", "message": "Authentication required"}, status_code=401)
            request.state.account = account(request)
            if app.state.plan_collaboration and request.method not in {'GET','HEAD','OPTIONS'}:
                from app.api.plan_collaboration import global_write
                try:
                    pid = await run_in_threadpool(global_write, request, path)
                    if pid is not None:
                        actor = (request.state.account, secrets.token_urlsafe(24))
                        with app.state.plan_collaboration.reserve(pid, actor, {'*'}):
                            return await call_next(request)
                except AppError as exc:
                    return JSONResponse({'code':exc.code,'message':exc.message,'detail':exc.detail}, status_code=exc.status)
        return await call_next(request)

    @app.get("/api/session")
    async def session(request: Request):
        return JSONResponse({"authenticated": authenticated(request), "enabled": bool(accounts)},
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
        secret = accounts.get(credentials.username)
        valid_password = hmac.compare_digest(credentials.password.encode(), (secret or '').encode())
        if secret is None or not valid_password:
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
        for token, (expires, _) in list(sessions.items()):
            if expires <= now:
                del sessions[token]
        sessions.pop(request.cookies.get(cookie, ""), None)
        if len(sessions) >= 256:
            sessions.pop(next(iter(sessions)))
        token = secrets.token_urlsafe(32)
        sessions[token] = (now + lifetime, credentials.username)
        response = JSONResponse({"authenticated": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(cookie, token, max_age=lifetime, httponly=True, secure=secure, samesite="lax")
        return response

    @app.post("/api/session/logout")
    async def logout(request: Request):
        sessions.pop(request.cookies.get(cookie, ""), None)
        response = JSONResponse({"authenticated": False}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(cookie, httponly=True, secure=secure, samesite="lax")
        return response
