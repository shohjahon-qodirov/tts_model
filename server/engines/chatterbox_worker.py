"""Uzbek Chatterbox engine, run as a separate process in its own venv.

Chatterbox needs torch 2.6 while CosyVoice is pinned to torch 2.3, so this model
lives in /data/venv-cb and the main API talks to it over localhost HTTP.

Model: Abduqayum/uzbek-tts-natural-speech-chatterbox (MIT), an Uzbek fine-tune
of ResembleAI/chatterbox (MIT). Only the T3 text-to-token model is fine-tuned;
the voice encoder and S3Gen vocoder come from the base model.

Run: CB_DIR=/data/models/cb python -m uvicorn server.engines.chatterbox_worker:app --port 8101
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import logging
import os
import re
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

BASE_DIR = Path(os.environ.get("CB_BASE_DIR", "/data/models/chatterbox-base"))
UZ_DIR = Path(os.environ.get("CB_UZ_DIR", "/data/models/uz-chatterbox"))
VOCAB_SIZE = 2454  # Chatterbox's multilingual grapheme vocabulary, used by the Uzbek fine-tune

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [chatterbox] %(message)s")
log = logging.getLogger("chatterbox")
app = FastAPI(title="Uzbek Chatterbox worker")
_lock = threading.Lock()
_state: dict = {}


def _load():
    import ctypes
    import gc

    from safetensors.torch import load_file
    from chatterbox.models.s3gen import S3Gen
    from chatterbox.models.t3 import T3
    from chatterbox.models.t3.modules.t3_config import T3Config
    from chatterbox.models.tokenizers import EnTokenizer
    from chatterbox.models.voice_encoder import VoiceEncoder
    from chatterbox.tts import ChatterboxTTS

    threads = int(os.environ.get("TORCH_THREADS", "0") or 0)
    if threads > 0:
        torch.set_num_threads(threads)
    t0 = time.time()
    # assign=True keeps the loaded (memory-mapped) tensors instead of copying them
    # into the freshly initialised ones, so each weight exists once in memory.
    ve = VoiceEncoder()
    hp = T3Config()
    hp.text_tokens_dict_size = VOCAB_SIZE
    t3 = T3(hp=hp)
    s3gen = S3Gen()
    gc.collect()
    ve.load_state_dict(load_file(BASE_DIR / "ve.safetensors"), assign=True)
    missing, _ = t3.load_state_dict(load_file(UZ_DIR / "t3_finetuned_merged.safetensors"), strict=False, assign=True)
    if missing:
        raise RuntimeError(f"Uzbek T3 weights incomplete: {missing[:5]}")
    missing, _ = s3gen.load_state_dict(load_file(BASE_DIR / "s3gen.safetensors"), strict=False, assign=True)
    tokenizer = EnTokenizer(str(UZ_DIR / "tokenizer.json"))
    engine = ChatterboxTTS(t3.eval(), s3gen.eval(), ve.eval(), tokenizer, "cpu", conds=None)
    _state["engine"] = engine
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass
    log.info("loaded in %.1fs, threads=%d", time.time() - t0, torch.get_num_threads())


@app.on_event("startup")
def startup() -> None:
    _load()


SECRET = os.environ.get("CB_SECRET", "")
VOICE_CACHE = Path(os.environ.get("CB_VOICE_CACHE", "/tmp/cb-voices"))


class SynthRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    voice_path: str | None = None  # same machine
    voice_b64: str | None = None  # separate container: the reference WAV itself
    seed: int = 1986
    exaggeration: float = Field(default=0.5, ge=0.25, le=2.0)
    cfg_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    temperature: float = Field(default=0.8, ge=0.05, le=2.0)
    threads: int | None = Field(default=None, ge=1, le=256)


def _chunks(text: str, max_chars: int = 140) -> list[str]:
    """Sentence-sized pieces: one generate() call is capped at 1000 speech tokens."""
    out: list[str] = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        sent = sent.strip()
        if not sent:
            continue
        while len(sent) > max_chars:
            cut = sent.rfind(",", 0, max_chars)
            if cut < max_chars // 3:
                cut = sent.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            out.append(sent[: cut + 1].strip())
            sent = sent[cut + 1 :].strip()
        if sent:
            out.append(sent)
    return out or [text]


def _trim(wav: np.ndarray, sr: int) -> np.ndarray:
    """Cut leading/trailing silence (Chatterbox often adds a tail)."""
    frame = int(0.02 * sr)
    if wav.size < frame * 3:
        return wav
    energy = np.sqrt(np.convolve(wav**2, np.ones(frame) / frame, mode="same"))
    thr = max(energy.max() * 0.02, 1e-4)
    idx = np.where(energy > thr)[0]
    if idx.size == 0:
        return wav
    start = max(0, idx[0] - frame * 2)
    end = min(wav.size, idx[-1] + frame * 4)
    return wav[start:end]


def _check_secret(request: Request) -> None:
    if SECRET and not hmac.compare_digest(request.headers.get("x-cb-secret", ""), SECRET):
        raise HTTPException(403, "forbidden")


def _voice_file(req: SynthRequest) -> str:
    if req.voice_b64:
        data = base64.b64decode(req.voice_b64)
        VOICE_CACHE.mkdir(parents=True, exist_ok=True)
        path = VOICE_CACHE / f"{hashlib.sha256(data).hexdigest()[:24]}.wav"
        if not path.exists():
            path.write_bytes(data)
        return str(path)
    if req.voice_path and Path(req.voice_path).exists():
        return req.voice_path
    raise HTTPException(400, "voice file not found")


@app.get("/health")
def health(request: Request):
    # The engine name lets the API find this worker on the Docker network.
    return {"ok": "engine" in _state, "engine": "chatterbox",
            "auth": not SECRET or hmac.compare_digest(request.headers.get("x-cb-secret", ""), SECRET)}


@app.post("/synth")
def synth(req: SynthRequest, request: Request):
    _check_secret(request)
    engine = _state.get("engine")
    if engine is None:
        raise HTTPException(503, "loading")
    voice_path = _voice_file(req)
    with _lock:
        if req.threads:
            torch.set_num_threads(req.threads)
        t0 = time.time()
        sr = engine.sr
        pieces: list[np.ndarray] = []
        gap = np.zeros(int(0.15 * sr), dtype=np.float32)
        engine.prepare_conditionals(voice_path, exaggeration=req.exaggeration)
        for i, chunk in enumerate(_chunks(req.text)):
            torch.manual_seed(req.seed + i)
            with torch.inference_mode():
                wav = engine.generate(
                    chunk,
                    exaggeration=req.exaggeration,
                    cfg_weight=req.cfg_weight,
                    temperature=req.temperature,
                    repetition_penalty=2.0,  # lower values can end sentences early (model card)
                )
            pieces.append(_trim(wav.squeeze().cpu().numpy().astype(np.float32), sr))
            pieces.append(gap)
        audio = np.concatenate(pieces[:-1]) if pieces else np.zeros(1, dtype=np.float32)
        elapsed = time.time() - t0
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
    log.info("chars=%d audio=%.2fs took=%.2fs", len(req.text), audio.size / sr, elapsed)
    return Response(buf.getvalue(), media_type="audio/wav",
                    headers={"X-Audio-Seconds": f"{audio.size / sr:.2f}", "X-Synth-Seconds": f"{elapsed:.2f}"})
