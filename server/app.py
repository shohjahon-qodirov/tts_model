"""HTTP API for Refo TTS (Navoiy TTS model (CosyVoice2-0.5B + Navoiy LLM checkpoint).

Runs on CPU or GPU. One model instance is loaded at startup; requests are
synthesised one at a time, and finished WAVs are cached on disk by request
hash, so the same text is generated only once.
"""
from __future__ import annotations

import ctypes
import functools
import gc
import hashlib
import io
import json
import logging
import os
import queue
import secrets
import sys
import threading
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from server import admin, auth, db, tokens
from server import voices as voices_mod

COSYVOICE_DIR = Path(os.environ.get("COSYVOICE_DIR", "/opt/CosyVoice"))
MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/models"))
BASE_MODEL_DIR = Path(os.environ.get("BASE_MODEL_DIR", MODELS_DIR / "CosyVoice2-0.5B"))
NAVOIY_DIR = Path(os.environ.get("NAVOIY_DIR", MODELS_DIR / "navoiy-tts"))
CHECKPOINT = Path(os.environ.get("CHECKPOINT", NAVOIY_DIR / "emotion_600h_joint.pt"))
EMOTIONS_FILE = Path(os.environ.get("EMOTIONS_FILE", NAVOIY_DIR / "emotions_40h.json"))
VOICES_DIR = Path(os.environ.get("VOICES_DIR", "/voices"))
DEFAULT_VOICE = os.environ.get("DEFAULT_VOICE", "ayol")
CACHE_DIR = Path(os.environ.get("CACHE_DIR", "/cache"))
MAX_CHARS = int(os.environ.get("MAX_CHARS", "2000"))
SEED = int(os.environ.get("SEED", "1986"))
SAMPLE_RATE = 24000

sys.path.insert(0, str(COSYVOICE_DIR))
sys.path.insert(0, str(COSYVOICE_DIR / "third_party" / "Matcha-TTS"))
sys.path.insert(0, str(NAVOIY_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("navoiy")

app = FastAPI(title="Refo TTS", docs_url="/api/swagger", redoc_url=None, openapi_url="/api/openapi.json")
_lock = threading.Lock()
_state: dict = {}


def _unwrap_state_dict(value):
    if not isinstance(value, dict):
        return value
    for key in ("state_dict", "model", "llm"):
        nested = value.get(key)
        if isinstance(nested, dict):
            return _unwrap_state_dict(nested)
    return value


def _load_emotions() -> tuple[list[dict], dict[str, dict]]:
    entries = json.loads(EMOTIONS_FILE.read_text(encoding="utf-8"))
    lookup: dict[str, dict] = {}
    for entry in entries:
        lookup[entry["uz"].lower()] = entry
        for tag in entry["tag"].replace("[", " ").replace("]", " ").split():
            lookup[tag.lower()] = entry
    return entries, lookup


def _voices() -> dict[str, Path]:
    return {name: v["path"] for name, v in voices_mod.all_voices().items()}


def _disable_onnx_arena() -> None:
    """CosyVoice's frontend builds two ONNX sessions; ORT's CPU arena keeps
    hundreds of MB it never returns. Turn the arena off for them."""
    import onnxruntime

    if getattr(onnxruntime.SessionOptions, "_navoiy_patched", False):
        return
    base = onnxruntime.SessionOptions

    class NoArenaOptions(base):
        _navoiy_patched = True

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.enable_cpu_mem_arena = False

    onnxruntime.SessionOptions = NoArenaOptions


@app.on_event("startup")
def load_model() -> None:
    auth.init()
    db.import_legacy_tokens(Path(os.environ.get("TOKENS_FILE", db.DB_FILE.parent / "tokens.json")))
    import torch
    from cosyvoice.cli.cosyvoice import CosyVoice2

    threads = int(os.environ.get("TORCH_THREADS", "0"))
    if threads > 0:
        torch.set_num_threads(threads)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    log.info("Loading CosyVoice2 base from %s on %s (torch threads=%d)", BASE_MODEL_DIR, device, torch.get_num_threads())
    t0 = time.time()
    # CosyVoice calls torch.load() on llm.pt/flow.pt/hift.pt. Memory-mapping them keeps
    # those copies out of the heap: steady RSS drops from ~5 GB to ~3.3 GB on CPU.
    orig_load = torch.load
    _disable_onnx_arena()
    torch.load = functools.partial(orig_load, mmap=True)
    try:
        model = CosyVoice2(str(BASE_MODEL_DIR), load_jit=False, load_trt=False, fp16=device == "cuda")
    finally:
        torch.load = orig_load
    # mmap keeps the 1.9 GB checkpoint out of the heap while it is copied in.
    state = _unwrap_state_dict(torch.load(CHECKPOINT, map_location="cpu", weights_only=True, mmap=True))
    res = model.model.llm.load_state_dict(state, strict=False)
    if res.missing_keys or res.unexpected_keys:
        log.warning("Checkpoint keys: %d missing, %d unexpected", len(res.missing_keys), len(res.unexpected_keys))
    del state
    model.model.llm.eval()
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)  # hand freed load buffers back to the OS
    except OSError:
        pass
    entries, lookup = _load_emotions()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _state.update(model=model, device=device, emotions=entries, emotion_lookup=lookup)
    log.info("Model ready in %.1fs", time.time() - t0)
    if os.environ.get("WARMUP", "1") == "1":
        _warmup()


def _warmup() -> None:
    """Synthesise one sentence so the first real request is not slower, and log the speed."""
    voice = _voices().get(DEFAULT_VOICE)
    if voice is None:
        return
    import torch

    t0 = time.time()
    seconds = 0.0
    with torch.inference_mode():
        for out in _state["model"].inference_instruct2(
            "Assalomu alaykum! Refo.uz saytiga xush kelibsiz.",
            _state["emotion_lookup"]["calm"]["instruct"].strip() + "<|endofprompt|>",
            str(voice),
            stream=False,
        ):
            seconds += out["tts_speech"].shape[-1] / SAMPLE_RATE
    elapsed = time.time() - t0
    log.info("warmup audio=%.2fs took=%.2fs rtf=%.2f", seconds, elapsed, elapsed / max(seconds, 1e-6))


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1)
    emotion: str = "calm"
    voice: str = DEFAULT_VOICE
    speed: float = Field(1.0, ge=0.5, le=2.0)


def _validate(req: TTSRequest) -> tuple[dict, Path]:
    if "model" not in _state:
        raise HTTPException(status_code=503, detail="model is loading")
    if len(req.text) > MAX_CHARS:
        raise HTTPException(status_code=413, detail=f"text longer than {MAX_CHARS} characters")
    emotion = _state["emotion_lookup"].get(req.emotion.lower().strip("[]"))
    if emotion is None:
        raise HTTPException(status_code=400, detail=f"unknown emotion {req.emotion!r}")
    voice = voices_mod.resolve(req.voice)
    if voice is None:
        raise HTTPException(status_code=400, detail=f"unknown voice {req.voice!r}")
    return emotion, voice


def _cache_path(req: TTSRequest, emotion: dict, voice: Path) -> Path:
    key = hashlib.sha256(
        json.dumps([req.text, emotion["uz"], req.voice, voice.stat().st_mtime, req.speed, SEED]).encode()
    ).hexdigest()
    return CACHE_DIR / f"{key}.wav"


def _synthesize(req: TTSRequest, emotion: dict, voice: Path, out: Path) -> tuple[float, float]:
    """Generate speech into `out`. Returns (audio seconds, synthesis seconds)."""
    import torch
    import torchaudio
    from uztts.normalize import normalize

    text = normalize(req.text, mode="infer")
    instruction = emotion["instruct"].strip() + "<|endofprompt|>"
    with _lock:
        torch.manual_seed(SEED)
        t0 = time.time()
        chunks = []
        with torch.inference_mode():
            for o in _state["model"].inference_instruct2(text, instruction, str(voice), stream=False, speed=req.speed):
                chunks.append(o["tts_speech"].detach().cpu())
        elapsed = time.time() - t0
    if not chunks:
        raise RuntimeError("model returned no audio")
    audio = torch.cat(chunks, dim=1)
    duration = audio.shape[-1] / SAMPLE_RATE
    log.info("tts chars=%d audio=%.2fs took=%.2fs rtf=%.2f", len(req.text), duration, elapsed, elapsed / duration)
    buf = io.BytesIO()
    torchaudio.save(buf, audio, SAMPLE_RATE, format="wav")
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(buf.getvalue())
    tmp.replace(out)
    return duration, elapsed


def _log(p: auth.Principal, request: Request, req: TTSRequest, emotion: str, *, cached: bool, status: str,
         error: str | None = None, audio: float | None = None, synth: float | None = None) -> None:
    db.ex(
        "INSERT INTO requests (ts, user_id, username, source, token_name, ip, chars, text, emotion, voice, speed, "
        "cached, status, error, audio_seconds, synth_seconds) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (time.time(), p.id, p.username, "panel" if p.via == "session" else "api", p.token_name, auth.client_ip(request),
         len(req.text), req.text[:500], emotion, req.voice, req.speed, int(cached), status, error, audio, synth),
    )


# --------------------------------------------------------------------------
# Public API (refo.uz backend uses x-api-key)
# --------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"ok": "model" in _state, "device": _state.get("device")}


@app.get("/emotions")
@app.get("/api/emotions")
def emotions():
    return [{"name": e["uz"], "tags": e["tag"]} for e in _state.get("emotions", [])]


@app.post("/tts")
def tts(req: TTSRequest, request: Request, p: auth.Principal = Depends(auth.require_user)):
    emotion, voice = _validate(req)
    cached = _cache_path(req, emotion, voice)
    if cached.exists():
        _log(p, request, req, emotion["uz"], cached=True, status="ok", audio=_wav_seconds(cached))
        return FileResponse(cached, media_type="audio/wav", headers={"X-Cache": "hit"})
    try:
        duration, elapsed = _synthesize(req, emotion, voice, cached)
    except RuntimeError as e:
        _log(p, request, req, emotion["uz"], cached=False, status="error", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
    _log(p, request, req, emotion["uz"], cached=False, status="ok", audio=duration, synth=elapsed)
    return FileResponse(
        cached,
        media_type="audio/wav",
        headers={"X-Cache": "miss", "X-Audio-Seconds": f"{duration:.2f}", "X-Synth-Seconds": f"{elapsed:.2f}"},
    )


def _wav_seconds(path: Path) -> float | None:
    try:
        import soundfile

        return round(soundfile.info(str(path)).duration, 2)
    except Exception:  # noqa: BLE001 - duration is informational
        return None


# --------------------------------------------------------------------------
# Background jobs: synthesis on CPU takes longer than a proxy timeout, so the
# panel submits a job and polls it.
# --------------------------------------------------------------------------

_jobs: dict[str, dict] = {}
_job_queue: "queue.Queue[str]" = queue.Queue()
MAX_JOBS_KEPT = 200


def _job_public(job: dict) -> dict:
    pos = None
    if job["status"] == "queued":
        queued = [j for j in _jobs.values() if j["status"] == "queued"]
        queued.sort(key=lambda j: j["created"])
        pos = next((i for i, j in enumerate(queued) if j["id"] == job["id"]), None)
    return {k: job[k] for k in ("id", "status", "text", "emotion", "voice", "speed", "created",
                                "started", "finished", "audio_seconds", "synth_seconds", "error", "cached")} | {"queue_position": pos}


def _job_worker() -> None:
    while True:
        job_id = _job_queue.get()
        job = _jobs.get(job_id)
        if job is None:
            continue
        job["status"] = "running"
        job["started"] = time.time()
        try:
            req = job["req"]
            emotion, voice = _validate(req)
            duration, elapsed = _synthesize(req, emotion, voice, job["path"])
            job.update(audio_seconds=round(duration, 2), synth_seconds=round(elapsed, 2), status="done")
            _log(job["principal"], job["request"], req, job["emotion"], cached=False, status="ok", audio=duration, synth=elapsed)
        except Exception as e:  # noqa: BLE001 - report any failure to the panel
            log.exception("job %s failed", job_id)
            job.update(status="error", error=str(getattr(e, "detail", e)))
            _log(job["principal"], job["request"], req, job["emotion"], cached=False, status="error", error=job["error"])
        job["finished"] = time.time()


threading.Thread(target=_job_worker, daemon=True, name="tts-jobs").start()


@app.post("/api/jobs")
def create_job(req: TTSRequest, request: Request, p: auth.Principal = Depends(auth.require_user)):
    emotion, voice = _validate(req)
    path = _cache_path(req, emotion, voice)
    job = {
        "id": secrets.token_urlsafe(9), "req": req, "path": path, "text": req.text, "emotion": emotion["uz"],
        "voice": req.voice, "speed": req.speed, "created": time.time(), "started": None, "finished": None,
        "audio_seconds": None, "synth_seconds": None, "error": None, "cached": path.exists(),
        "status": "done" if path.exists() else "queued", "owner": p.username, "principal": p,
        "request": _RequestInfo(request),
    }
    if job["cached"]:
        job["started"] = job["finished"] = job["created"]
        job["audio_seconds"] = _wav_seconds(path)
        _log(p, request, req, emotion["uz"], cached=True, status="ok", audio=job["audio_seconds"])
    _jobs[job["id"]] = job
    while len(_jobs) > MAX_JOBS_KEPT:
        _jobs.pop(next(iter(_jobs)))
    if not job["cached"]:
        _job_queue.put(job["id"])
    return _job_public(job)


class _RequestInfo:
    """What _log needs from a request, kept after the request has finished."""

    def __init__(self, request: Request):
        self.headers = dict(request.headers)
        self.client = request.client


def _own_job(job_id: str, p: auth.Principal) -> dict:
    job = _jobs.get(job_id)
    if job is None or (job["owner"] != p.username and not p.is_admin):
        raise HTTPException(status_code=404, detail="job not found")
    return job


@app.get("/api/jobs")
def list_jobs(p: auth.Principal = Depends(auth.require_user)):
    mine = [j for j in _jobs.values() if j["owner"] == p.username]
    return [_job_public(j) for j in reversed(mine)][:50]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, p: auth.Principal = Depends(auth.require_user)):
    return _job_public(_own_job(job_id, p))


@app.get("/api/jobs/{job_id}/audio")
def job_audio(job_id: str, p: auth.Principal = Depends(auth.require_user)):
    job = _own_job(job_id, p)
    if job["status"] != "done" or not job["path"].exists():
        raise HTTPException(status_code=404, detail="audio not ready")
    return FileResponse(job["path"], media_type="audio/wav", filename=f"navoiy-{job_id}.wav")


# --------------------------------------------------------------------------
# Panel login and the React app
# --------------------------------------------------------------------------

app.include_router(auth.router)
app.include_router(tokens.router)
app.include_router(admin.router)
app.include_router(voices_mod.router)

STATIC_DIR = Path(__file__).resolve().parent / "static"
if (STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/studio", include_in_schema=False)
    @app.get("/tokens", include_in_schema=False)
    @app.get("/docs-api", include_in_schema=False)
    @app.get("/stats", include_in_schema=False)
    @app.get("/logs", include_in_schema=False)
    @app.get("/users", include_in_schema=False)
    @app.get("/voices-admin", include_in_schema=False)
    def panel_index():
        return FileResponse(STATIC_DIR / "index.html")
