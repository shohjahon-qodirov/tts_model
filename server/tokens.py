"""Personal API tokens.

Tokens look like `nvt_<random>` and belong to a user. Only their SHA-256 hash
is stored, so a token is shown once, when created. Clients send it as
`Authorization: Bearer <token>` or `x-api-key: <token>`; requests made with it
are logged under the token's owner.
"""
from __future__ import annotations

import hashlib
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server import db
from server.auth import Principal, client_ip, require_session

_last_write: dict[str, float] = {}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def check(token: str) -> Principal | None:
    row = db.q1(
        "SELECT t.id, t.name, u.id AS uid, u.username, u.role, u.active FROM tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.hash = ?",
        (_hash(token),),
    )
    if not row or not row["active"]:
        return None
    now = time.time()
    db.ex("UPDATE tokens SET uses = uses + 1, last_used = ? WHERE id = ?", (now, row["id"]))
    return Principal(row["uid"], row["username"], row["role"], "token", row["name"])


router = APIRouter(prefix="/api/tokens")


class CreateToken(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


@router.get("")
def list_tokens(p: Principal = Depends(require_session)):
    sql = (
        "SELECT t.id, t.name, t.prefix, t.created, t.last_used, t.uses, u.username AS owner "
        "FROM tokens t JOIN users u ON u.id = t.user_id "
    )
    if p.is_admin:
        return db.q(sql + "ORDER BY t.created DESC")
    return db.q(sql + "WHERE t.user_id = ? ORDER BY t.created DESC", (p.id,))


@router.post("")
def create_token(body: CreateToken, request: Request, p: Principal = Depends(require_session)):
    token = "nvt_" + secrets.token_urlsafe(30)
    entry = {"id": secrets.token_hex(6), "name": body.name.strip(), "prefix": token[:10], "created": time.time()}
    db.ex(
        "INSERT INTO tokens (id, user_id, name, prefix, hash, created) VALUES (?, ?, ?, ?, ?, ?)",
        (entry["id"], p.id, entry["name"], entry["prefix"], _hash(token), entry["created"]),
    )
    db.audit(p.username, "token_created", entry["name"], client_ip(request))
    return entry | {"last_used": None, "uses": 0, "owner": p.username, "token": token}


@router.delete("/{token_id}")
def delete_token(token_id: str, request: Request, p: Principal = Depends(require_session)):
    row = db.q1("SELECT t.name, t.user_id, u.username FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.id = ?", (token_id,))
    if not row or (row["user_id"] != p.id and not p.is_admin):
        raise HTTPException(status_code=404, detail="token not found")
    db.ex("DELETE FROM tokens WHERE id = ?", (token_id,))
    db.audit(p.username, "token_deleted", f"{row['name']} ({row['username']})", client_ip(request))
    return {"ok": True}
