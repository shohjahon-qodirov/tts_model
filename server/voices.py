"""Reference voices. The model copies the voice of a short reference recording.

Built-in voices come from the CosyVoice repository's prompt recordings
(Apache-2.0): a female and a male speaker. Admins can add their own recordings
(the speaker must have consented); those live in VOICES_DIR with their
metadata in VOICES_DIR/voices.json.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from server import db
from server.auth import Principal, client_ip, require_admin, require_user

COSYVOICE_DIR = Path(os.environ.get("COSYVOICE_DIR", "/opt/CosyVoice"))
VOICES_DIR = Path(os.environ.get("VOICES_DIR", "/voices"))
META_FILE = VOICES_DIR / "voices.json"
BUILTIN_DIR = Path(__file__).resolve().parent / "voices_builtin"
DEFAULT_VOICE = os.environ.get("DEFAULT_VOICE", "dilnoza")
# Old codes keep working for API clients written before the voices had names.
ALIASES = {"default": "dilnoza", "ayol": "dilnoza", "erkak": "behzod"}
_lock = threading.Lock()

BUILTIN = {
    "dilnoza": {"label": "Dilnoza", "gender": "female", "path": COSYVOICE_DIR / "asset" / "zero_shot_prompt.wav"},
    "behzod": {"label": "Behzod", "gender": "male", "path": COSYVOICE_DIR / "asset" / "cross_lingual_prompt.wav"},
    # Synthetic voices made from the two above (scripts/make_builtin_voices.py).
    "malika": {"label": "Malika", "gender": "female", "path": BUILTIN_DIR / "malika.wav"},
    "gulnora": {"label": "Gulnora", "gender": "female", "path": BUILTIN_DIR / "gulnora.wav"},
    "sardor": {"label": "Sardor", "gender": "male", "path": BUILTIN_DIR / "sardor.wav"},
    "jasur": {"label": "Jasur", "gender": "male", "path": BUILTIN_DIR / "jasur.wav"},
}


def _meta() -> dict:
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def all_voices() -> dict[str, dict]:
    voices: dict[str, dict] = {}
    for name, v in BUILTIN.items():
        if v["path"].exists():
            voices[name] = {"name": name, "label": v["label"], "gender": v["gender"], "builtin": True, "path": v["path"]}
    meta = _meta()
    for path in sorted(VOICES_DIR.glob("*.wav")) if VOICES_DIR.exists() else []:
        m = meta.get(path.stem, {})
        voices[path.stem] = {
            "name": path.stem, "label": m.get("label", path.stem), "gender": m.get("gender", "other"),
            "builtin": False, "path": path, "created": m.get("created"), "added_by": m.get("added_by"),
        }
    return voices


def resolve(name: str) -> Path | None:
    v = all_voices().get(ALIASES.get(name, name))
    return v["path"] if v else None


def _public(v: dict) -> dict:
    return {k: v.get(k) for k in ("name", "label", "gender", "builtin", "created", "added_by")}


router = APIRouter()


@router.get("/voices")
@router.get("/api/voices")
def list_voices():
    return [_public(v) for v in all_voices().values()]


@router.get("/api/voices/{name}/sample")
def voice_sample(name: str, _: Principal = Depends(require_user)):
    path = resolve(name)
    if path is None:
        raise HTTPException(status_code=404, detail="voice not found")
    return FileResponse(path, media_type="audio/wav")


class VoiceUpload(BaseModel):
    name: str = Field(..., min_length=2, max_length=32, pattern=r"^[a-z0-9_\-]+$")
    label: str = Field(..., min_length=1, max_length=60)
    gender: str = Field("other", pattern=r"^(female|male|other)$")
    audio_base64: str = Field(..., max_length=12_000_000)
    consent: bool


@router.post("/api/voices")
def upload_voice(body: VoiceUpload, request: Request, p: Principal = Depends(require_admin)):
    import numpy as np
    import soundfile as sf

    if not body.consent:
        raise HTTPException(status_code=400, detail="speaker consent is required")
    if body.name in BUILTIN or body.name in ALIASES:
        raise HTTPException(status_code=409, detail="this name is reserved")
    raw = body.audio_base64.split(",", 1)[-1]
    try:
        audio, sr = sf.read(io.BytesIO(base64.b64decode(raw)), always_2d=True)
    except Exception:  # noqa: BLE001 - any decode failure is a bad upload
        raise HTTPException(status_code=400, detail="could not read audio: upload a WAV, FLAC or OGG file")
    mono = audio.mean(axis=1)
    seconds = len(mono) / sr
    if not 3 <= seconds <= 30:
        raise HTTPException(status_code=400, detail=f"recording must be 3-30 seconds long (got {seconds:.1f} s)")
    peak = float(np.abs(mono).max()) or 1.0
    mono = mono / peak * 0.9
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    sf.write(VOICES_DIR / f"{body.name}.wav", mono, sr, subtype="PCM_16")
    with _lock:
        meta = _meta()
        meta[body.name] = {"label": body.label.strip(), "gender": body.gender, "created": time.time(), "added_by": p.username}
        META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    db.audit(p.username, "voice_added", f"{body.name} ({body.label}, {seconds:.1f} s)", client_ip(request))
    return {"ok": True, "seconds": round(seconds, 1)}


@router.delete("/api/voices/{name}")
def delete_voice(name: str, request: Request, p: Principal = Depends(require_admin)):
    if not re.fullmatch(r"[a-z0-9_\-]+", name) or name in BUILTIN:
        raise HTTPException(status_code=400, detail="built-in voices cannot be deleted")
    path = VOICES_DIR / f"{name}.wav"
    if not path.exists():
        raise HTTPException(status_code=404, detail="voice not found")
    path.unlink()
    with _lock:
        meta = _meta()
        meta.pop(name, None)
        META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    db.audit(p.username, "voice_deleted", name, client_ip(request))
    return {"ok": True}
