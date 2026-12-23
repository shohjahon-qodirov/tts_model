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
DEFAULT_VOICE = os.environ.get("DEFAULT_VOICE", "dilnoza")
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
def startup() -> None:
    auth.init()
    db.import_legacy_tokens(Path(os.environ.get("TOKENS_FILE", db.DB_FILE.parent / "tokens.json")))
    _apply_settings()
    entries, lookup = _load_emotions()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _state.update(emotions=entries, emotion_lookup=lookup)
    with _lock:
        _load_navoiy()
    if os.environ.get("WARMUP", "1") == "1":
        _warmup()


def _load_navoiy() -> None:
    """Load Navoiy (CosyVoice2 + Navoiy LLM) in this process. Caller holds _lock."""
    import torch
    from cosyvoice.cli.cosyvoice import CosyVoice2

    _stop_chatterbox()
    _state["active"] = "loading:navoiy"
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
    _speedups(model)
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)  # hand freed load buffers back to the OS
    except OSError:
        pass
    _state.update(model=model, device=device, active="navoiy")
    log.info("Model ready in %.1fs", time.time() - t0)


import atexit

atexit.register(lambda: _stop_chatterbox())


def _unload_navoiy() -> None:
    if _state.pop("model", None) is None:
        return
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass
    log.info("Navoiy unloaded")


# --------------------------------------------------------------------------
# Second model: Uzbek Chatterbox, in its own venv and process (it needs torch
# 2.6, CosyVoice is pinned to 2.3). Only one model is kept in memory at a time:
# switching unloads the other one, so the container stays within its RAM limit.
# --------------------------------------------------------------------------

CB_PYTHON = Path(os.environ.get("CB_PYTHON", "/data/venv-cb/bin/python"))
CB_READY = Path(os.environ.get("CB_READY", "/data/venv-cb/.ready"))
CB_PORT = int(os.environ.get("CB_PORT", "8101"))
MODELS = {
    "navoiy": {"label": "Navoiy", "note": "10 ohang, tezroq. aisha-org/navoiy-tts (Apache-2.0)"},
    "chatterbox": {"label": "Chatterbox", "note": "O'zbek audiokitob ovozida o'qitilgan, sekinroq. Uzbek Chatterbox (MIT)"},
}
# Chatterbox has no emotion styles, only an expressiveness knob.
CB_EXAGGERATION = {"xursand": 0.7, "jahldor": 0.8, "hayratda": 0.75, "g'amgin": 0.35, "charchagan": 0.3,
                   "pichirlab": 0.3, "qo'rqqan": 0.6, "kinoyali": 0.6, "mehribon": 0.45, "xotirjam": 0.45}
_cb_proc = None
# CB_REMOTE=1: Chatterbox runs in its own container (always loaded); found on the
# Docker bridge network by scanning for its /health, or given as CB_URL.
CB_REMOTE = os.environ.get("CB_REMOTE") == "1"
CB_SECRET = os.environ.get("CB_SECRET", "")
_cb_url: str | None = os.environ.get("CB_URL") or None
_cb_lock = threading.Lock()  # remote Chatterbox runs beside Navoiy, one request at a time


def _cb_base() -> str | None:
    return _cb_url if CB_REMOTE else f"http://127.0.0.1:{CB_PORT}"


def _probe(url: str, timeout: float = 0.5) -> dict | None:
    import urllib.request

    try:
        req = urllib.request.Request(url + "/health", headers={"x-cb-secret": CB_SECRET})
        data = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
        return data if data.get("engine") == "chatterbox" and data.get("auth") else None
    except (OSError, ValueError):
        return None


_cb_miss = 0.0


def _discover_remote() -> dict | None:
    """Return the worker's health, finding it on the Docker network if needed."""
    global _cb_url, _cb_miss
    if _cb_url and (h := _probe(_cb_url, 2)):
        return h
    if os.environ.get("CB_URL") or time.time() - _cb_miss < 20:
        return None
    _cb_miss = time.time()
    import socket
    from concurrent.futures import ThreadPoolExecutor

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))  # no packet is sent; picks the outgoing interface
            own = sock.getsockname()[0]
    except OSError:
        return None
    prefix = own.rsplit(".", 1)[0]
    urls = [f"http://{prefix}.{i}:8000" for i in range(1, 64) if f"{prefix}.{i}" != own]
    with ThreadPoolExecutor(32) as pool:
        for url, h in zip(urls, pool.map(_probe, urls)):
            if h:
                _cb_url, _cb_miss = url, 0.0
                log.info("Chatterbox worker found at %s", url)
                return h
    return None


def _chatterbox_installed() -> bool:
    if CB_REMOTE:
        return _discover_remote() is not None
    return CB_READY.exists() and CB_PYTHON.exists()


def _cb_call(path: str, body: dict | None = None, timeout: float = 5):
    import urllib.request

    base = _cb_base()
    if base is None:
        raise RuntimeError("Chatterbox konteyneri topilmadi")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"x-cb-secret": CB_SECRET}
    if data:
        headers["content-type"] = "application/json"
    return urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=headers), timeout=timeout)


def _start_chatterbox() -> None:
    """Start the Chatterbox worker and wait until its model is loaded. Caller holds _lock."""
    global _cb_proc
    import subprocess

    if _cb_proc is not None and _cb_proc.poll() is None:
        return
    _unload_navoiy()
    _state["active"] = "loading:chatterbox"
    env = dict(os.environ, TORCH_THREADS=str(_settings()["threads"]))
    _cb_proc = subprocess.Popen(
        [str(CB_PYTHON), "-m", "uvicorn", "server.engines.chatterbox_worker:app", "--host", "127.0.0.1",
         "--port", str(CB_PORT), "--log-level", "warning"],
        cwd=str(Path(__file__).resolve().parent.parent), env=env,
    )
    t0 = time.time()
    while time.time() - t0 < 600:
        if _cb_proc.poll() is not None:
            _cb_proc = None
            _state["active"] = None
            raise RuntimeError("Chatterbox worker exited while loading")
        try:
            if json.loads(_cb_call("/health").read()).get("ok"):
                _state["active"] = "chatterbox"
                log.info("Chatterbox ready in %.1fs", time.time() - t0)
                return
        except OSError:
            pass
        time.sleep(2)
    _stop_chatterbox()
    raise RuntimeError("Chatterbox did not load in 10 minutes")


def _stop_chatterbox() -> None:
    global _cb_proc
    if _cb_proc is None:
        return
    _cb_proc.terminate()
    try:
        _cb_proc.wait(timeout=30)
    except Exception:  # noqa: BLE001
        _cb_proc.kill()
    _cb_proc = None
    log.info("Chatterbox stopped")


def _ensure(model: str) -> None:
    """Make `model` the loaded one. Caller holds _lock."""
    if model == "chatterbox" and CB_REMOTE:
        h = _discover_remote()
        if not h or not h.get("ok"):
            raise RuntimeError("Chatterbox konteyneri hali tayyor emas, birozdan keyin urinib ko'ring")
        return
    if model == "chatterbox":
        if not _chatterbox_installed():
            raise RuntimeError("Chatterbox modeli hali o'rnatilmoqda, birozdan keyin urinib ko'ring")
        _start_chatterbox()
    elif "model" not in _state:
        _load_navoiy()


# --------------------------------------------------------------------------
# Speed settings
# --------------------------------------------------------------------------

# Flow-matching steps per quality mode. CosyVoice's default is 10; the LLM output
# (the words and timing) is identical across modes, only acoustic detail changes.
QUALITY_STEPS = {"fast": 5, "balanced": 7, "high": 10}
DEFAULT_QUALITY = os.environ.get("QUALITY", "fast")


def _default_threads() -> int:
    env = int(os.environ.get("TORCH_THREADS", "0") or 0)
    return env if env > 0 else (os.cpu_count() or 4)


def _settings() -> dict:
    quality = db.get_setting("quality", DEFAULT_QUALITY)
    if quality not in QUALITY_STEPS:
        quality = DEFAULT_QUALITY
    try:
        threads = int(db.get_setting("threads", "0") or 0)
    except ValueError:
        threads = 0
    return {"quality": quality, "threads": threads if threads > 0 else _default_threads()}


def _apply_settings() -> dict:
    import torch

    s = _settings()
    torch.set_num_threads(max(1, min(s["threads"], os.cpu_count() or s["threads"])))
    _state["flow_steps"] = QUALITY_STEPS[s["quality"]]
    _state["quality"] = s["quality"]
    log.info("settings: quality=%s flow_steps=%d threads=%d", s["quality"], _state["flow_steps"], torch.get_num_threads())
    return s


def _speedups(model) -> None:
    """Exact and configurable speedups for CPU inference.

    1. CosyVoice asks the Qwen2 *causal LM* for hidden states, so every generated
       speech token also runs the unused 151k-word text head (~136M weights).
       Calling the inner Qwen2 model gives the same hidden state without it
       (~25% less LLM time, identical output).
    2. The flow decoder's step count comes from the quality setting.
    """
    enc = model.model.llm.llm

    def forward_one_step(xs, masks, cache=None):
        out = enc.model.model(
            inputs_embeds=xs,
            attention_mask=masks[:, -1, :],
            use_cache=True,
            past_key_values=cache,
            return_dict=True,
        )
        return out.last_hidden_state, out.past_key_values

    enc.forward_one_step = forward_one_step

    decoder = model.model.flow.decoder
    orig_forward = decoder.forward

    def decoder_forward(*args, **kwargs):
        if "n_timesteps" in kwargs:
            kwargs["n_timesteps"] = _state.get("flow_steps", kwargs["n_timesteps"])
        return orig_forward(*args, **kwargs)

    decoder.forward = decoder_forward


def _cpu_info() -> dict:
    name, flags = "", set()
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name") and not name:
                name = line.split(":", 1)[1].strip()
            elif line.startswith("flags") and not flags:
                flags = set(line.split(":", 1)[1].split())
    except OSError:
        pass
    return {
        "model": name,
        "cores": os.cpu_count(),
        "avx512": "avx512f" in flags,
        "amx": "amx_bf16" in flags,
    }


class SettingsUpdate(BaseModel):
    quality: str | None = Field(default=None, pattern="^(fast|balanced|high)$")
    threads: int | None = Field(default=None, ge=0, le=256)


@app.get("/api/settings", tags=["admin"])
def get_settings(_: auth.Principal = Depends(auth.require_admin)):
    import torch

    return {
        **_settings(),
        "active_threads": torch.get_num_threads(),
        "default_threads": _default_threads(),
        "qualities": QUALITY_STEPS,
        "cpu": _cpu_info(),
    }


@app.put("/api/settings", tags=["admin"])
def put_settings(body: SettingsUpdate, request: Request, p: auth.Principal = Depends(auth.require_admin)):
    if body.quality is not None:
        db.set_setting("quality", body.quality)
    if body.threads is not None:
        db.set_setting("threads", str(body.threads))
    with _lock:  # do not change threads under a running synthesis
        s = _apply_settings()
    db.audit(p.username, "settings_changed", f"quality={s['quality']} threads={s['threads']}", auth.client_ip(request))
    return get_settings(p)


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
    model: str = Field("navoiy", pattern="^(navoiy|chatterbox)$")


def _validate(req: TTSRequest) -> tuple[dict, Path]:
    if "emotion_lookup" not in _state:
        raise HTTPException(status_code=503, detail="model is loading")
    if req.model == "chatterbox" and not _chatterbox_installed():
        raise HTTPException(status_code=503, detail="Chatterbox modeli hali o'rnatilmoqda")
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
        json.dumps([req.text, emotion["uz"], req.voice, voice.stat().st_mtime, req.speed, SEED]
                   + ([_state.get("flow_steps", 10)] if req.model == "navoiy" else ["chatterbox"])).encode()
    ).hexdigest()
    return CACHE_DIR / f"{key}.wav"


def _synthesize(req: TTSRequest, emotion: dict, voice: Path, out: Path) -> tuple[float, float]:
    """Generate speech into `out`. Returns (audio seconds, synthesis seconds)."""
    import torch
    import torchaudio
    from uztts.normalize import normalize

    text = normalize(req.text, mode="infer")
    if req.model == "chatterbox":
        return _synthesize_chatterbox(req, text, emotion, voice, out)
    instruction = emotion["instruct"].strip() + "<|endofprompt|>"
    with _lock:
        _ensure("navoiy")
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


def _synthesize_chatterbox(req: TTSRequest, text: str, emotion: dict, voice: Path, out: Path) -> tuple[float, float]:
    import base64

    body = {"text": text, "seed": SEED, "exaggeration": CB_EXAGGERATION.get(emotion["uz"], 0.5)}
    if CB_REMOTE:
        body["voice_b64"] = base64.b64encode(voice.read_bytes()).decode()
    else:
        body.update(voice_path=str(voice), threads=_settings()["threads"])
    with _cb_lock if CB_REMOTE else _lock:
        _ensure("chatterbox")
        t0 = time.time()
        resp = _cb_call("/synth", body, timeout=3600)
        wav = resp.read()
        elapsed = time.time() - t0
    if req.speed != 1.0:
        import librosa
        import soundfile

        y, sr = soundfile.read(io.BytesIO(wav), dtype="float32")
        y = librosa.effects.time_stretch(y, rate=req.speed)
        buf = io.BytesIO()
        soundfile.write(buf, y, sr, format="WAV", subtype="PCM_16")
        wav = buf.getvalue()
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(wav)
    tmp.replace(out)
    duration = _wav_seconds(out) or 0.0
    log.info("tts[chatterbox] chars=%d audio=%.2fs took=%.2fs", len(req.text), duration, elapsed)
    return duration, elapsed


def _log(p: auth.Principal, request: Request, req: TTSRequest, emotion: str, *, cached: bool, status: str,
         error: str | None = None, audio: float | None = None, synth: float | None = None) -> None:
    db.ex(
        "INSERT INTO requests (ts, user_id, username, source, token_name, ip, chars, text, emotion, voice, speed, "
        "cached, status, error, audio_seconds, synth_seconds, model) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (time.time(), p.id, p.username, "panel" if p.via == "session" else "api", p.token_name, auth.client_ip(request),
         len(req.text), req.text[:500], emotion, req.voice, req.speed, int(cached), status, error, audio, synth, req.model),
    )


# --------------------------------------------------------------------------
# Public API (refo.uz backend uses x-api-key)
# --------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"ok": "emotion_lookup" in _state and _state.get("active") is not None,
            "device": _state.get("device"), "active_model": _state.get("active")}


@app.get("/models")
@app.get("/api/models")
def models():
    active = _state.get("active") or ""
    out = []
    remote = _discover_remote() if CB_REMOTE else None
    for name, m in MODELS.items():
        if CB_REMOTE and name == "chatterbox":
            status = "active" if remote and remote.get("ok") else "loading" if remote else "installing"
            out.append({"name": name, "label": m["label"], "note": m["note"], "status": status, "emotions": False})
            continue
        ready = name == "navoiy" or _chatterbox_installed()
        status = "active" if active == name else "loading" if active == f"loading:{name}" else "ready" if ready else "installing"
        out.append({"name": name, "label": m["label"], "note": m["note"], "status": status,
                    "emotions": name == "navoiy"})
    return out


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
                                "started", "finished", "audio_seconds", "synth_seconds", "error", "cached", "model")} | {"queue_position": pos}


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
        "voice": req.voice, "speed": req.speed, "model": req.model, "created": time.time(), "started": None, "finished": None,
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
    @app.get("/settings", include_in_schema=False)
    def panel_index():
        return FileResponse(STATIC_DIR / "index.html")
