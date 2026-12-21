"""Login, sessions and the current-user dependency.

Users live in SQLite (see db.py) with a role: `admin` or `user`. The first
admin is created from PANEL_USER / PANEL_PASSWORD (or PANEL_PASSWORD_FILE).
A successful login sets an HttpOnly cookie with an HMAC-signed session token.
API clients authenticate with a personal token (tokens.py) or the legacy
API_KEY; every request resolves to a Principal.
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
from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from server import db

PANEL_USER = os.environ.get("PANEL_USER", "admin")
PANEL_PASSWORD = os.environ.get("PANEL_PASSWORD", "")
if not PANEL_PASSWORD and os.environ.get("PANEL_PASSWORD_FILE"):
    try:
        with open(os.environ["PANEL_PASSWORD_FILE"], encoding="utf-8") as f:
            PANEL_PASSWORD = f.read().strip()
    except OSError:
        pass
API_KEY = os.environ.get("API_KEY", "")
SESSION_HOURS = float(os.environ.get("SESSION_HOURS", "12"))
COOKIE = "navoiy_session"


def _secret() -> bytes:
    if os.environ.get("SESSION_SECRET"):
        return os.environ["SESSION_SECRET"].encode()
    path = db.DB_FILE.parent / "session-secret"
    try:
        return path.read_bytes()
    except OSError:
        value = secrets.token_bytes(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
        os.chmod(path, 0o600)
        return value


_SECRET: bytes | None = None

MAX_FAILS = 5
FAIL_WINDOW = 15 * 60
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()


@dataclass
class Principal:
    id: int | None
    username: str
    role: str
    via: str  # session | token | apikey
    token_name: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def init() -> None:
    global _SECRET
    db.conn()
    db.ensure_admin(PANEL_USER, PANEL_PASSWORD)
    _SECRET = _secret()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(user_id: int) -> str:
    body = _b64(json.dumps({"i": user_id, "exp": int(time.time() + SESSION_HOURS * 3600)}).encode())
    sig = _b64(hmac.new(_SECRET or b"", body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(token: str) -> int | None:
    try:
        body, sig = token.split(".", 1)
        expected = _b64(hmac.new(_SECRET or b"", body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_unb64(body))
        if data["exp"] < time.time():
            return None
        return int(data["i"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return request.headers.get("x-real-ip") or fwd or (request.client.host if request.client else "?")


def _session_principal(request: Request) -> Principal | None:
    raw = request.cookies.get(COOKIE)
    uid = read_token(raw) if raw else None
    if uid is None:
        return None
    user = db.q1("SELECT id, username, role, active FROM users WHERE id = ?", (uid,))
    if not user or not user["active"]:
        return None
    return Principal(user["id"], user["username"], user["role"], "session")


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.headers.get("x-api-key") or None


def principal(request: Request) -> Principal | None:
    from server import tokens  # circular import: tokens uses Principal

    token = _bearer(request)
    if token:
        if API_KEY and hmac.compare_digest(token, API_KEY):
            return Principal(None, "api-key", "user", "apikey", "API_KEY")
        p = tokens.check(token)
        if p:
            return p
    return _session_principal(request)


def require_user(request: Request) -> Principal:
    p = principal(request)
    if p is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    request.state.principal = p
    return p


def require_session(request: Request) -> Principal:
    p = _session_principal(request)
    if p is None:
        raise HTTPException(status_code=401, detail="not logged in")
    return p


def require_admin(request: Request) -> Principal:
    p = require_session(request)
    if not p.is_admin:
        raise HTTPException(status_code=403, detail="admin only")
    return p


# ---------------------------------------------------------------- routes

router = APIRouter(prefix="/api")


def _too_many(ip: str) -> bool:
    now = time.time()
    with _fails_lock:
        recent = [t for t in _fails.get(ip, []) if now - t < FAIL_WINDOW]
        _fails[ip] = recent
        return len(recent) >= MAX_FAILS


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response):
    ip = client_ip(request)
    if _too_many(ip):
        raise HTTPException(status_code=429, detail="too many attempts, try again in 15 minutes")
    user = db.q1("SELECT * FROM users WHERE username = ?", (body.username.strip(),))
    if not user or not user["active"] or not db.verify_password(body.password, user["password"]):
        with _fails_lock:
            _fails.setdefault(ip, []).append(time.time())
        db.audit(body.username.strip()[:60], "login_failed", "", ip)
        raise HTTPException(status_code=401, detail="wrong username or password")
    db.ex("UPDATE users SET last_login = ? WHERE id = ?", (time.time(), user["id"]))
    db.audit(user["username"], "login", "", ip)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(
        COOKIE, make_token(user["id"]), max_age=int(SESSION_HOURS * 3600),
        httponly=True, samesite="strict", secure=secure, path="/",
    )
    return {"user": user["username"], "role": user["role"]}


@router.post("/logout")
def logout(request: Request, response: Response):
    p = _session_principal(request)
    if p:
        db.audit(p.username, "logout", "", client_ip(request))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(p: Principal = Depends(require_session)):
    return {"user": p.username, "role": p.role, "id": p.id}


class PasswordChange(BaseModel):
    current: str
    new: str


@router.post("/me/password")
def change_password(body: PasswordChange, request: Request, p: Principal = Depends(require_session)):
    user = db.q1("SELECT password FROM users WHERE id = ?", (p.id,))
    if not user or not db.verify_password(body.current, user["password"]):
        raise HTTPException(status_code=400, detail="current password is wrong")
    if len(body.new) < 8:
        raise HTTPException(status_code=400, detail="password must be at least 8 characters")
    db.ex("UPDATE users SET password = ? WHERE id = ?", (db.hash_password(body.new), p.id))
    db.audit(p.username, "password_changed", "", client_ip(request))
    return {"ok": True}
