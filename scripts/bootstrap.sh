#!/bin/sh
# Start Navoiy TTS inside a stock python:3.10-slim-bookworm container.
# Used where a custom image cannot be built (e.g. the server panel only runs
# official Docker Hub images). Everything heavy lives in /data, so restarts
# reuse the CosyVoice checkout, the venv and the models.
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DATA="${DATA_DIR:-/data}"
export COSYVOICE_DIR="$DATA/CosyVoice" MODELS_DIR="$DATA/models" CACHE_DIR="$DATA/cache"
export VOICES_DIR="${VOICES_DIR:-$DATA/voices}" HF_HUB_DISABLE_TELEMETRY=1 PYTHONUNBUFFERED=1
# Fewer glibc malloc arenas: less fragmentation, helps fit in a 4 GB limit.
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export TOKENS_FILE="${TOKENS_FILE:-$DATA/tokens.json}"
export CB_PYTHON="$DATA/venv-cb/bin/python" CB_READY="$DATA/venv-cb/.ready"
export CB_BASE_DIR="$DATA/models/chatterbox-base" CB_UZ_DIR="$DATA/models/uz-chatterbox"
COSYVOICE_COMMIT=074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc
mkdir -p "$DATA" "$CACHE_DIR" "$VOICES_DIR"
rm -rf /root/.cache/pip  # left over from earlier pip-based runs

# The first run takes 15-30 minutes. Answer on the API port meanwhile, so
# whatever supervises the container (the panel waits for the port) sees it alive.
mkdir -p /tmp/status && echo '{"ok":false,"status":"installing"}' > /tmp/status/health
python3 -m http.server 8000 --directory /tmp/status >/dev/null 2>&1 &
PLACEHOLDER_PID=$!

if [ "$ROLE" = "chatterbox" ]; then
    # Second container: only the Chatterbox worker (always loaded), reached by the API over the Docker network.
    echo "[bootstrap] role: chatterbox"
    apt-get update -qq && apt-get install -y -qq --no-install-recommends build-essential >/dev/null
    DATA_DIR="$DATA" sh "$SRC/scripts/setup_chatterbox.sh"
    kill "$PLACEHOLDER_PID" 2>/dev/null || true
    wait "$PLACEHOLDER_PID" 2>/dev/null || true
    cd "$SRC"
    exec "$DATA/venv-cb/bin/python" -m uvicorn server.engines.chatterbox_worker:app --host 0.0.0.0 --port 8000 --log-level warning
fi

echo "[bootstrap] system packages"
apt-get update -qq && apt-get install -y -qq --no-install-recommends git build-essential ffmpeg sox >/dev/null

if [ ! -f "$COSYVOICE_DIR/.navoiy-commit" ] || [ "$(cat "$COSYVOICE_DIR/.navoiy-commit")" != "$COSYVOICE_COMMIT" ]; then
    echo "[bootstrap] CosyVoice $COSYVOICE_COMMIT"
    rm -rf "$COSYVOICE_DIR"
    git clone -q https://github.com/FunAudioLLM/CosyVoice.git "$COSYVOICE_DIR"
    (cd "$COSYVOICE_DIR" && git checkout -q "$COSYVOICE_COMMIT" && git submodule update -q --init --recursive)
    echo "$COSYVOICE_COMMIT" > "$COSYVOICE_DIR/.navoiy-commit"
fi

REQ_HASH="$(sha256sum "$SRC/requirements-cpu.txt" | cut -c1-16)"
if [ ! -f "$DATA/venv/.req-$REQ_HASH" ]; then
    echo "[bootstrap] python packages (first run takes several minutes)"
    rm -rf "$DATA/venv"
    # uv instead of pip: pip 23's resolver backtracks for a long time on this set.
    python3 -m pip install -q --no-cache-dir uv
    export UV_CACHE_DIR="$DATA/uv-cache"
    python3 -m uv venv -q -p python3 "$DATA/venv"
    python3 -m uv pip install -p "$DATA/venv/bin/python" "setuptools<81" wheel
    # openai-whisper's setup.py imports pkg_resources: build it with the venv's old setuptools.
    python3 -m uv pip install -p "$DATA/venv/bin/python" --index-strategy unsafe-best-match \
        --no-build-isolation-package openai-whisper -r "$SRC/requirements-cpu.txt"
    touch "$DATA/venv/.req-$REQ_HASH"
fi

if [ ! -f "$MODELS_DIR/navoiy-tts/emotion_600h_joint.pt" ] || [ ! -f "$MODELS_DIR/CosyVoice2-0.5B/flow.pt" ]; then
    echo "[bootstrap] downloading models (~5.7 GB)"
    "$DATA/venv/bin/python" "$SRC/scripts/download_models.py"
fi

# Panel login: PANEL_PASSWORD from the environment, or one generated once and kept in /data.
if [ -z "$PANEL_PASSWORD" ]; then
    export PANEL_PASSWORD_FILE="$DATA/panel-password"
    if [ ! -s "$PANEL_PASSWORD_FILE" ]; then
        python3 -c "import secrets;print(secrets.token_urlsafe(12))" > "$PANEL_PASSWORD_FILE"
        chmod 600 "$PANEL_PASSWORD_FILE"
        echo "[bootstrap] panel login created: ${PANEL_USER:-admin} / $(cat "$PANEL_PASSWORD_FILE")"
    fi
fi

# The second model installs in the background; the panel shows it as "installing" until done.
if [ "$CB_REMOTE" != "1" ]; then
    (DATA_DIR="$DATA" sh "$SRC/scripts/setup_chatterbox.sh" 2>&1 | tee "$DATA/chatterbox-setup.log") &
fi

echo "[bootstrap] starting API"
kill "$PLACEHOLDER_PID" 2>/dev/null || true
wait "$PLACEHOLDER_PID" 2>/dev/null || true
cd "$SRC"
exec "$DATA/venv/bin/uvicorn" server.app:app --host 0.0.0.0 --port 8000 --workers 1
