"""HTTP API for Navoiy TTS (CosyVoice2-0.5B + Navoiy LLM checkpoint).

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
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

COSYVOICE_DIR = Path(os.environ.get("COSYVOICE_DIR", "/opt/CosyVoice"))
MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/models"))
BASE_MODEL_DIR = Path(os.environ.get("BASE_MODEL_DIR", MODELS_DIR / "CosyVoice2-0.5B"))
NAVOIY_DIR = Path(os.environ.get("NAVOIY_DIR", MODELS_DIR / "navoiy-tts"))
CHECKPOINT = Path(os.environ.get("CHECKPOINT", NAVOIY_DIR / "emotion_600h_joint.pt"))
EMOTIONS_FILE = Path(os.environ.get("EMOTIONS_FILE", NAVOIY_DIR / "emotions_40h.json"))
VOICES_DIR = Path(os.environ.get("VOICES_DIR", "/voices"))
DEFAULT_VOICE = os.environ.get("DEFAULT_VOICE", "default")
CACHE_DIR = Path(os.environ.get("CACHE_DIR", "/cache"))
API_KEY = os.environ.get("API_KEY", "")
MAX_CHARS = int(os.environ.get("MAX_CHARS", "2000"))
SEED = int(os.environ.get("SEED", "1986"))
SAMPLE_RATE = 24000

sys.path.insert(0, str(COSYVOICE_DIR))
sys.path.insert(0, str(COSYVOICE_DIR / "third_party" / "Matcha-TTS"))
sys.path.insert(0, str(NAVOIY_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("navoiy")

app = FastAPI(title="Navoiy TTS")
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
    voices = {p.stem: p for p in sorted(VOICES_DIR.glob("*.wav"))}
    if "default" not in voices:
        demo = NAVOIY_DIR / "demo" / "calm_intro.wav"
        if demo.exists():
            voices["default"] = demo
    return voices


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


def _check_key(key: str | None) -> None:
    if API_KEY and key != API_KEY:
        raise HTTPException(status_code=401, detail="invalid API key")


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1)
    emotion: str = "calm"
    voice: str = DEFAULT_VOICE
    speed: float = Field(1.0, gt=0.5, le=2.0)


@app.get("/health")
def health():
    return {"ok": "model" in _state, "device": _state.get("device")}


@app.get("/emotions")
def emotions():
    return [{"name": e["uz"], "tags": e["tag"]} for e in _state.get("emotions", [])]


@app.get("/voices")
def voices():
    return sorted(_voices())


@app.post("/tts")
def tts(req: TTSRequest, x_api_key: str | None = Header(default=None)):
    _check_key(x_api_key)
    if "model" not in _state:
        raise HTTPException(status_code=503, detail="model is loading")
    if len(req.text) > MAX_CHARS:
        raise HTTPException(status_code=413, detail=f"text longer than {MAX_CHARS} characters")
    emotion = _state["emotion_lookup"].get(req.emotion.lower().strip("[]"))
    if emotion is None:
        raise HTTPException(status_code=400, detail=f"unknown emotion {req.emotion!r}")
    voice = _voices().get(req.voice)
    if voice is None:
        raise HTTPException(status_code=400, detail=f"unknown voice {req.voice!r}")

    key = hashlib.sha256(
        json.dumps([req.text, emotion["uz"], req.voice, voice.stat().st_mtime, req.speed, SEED]).encode()
    ).hexdigest()
    cached = CACHE_DIR / f"{key}.wav"
    if cached.exists():
        return FileResponse(cached, media_type="audio/wav", headers={"X-Cache": "hit"})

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
            for out in _state["model"].inference_instruct2(text, instruction, str(voice), stream=False, speed=req.speed):
                chunks.append(out["tts_speech"].detach().cpu())
        elapsed = time.time() - t0
    if not chunks:
        raise HTTPException(status_code=500, detail="model returned no audio")
    audio = torch.cat(chunks, dim=1)
    duration = audio.shape[-1] / SAMPLE_RATE
    log.info("tts chars=%d audio=%.2fs took=%.2fs rtf=%.2f", len(req.text), duration, elapsed, elapsed / duration)

    buf = io.BytesIO()
    torchaudio.save(buf, audio, SAMPLE_RATE, format="wav")
    data = buf.getvalue()
    tmp = cached.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(cached)
    return Response(
        data,
        media_type="audio/wav",
        headers={"X-Cache": "miss", "X-Audio-Seconds": f"{duration:.2f}", "X-Synth-Seconds": f"{elapsed:.2f}"},
    )
