#!/usr/bin/env python3
"""Synthesize an amapiano sub bass, one sample per key, three velocity layers, into datasets/clean/synth-amapiano/sub/.

    python3 -I sample-mapping/synth_sub.py --datasets datasets

A sine with a little second and third harmonic (locked to the fundamental, so nothing beats), soft-clipped for
warmth. Layer 1 is round and clean, layer 2 has a short pitch drop at the start and more bite, layer 3 is driven
and has a soft click. Each note decays over several seconds, so a held key keeps sounding. Every key is its own
recording, so nothing is re-pitched, and the sounds are our own: nothing in them comes from a sample pack.
Deterministic: the same command writes the same files.
"""
import argparse
import os

import numpy as np
import soundfile as sf

SR = 44100
LOW, HIGH = 21, 60                      # A0 to C4
LAYERS = {   # pitch drop at the start (fraction of f), harmonic weights, drive, click level
    1: {"drop": 0.00, "h": (1.0, 0.18, 0.05), "drive": 1.1, "click": 0.0},
    2: {"drop": 0.05, "h": (1.0, 0.30, 0.10), "drive": 2.0, "click": 0.0},
    3: {"drop": 0.09, "h": (1.0, 0.40, 0.18), "drive": 3.2, "click": 0.05},
}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(midi):
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


def sub_note(midi, layer, dur=6.0, sr=SR):
    p = LAYERS[layer]
    f = 440.0 * 2.0 ** ((midi - 69) / 12.0)
    t = np.arange(int(dur * sr)) / sr
    freq = f * (1.0 + p["drop"] * np.exp(-t / 0.03))
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    x = sum(w * np.sin((i + 1) * phase) for i, w in enumerate(p["h"]))
    x = np.tanh(p["drive"] * x) / np.tanh(p["drive"])
    if p["click"]:
        rng = np.random.default_rng(midi * 10 + layer)
        n = rng.standard_normal(len(t))
        lp = np.convolve(n, np.ones(40) / 40, mode="same")          # a dull tick, about 500 Hz and down
        x = x + p["click"] * lp / np.max(np.abs(lp)) * np.exp(-t / 0.006)
    env = np.minimum(t / 0.004, 1.0) * np.exp(-t / 3.0)
    env[-int(0.05 * sr):] *= np.linspace(1.0, 0.0, int(0.05 * sr))   # end at zero
    x = x * env
    return (0.7 * x / np.max(np.abs(x))).astype(np.float32)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--datasets", default="datasets")
    ap.add_argument("--pack", default="synth-amapiano")
    args = ap.parse_args()
    out = os.path.join(args.datasets, "clean", args.pack, "sub")
    os.makedirs(out, exist_ok=True)
    n = 0
    for midi in range(LOW, HIGH + 1):
        for layer in LAYERS:
            sf.write(os.path.join(out, f"sub_{note_name(midi)}_v{layer}.wav"), sub_note(midi, layer), SR, subtype="PCM_16")
            n += 1
    print(f"wrote {n} files to {out}")


if __name__ == "__main__":
    main()
