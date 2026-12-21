FROM python:3.10-slim-bookworm

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    COSYVOICE_DIR=/opt/CosyVoice MODELS_DIR=/models VOICES_DIR=/voices CACHE_DIR=/cache \
    HF_HUB_DISABLE_TELEMETRY=1 MALLOC_ARENA_MAX=2

RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential ffmpeg sox libsox-dev curl \
    && rm -rf /var/lib/apt/lists/*

# Upstream runtime pinned to the commit the Navoiy guide uses.
ARG COSYVOICE_COMMIT=074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc
RUN git clone https://github.com/FunAudioLLM/CosyVoice.git $COSYVOICE_DIR \
    && cd $COSYVOICE_DIR && git checkout $COSYVOICE_COMMIT \
    && git submodule update --init --recursive \
    && rm -rf .git

COPY requirements-cpu.txt /tmp/requirements-cpu.txt
# uv resolves this set quickly (pip 23 backtracks for a long time).
# openai-whisper's setup.py imports pkg_resources: build it with setuptools<81.
RUN pip install uv \
    && uv pip install --system "setuptools<81" wheel \
    && uv pip install --system --index-strategy unsafe-best-match \
        --no-build-isolation-package openai-whisper -r /tmp/requirements-cpu.txt

WORKDIR /app
COPY server/ /app/server/
COPY scripts/ /app/scripts/
RUN chmod +x /app/scripts/entrypoint.sh

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=600s \
    CMD curl -fs http://127.0.0.1:8000/health | grep -q '"ok":true' || exit 1
ENTRYPOINT ["/app/scripts/entrypoint.sh"]
