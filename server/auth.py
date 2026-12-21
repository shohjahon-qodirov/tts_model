"""Username/password login for the web panel.

One account, set with PANEL_USER / PANEL_PASSWORD. A successful login sets an
HttpOnly cookie holding an HMAC-signed session token. Failed logins are
limited per client IP.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

PANEL_USER = os.environ.get("PANEL_USER", "admin")
PANEL_PASSWORD = os.environ.get("PANEL_PASSWORD", "")
if not PANEL_PASSWORD and os.environ.get("PANEL_PASSWORD_FILE"):
    try:
        with open(os.environ["PANEL_PASSWORD_FILE"], encoding="utf-8") as f:
            PANEL_PASSWORD = f.read().strip()
    except OSError:
        pass
SESSION_HOURS = float(os.environ.get("SESSION_HOURS", "12"))
COOKIE = "navoiy_session"
# Stable across restarts when SESSION_SECRET is set, or derived from the other secrets.
if os.environ.get("SESSION_SECRET"):
    _SECRET = os.environ["SESSION_SECRET"].encode()
elif PANEL_PASSWORD:
    _SECRET = hashlib.sha256(("navoiy|" + PANEL_PASSWORD + "|" + os.environ.get("API_KEY", "")).encode()).digest()
else:
    _SECRET = secrets.token_bytes(32)

MAX_FAILS = 5
FAIL_WINDOW = 15 * 60
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()

router = APIRouter(prefix="/api")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(user: str) -> str:
    body = _b64(json.dumps({"u": user, "exp": int(time.time() + SESSION_HOURS * 3600)}).encode())
    sig = _b64(hmac.new(_SECRET, body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(token: str) -> str | None:
    try:
        body, sig = token.split(".", 1)
        expected = _b64(hmac.new(_SECRET, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_unb64(body))
        if data["exp"] < time.time():
            return None
        return data["u"]
    except (ValueError, KeyError, json.JSONDecodeError):
        return None


def session_user(request: Request) -> str | None:
    token = request.cookies.get(COOKIE)
    return read_token(token) if token else None


def _client_ip(request: Request) -> str:
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def _too_many(ip: str) -> bool:
    now = time.time()
    with _fails_lock:
        recent = [t for t in _fails.get(ip, []) if now - t < FAIL_WINDOW]
        _fails[ip] = recent
        return len(recent) >= MAX_FAILS


def _record_fail(ip: str) -> None:
    with _fails_lock:
        _fails.setdefault(ip, []).append(time.time())


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response):
    if not PANEL_PASSWORD:
        raise HTTPException(status_code=503, detail="panel login is not configured (PANEL_PASSWORD)")
    ip = _client_ip(request)
    if _too_many(ip):
        raise HTTPException(status_code=429, detail="too many attempts, try again in 15 minutes")
    ok_user = hmac.compare_digest(body.username.encode(), PANEL_USER.encode())
    ok_pass = hmac.compare_digest(body.password.encode(), PANEL_PASSWORD.encode())
    if not (ok_user and ok_pass):
        _record_fail(ip)
        raise HTTPException(status_code=401, detail="wrong username or password")
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(
        COOKIE, make_token(PANEL_USER), max_age=int(SESSION_HOURS * 3600),
        httponly=True, samesite="strict", secure=secure, path="/",
    )
    return {"user": PANEL_USER}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    user = session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="not logged in")
    return {"user": user}
