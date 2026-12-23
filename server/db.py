"""SQLite storage: users, API tokens, synthesis log and audit log.

The database lives at DB_FILE (default /data/navoiy.db). Access goes through
one connection guarded by a lock; the load is a handful of writes a minute.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

DB_FILE = Path(os.environ.get("DB_FILE", Path(os.environ.get("DATA_DIR", "/data")) / "navoiy.db"))
_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    active INTEGER NOT NULL DEFAULT 1,
    created REAL NOT NULL,
    last_login REAL
);
CREATE TABLE IF NOT EXISTS tokens (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    prefix TEXT NOT NULL,
    hash TEXT UNIQUE NOT NULL,
    created REAL NOT NULL,
    last_used REAL,
    uses INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    user_id INTEGER,
    username TEXT,
    source TEXT NOT NULL,          -- panel | api
    token_name TEXT,
    ip TEXT,
    chars INTEGER NOT NULL,
    text TEXT,
    emotion TEXT,
    voice TEXT,
    speed REAL,
    cached INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,          -- ok | error
    error TEXT,
    audio_seconds REAL,
    synth_seconds REAL
);
CREATE INDEX IF NOT EXISTS requests_ts ON requests(ts);
CREATE INDEX IF NOT EXISTS requests_user ON requests(user_id, ts);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    username TEXT,
    action TEXT NOT NULL,
    detail TEXT,
    ip TEXT
);
CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        DB_FILE.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_FILE, check_same_thread=False, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(requests)")}
        if "model" not in cols:
            c.execute("ALTER TABLE requests ADD COLUMN model TEXT")
        _conn = c
    return _conn


def q(sql: str, args: tuple = ()) -> list[dict]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql: str, args: tuple = ()) -> dict | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql: str, args: tuple = ()) -> int:
    with _lock:
        cur = conn().execute(sql, args)
        return cur.lastrowid


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return f"pbkdf2_sha256$240000${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, digest = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except ValueError:
        return False


# ---------------------------------------------------------------- setup

def ensure_admin(username: str, password: str) -> None:
    """Create the first admin from the environment when there are no users yet."""
    if not password or q1("SELECT id FROM users LIMIT 1"):
        return
    ex(
        "INSERT INTO users (username, password, role, created) VALUES (?, ?, 'admin', ?)",
        (username, hash_password(password), time.time()),
    )


def import_legacy_tokens(path: Path) -> None:
    """Move tokens from the old tokens.json (before roles) to the first admin."""
    if not path.exists():
        return
    admin = q1("SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1")
    if admin is None:
        return
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    for t in items:
        ex(
            "INSERT OR IGNORE INTO tokens (id, user_id, name, prefix, hash, created, last_used, uses) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (t["id"], admin["id"], t["name"], t["prefix"], t["hash"], t["created"], t.get("last_used"), t.get("uses", 0)),
        )
    path.rename(path.with_suffix(".json.imported"))


def audit(username: str | None, action: str, detail: str = "", ip: str | None = None) -> None:
    ex("INSERT INTO audit (ts, username, action, detail, ip) VALUES (?, ?, ?, ?, ?)", (time.time(), username, action, detail, ip))


def get_setting(key: str, default: str | None = None) -> str | None:
    row = q1("SELECT value FROM settings WHERE key = ?", (key,))
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    ex("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def backup_bytes() -> bytes:
    """A consistent copy of the whole database (sqlite online backup)."""
    import tempfile

    with _lock, tempfile.TemporaryDirectory() as d:
        dst = sqlite3.connect(Path(d) / "backup.db")
        conn().backup(dst)
        dst.close()
        return (Path(d) / "backup.db").read_bytes()


def restore_bytes(data: bytes) -> None:
    """Replace the database with an uploaded backup (checked before it is swapped in)."""
    global _conn
    tmp = DB_FILE.with_suffix(".restore")
    tmp.write_bytes(data)
    try:
        c = sqlite3.connect(tmp)
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or not {"users", "tokens"} <= tables:
            raise ValueError("not a Refo TTS database")
        if not c.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone():
            raise ValueError("backup has no active admin")
        c.close()
    except (sqlite3.DatabaseError, ValueError):
        tmp.unlink(missing_ok=True)
        raise
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None
        for suffix in ("-wal", "-shm"):
            Path(str(DB_FILE) + suffix).unlink(missing_ok=True)
        tmp.replace(DB_FILE)
        conn()
