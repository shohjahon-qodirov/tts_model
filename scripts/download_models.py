#!/usr/bin/env python3
"""Download the CosyVoice2-0.5B base model and the Navoiy TTS checkpoint.

Only the files needed for PyTorch inference are fetched (the TensorRT/ONNX
flow estimator exports are skipped), so the download is about 4-5 GB.
Files already present are not downloaded again.
"""
import os
from pathlib import Path

from huggingface_hub import snapshot_download

MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/models"))
BASE_REPO = os.environ.get("BASE_MODEL_REPO", "FunAudioLLM/CosyVoice2-0.5B")
BASE_REV = os.environ.get("BASE_MODEL_REVISION") or None
NAVOIY_REPO = os.environ.get("NAVOIY_REPO", "aisha-org/navoiy-tts")
NAVOIY_REV = os.environ.get("NAVOIY_REVISION") or None


def main() -> None:
    base_dir = MODELS_DIR / "CosyVoice2-0.5B"
    navoiy_dir = MODELS_DIR / "navoiy-tts"
    print(f"Downloading {BASE_REPO} -> {base_dir}", flush=True)
    snapshot_download(
        BASE_REPO,
        revision=BASE_REV,
        local_dir=base_dir,
        allow_patterns=[
            "cosyvoice2.yaml",
            "campplus.onnx",
            "speech_tokenizer_v2.onnx",
            "spk2info.pt",
            "llm.pt",
            "flow.pt",
            "hift.pt",
            "CosyVoice-BlankEN/*",
        ],
    )
    print(f"Downloading {NAVOIY_REPO} -> {navoiy_dir}", flush=True)
    snapshot_download(
        NAVOIY_REPO,
        revision=NAVOIY_REV,
        local_dir=navoiy_dir,
        allow_patterns=[
            "emotion_600h_joint.pt",
            "emotions_40h.json",
            "uztts/*",
            "demo/*",
            "LICENSE",
            "NOTICE",
        ],
    )
    print("Done.", flush=True)


if __name__ == "__main__":
    main()
