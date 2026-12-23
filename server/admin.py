"""Users (admin), request/audit logs and statistics."""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server import db
from server.auth import Principal, client_ip, require_admin, require_session

router = APIRouter(prefix="/api")

# ---------------------------------------------------------------- users


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.\-]+$")
    password: str = Field(..., min_length=8, max_length=200)
    role: Literal["admin", "user"] = "user"


class UserUpdate(BaseModel):
    role: Literal["admin", "user"] | None = None
    active: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=200)


@router.get("/users")
def list_users(_: Principal = Depends(require_admin)):
    return db.q(
        "SELECT u.id, u.username, u.role, u.active, u.created, u.last_login, "
        "(SELECT COUNT(*) FROM requests r WHERE r.user_id = u.id) AS requests, "
        "(SELECT COALESCE(SUM(audio_seconds), 0) FROM requests r WHERE r.user_id = u.id AND r.status = 'ok') AS audio_seconds, "
        "(SELECT COUNT(*) FROM tokens t WHERE t.user_id = u.id) AS tokens "
        "FROM users u ORDER BY u.created"
    )


@router.post("/users")
def create_user(body: UserCreate, request: Request, p: Principal = Depends(require_admin)):
    if db.q1("SELECT id FROM users WHERE username = ?", (body.username,)):
        raise HTTPException(status_code=409, detail="username already exists")
    uid = db.ex(
        "INSERT INTO users (username, password, role, created) VALUES (?, ?, ?, ?)",
        (body.username, db.hash_password(body.password), body.role, time.time()),
    )
    db.audit(p.username, "user_created", f"{body.username} ({body.role})", client_ip(request))
    return {"id": uid}


def _admins_left_without(uid: int) -> int:
    row = db.q1("SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND active = 1 AND id != ?", (uid,))
    return row["n"] if row else 0


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserUpdate, request: Request, p: Principal = Depends(require_admin)):
    user = db.q1("SELECT * FROM users WHERE id = ?", (uid,))
    if not user:
        raise HTTPException(status_code=404, detail="user not found")
    losing_admin = (body.role == "user" or body.active is False) and user["role"] == "admin"
    if losing_admin and _admins_left_without(uid) == 0:
        raise HTTPException(status_code=400, detail="at least one active admin must remain")
    changes = []
    if body.role is not None and body.role != user["role"]:
        db.ex("UPDATE users SET role = ? WHERE id = ?", (body.role, uid))
        changes.append(f"role={body.role}")
    if body.active is not None and int(body.active) != user["active"]:
        db.ex("UPDATE users SET active = ? WHERE id = ?", (int(body.active), uid))
        changes.append("active" if body.active else "disabled")
    if body.password:
        db.ex("UPDATE users SET password = ? WHERE id = ?", (db.hash_password(body.password), uid))
        changes.append("password reset")
    if changes:
        db.audit(p.username, "user_updated", f"{user['username']}: {', '.join(changes)}", client_ip(request))
    return {"ok": True}


@router.delete("/users/{uid}")
def delete_user(uid: int, request: Request, p: Principal = Depends(require_admin)):
    user = db.q1("SELECT * FROM users WHERE id = ?", (uid,))
    if not user:
        raise HTTPException(status_code=404, detail="user not found")
    if uid == p.id:
        raise HTTPException(status_code=400, detail="you cannot delete yourself")
    if user["role"] == "admin" and _admins_left_without(uid) == 0:
        raise HTTPException(status_code=400, detail="at least one active admin must remain")
    db.ex("DELETE FROM users WHERE id = ?", (uid,))
    db.audit(p.username, "user_deleted", user["username"], client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------- logs


@router.get("/logs/requests")
def request_log(
    user: str | None = None,
    status: str | None = None,
    source: str | None = None,
    q: str | None = None,
    before: int | None = None,
    limit: int = 50,
    p: Principal = Depends(require_session),
):
    where, args = [], []
    if not p.is_admin:
        where.append("user_id = ?")
        args.append(p.id)
    elif user:
        where.append("username = ?")
        args.append(user)
    if status in ("ok", "error"):
        where.append("status = ?")
        args.append(status)
    if source in ("panel", "api"):
        where.append("source = ?")
        args.append(source)
    if q:
        where.append("text LIKE ?")
        args.append(f"%{q}%")
    if before:
        where.append("id < ?")
        args.append(before)
    sql = "SELECT * FROM requests" + (" WHERE " + " AND ".join(where) if where else "")
    rows = db.q(sql + " ORDER BY id DESC LIMIT ?", (*args, min(max(limit, 1), 200)))
    return {"items": rows, "next": rows[-1]["id"] if len(rows) == limit else None}


@router.get("/logs/audit")
def audit_log(before: int | None = None, limit: int = 50, action: str | None = None, _: Principal = Depends(require_admin)):
    where, args = [], []
    if before:
        where.append("id < ?")
        args.append(before)
    if action:
        where.append("action = ?")
        args.append(action)
    sql = "SELECT * FROM audit" + (" WHERE " + " AND ".join(where) if where else "")
    rows = db.q(sql + " ORDER BY id DESC LIMIT ?", (*args, min(max(limit, 1), 200)))
    return {"items": rows, "next": rows[-1]["id"] if len(rows) == limit else None}


# ---------------------------------------------------------------- stats


@router.get("/stats")
def stats(days: int = 14, user: str | None = None, p: Principal = Depends(require_session)):
    days = min(max(days, 1), 90)
    since = time.time() - days * 86400
    where, args = ["ts >= ?"], [since]
    if not p.is_admin:
        where.append("user_id = ?")
        args.append(p.id)
    elif user:
        where.append("username = ?")
        args.append(user)
    w = " WHERE " + " AND ".join(where)
    totals = db.q1(
        "SELECT COUNT(*) AS requests, "
        "COALESCE(SUM(chars), 0) AS chars, "
        "COALESCE(SUM(CASE WHEN status='ok' THEN audio_seconds END), 0) AS audio_seconds, "
        "COALESCE(SUM(cached), 0) AS cached, "
        "COALESCE(SUM(CASE WHEN status='error' THEN 1 ELSE 0 END), 0) AS errors, "
        "AVG(CASE WHEN status='ok' AND cached=0 THEN synth_seconds END) AS avg_synth, "
        "AVG(CASE WHEN status='ok' AND cached=0 AND audio_seconds > 0 THEN synth_seconds / audio_seconds END) AS avg_rtf, "
        "COUNT(DISTINCT username) AS users "
        "FROM requests" + w,
        tuple(args),
    )
    # Local day buckets in Asia/Tashkent (UTC+5, no DST).
    daily = db.q(
        "SELECT date(ts + 5*3600, 'unixepoch') AS day, COUNT(*) AS requests, "
        "COALESCE(SUM(CASE WHEN status='ok' THEN audio_seconds END), 0) AS audio_seconds, "
        "COALESCE(SUM(CASE WHEN status='error' THEN 1 ELSE 0 END), 0) AS errors "
        "FROM requests" + w + " GROUP BY day ORDER BY day",
        tuple(args),
    )
    by_emotion = db.q(
        "SELECT emotion, COUNT(*) AS requests FROM requests" + w + " GROUP BY emotion ORDER BY requests DESC",
        tuple(args),
    )
    by_source = db.q("SELECT source, COUNT(*) AS requests FROM requests" + w + " GROUP BY source", tuple(args))
    by_user = (
        db.q(
            "SELECT username, COUNT(*) AS requests, COALESCE(SUM(chars), 0) AS chars, "
            "COALESCE(SUM(CASE WHEN status='ok' THEN audio_seconds END), 0) AS audio_seconds, "
            "COALESCE(SUM(CASE WHEN status='error' THEN 1 ELSE 0 END), 0) AS errors, MAX(ts) AS last "
            "FROM requests" + w + " GROUP BY username ORDER BY requests DESC LIMIT 20",
            tuple(args),
        )
        if p.is_admin
        else []
    )
    return {
        "days": days,
        "scope": "all" if p.is_admin and not user else (user or p.username),
        "totals": totals,
        "daily": daily,
        "by_emotion": by_emotion,
        "by_source": by_source,
        "by_user": by_user,
    }


# --------------------------------------------------------------------------
# Backup / restore of the database (users, tokens, logs, settings)
# --------------------------------------------------------------------------

@router.get("/backup")
def backup(request: Request, p: Principal = Depends(require_admin)):
    from fastapi.responses import Response

    db.audit(p.username, "backup_downloaded", "", client_ip(request))
    return Response(db.backup_bytes(), media_type="application/x-sqlite3",
                    headers={"Content-Disposition": f'attachment; filename="refo-tts-{time.strftime("%Y%m%d")}.db"'})


@router.post("/restore")
async def restore(request: Request, p: Principal = Depends(require_admin)):
    import sqlite3

    data = await request.body()
    if not data.startswith(b"SQLite format 3\x00") or len(data) > 200 * 1024 * 1024:
        raise HTTPException(400, "not a SQLite file")
    try:
        db.restore_bytes(data)
    except (ValueError, sqlite3.DatabaseError) as e:
        raise HTTPException(400, f"backup rejected: {e}")
    db.audit(p.username, "backup_restored", f"{len(data)} bytes", client_ip(request))
    return {"ok": True}
