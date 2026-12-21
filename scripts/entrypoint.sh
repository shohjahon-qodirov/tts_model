#!/bin/sh
set -e
# Download models into the /models volume on first start only.
if [ ! -f "$MODELS_DIR/navoiy-tts/emotion_600h_joint.pt" ] || [ ! -f "$MODELS_DIR/CosyVoice2-0.5B/flow.pt" ]; then
    python /app/scripts/download_models.py
fi
exec uvicorn server.app:app --host 0.0.0.0 --port 8000 --workers 1
