#!/bin/sh
# Install the second model (Uzbek Chatterbox) in the background: its own venv
# (torch 2.6) and ~4 GB of weights. Runs after the API is up; the API offers the
# model once $DATA/venv-cb/.ready exists. Safe to rerun.
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DATA="${DATA_DIR:-/data}"
VENV="$DATA/venv-cb"
REQ_HASH="$(sha256sum "$SRC/requirements-cb.txt" | cut -c1-16)"
if [ -f "$VENV/.ready" ] && [ "$(cat "$VENV/.ready")" = "$REQ_HASH" ]; then
    echo "[chatterbox] already installed"; exit 0
fi
echo "[chatterbox] installing python packages"
rm -rf "$VENV"
export UV_CACHE_DIR="$DATA/uv-cache"
python3 -m uv --version >/dev/null 2>&1 || python3 -m pip install -q --no-cache-dir uv
python3 -m uv venv -q -p python3 "$VENV"
python3 -m uv pip install -q -p "$VENV/bin/python" --index-strategy unsafe-best-match -r "$SRC/requirements-cb.txt"
echo "[chatterbox] downloading weights"
"$DATA/venv/bin/python" - <<PY
from huggingface_hub import hf_hub_download
for repo, files, d in [
    ("ResembleAI/chatterbox", ["ve.safetensors", "s3gen.safetensors"], "$DATA/models/chatterbox-base"),
    ("Abduqayum/uzbek-tts-natural-speech-chatterbox", ["t3_finetuned_merged.safetensors", "tokenizer.json"], "$DATA/models/uz-chatterbox"),
]:
    for f in files:
        hf_hub_download(repo, f, local_dir=d)
PY
echo "$REQ_HASH" > "$VENV/.ready"
echo "[chatterbox] ready"
