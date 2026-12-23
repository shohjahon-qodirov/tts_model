"""Build the extra built-in voices from the two CosyVoice prompt recordings (Apache-2.0).

Each one is the original speaker pitch-shifted (formants move too), which gives a
different-sounding, synthetic voice that belongs to no real person. Checked with
CAM++ speaker embeddings: every pair below has cosine similarity under 0.7.

Usage: python scripts/make_builtin_voices.py /path/to/CosyVoice
"""
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

asset = Path(sys.argv[1]) / "asset"
out = Path(__file__).resolve().parent.parent / "server" / "voices_builtin"
SPECS = {  # name: (source prompt, semitones)
    "malika": ("zero_shot_prompt.wav", 2.5),
    "gulnora": ("zero_shot_prompt.wav", -2.0),
    "sardor": ("cross_lingual_prompt.wav", -2.5),
    "jasur": ("cross_lingual_prompt.wav", 2.0),
}
for name, (src, steps) in SPECS.items():
    y, sr = librosa.load(asset / src, sr=None)
    z = librosa.effects.pitch_shift(y, sr=sr, n_steps=steps, res_type="soxr_hq")
    sf.write(out / f"{name}.wav", z / np.abs(z).max() * 0.9, sr, subtype="PCM_16")
    print(name)
