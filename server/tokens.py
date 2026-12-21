"""API tokens managed from the web panel.

Tokens look like `nvt_<random>`. Only their SHA-256 hash is stored (in
TOKENS_FILE, default /data/tokens.json), so a token is shown once, when created.
Clients send it as `Authorization: Bearer <token>` or `x-api-key: <token>`.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server import auth

TOKENS_FILE = Path(os.environ.get("TOKENS_FILE", Path(os.environ.get("DATA_DIR", "/data")) / "tokens.json"))
_lock = threading.Lock()
_tokens: list[dict] | None = None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _load() -> list[dict]:
    global _tokens
    if _tokens is None:
        try:
            _tokens = json.loads(TOKENS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _tokens = []
    return _tokens


def _save() -> None:
    TOKENS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKENS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_tokens, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(TOKENS_FILE)


def token_from_request(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.headers.get("x-api-key") or None


def check(token: str) -> bool:
    """True if `token` is an active panel token; records its last use."""
    digest = _hash(token)
    with _lock:
        for t in _load():
            if secrets.compare_digest(t["hash"], digest):
                now = time.time()
                if now - (t.get("last_used") or 0) > 60:  # write at most once a minute
                    t["last_used"] = now
                    t["uses"] = t.get("uses", 0) + 1
                    _save()
                else:
                    t["uses"] = t.get("uses", 0) + 1
                return True
    return False


def _require_session(request: Request) -> str:
    user = auth.session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="not logged in")
    return user


router = APIRouter(prefix="/api/tokens", dependencies=[Depends(_require_session)])


def _public(t: dict) -> dict:
    return {k: t.get(k) for k in ("id", "name", "prefix", "created", "last_used", "uses")}


class CreateToken(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


@router.get("")
def list_tokens():
    with _lock:
        return [_public(t) for t in reversed(_load())]


@router.post("")
def create_token(body: CreateToken):
    token = "nvt_" + secrets.token_urlsafe(30)
    entry = {
        "id": secrets.token_hex(6), "name": body.name.strip(), "prefix": token[:10],
        "hash": _hash(token), "created": time.time(), "last_used": None, "uses": 0,
    }
    with _lock:
        _load().append(entry)
        _save()
    return _public(entry) | {"token": token}


@router.delete("/{token_id}")
def delete_token(token_id: str):
    with _lock:
        items = _load()
        kept = [t for t in items if t["id"] != token_id]
        if len(kept) == len(items):
            raise HTTPException(status_code=404, detail="token not found")
        items[:] = kept
        _save()
    return {"ok": True}
