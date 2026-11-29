"""Mastering: take a finished mix or bounce to a loudness target without clipping.

    audio, report = master(audio, sr, preset="warm", target_lufs=-14.0, ceiling_db=-1.0)

The audio is first brought to a fixed working level (-20 LUFS) so the compressor and saturator always see the same
amount of signal and their settings mean the same thing for every file. A preset's chain follows (EQ, glue
compressor, saturation, stereo width), then the gain needed to reach the target loudness goes into a look-ahead
true-peak limiter. The limiter takes some of that gain back, so the result is measured and the gain corrected
until the loudness lands on the target. The report states what was measured before and after and how hard the
limiter worked; if the target is too loud for the material it says so instead of quietly crushing it.

Presets are starting points for the ear, not final answers.
"""
from __future__ import annotations

import numpy as np

from .fx import apply_fx, validate_fx
from .loudness import integrated_lufs, measure

WORK_LUFS = -20.0

PRESETS = {
    "clean": {
        "description": "Transparent: low-cut, a slow gentle glue compressor, nothing else. Loudness and safety only.",
        "target_lufs": -14.0,
        "chain": [
            {"type": "eq", "bands": [{"type": "hp", "freq": 28}]},
            {"type": "compressor", "threshold_db": -20, "ratio": 2.0, "attack_ms": 30, "release_ms": 150, "knee_db": 8},
        ],
    },
    "warm": {
        "description": "Warm and rounded: a little low-mid weight, the top eased back, tape-style saturation, slow glue.",
        "target_lufs": -14.0,
        "chain": [
            {"type": "eq", "bands": [{"type": "hp", "freq": 28}, {"type": "low_shelf", "freq": 120, "gain_db": 1.0},
                                     {"type": "high_shelf", "freq": 6500, "gain_db": -1.5}]},
            {"type": "saturation", "drive_db": 4, "ref_db": -10, "bias": 0.08, "mix": 0.5},
            {"type": "compressor", "threshold_db": -21, "ratio": 2.2, "attack_ms": 28, "release_ms": 160, "knee_db": 8},
            {"type": "width", "width": 1.05},
        ],
    },
    "open": {
        "description": "Open and airy: presence and air lifted, wider sides, the lows kept centred.",
        "target_lufs": -14.0,
        "chain": [
            {"type": "eq", "bands": [{"type": "hp", "freq": 28}, {"type": "peak", "freq": 3200, "gain_db": 0.8, "q": 0.8},
                                     {"type": "high_shelf", "freq": 10000, "gain_db": 2.0}]},
            {"type": "compressor", "threshold_db": -20, "ratio": 2.0, "attack_ms": 25, "release_ms": 140, "knee_db": 8},
            {"type": "width", "width": 1.2, "bass_mono_hz": 140},
        ],
    },
    "heavy": {
        "description": "Loud and dense for trap and drill: firm compression, saturation, tight low end, a hotter target.",
        "target_lufs": -10.0,
        "chain": [
            {"type": "eq", "bands": [{"type": "hp", "freq": 25}, {"type": "low_shelf", "freq": 90, "gain_db": 1.0}]},
            {"type": "saturation", "drive_db": 6, "ref_db": -10, "bias": 0.05, "mix": 0.6},
            {"type": "compressor", "threshold_db": -24, "ratio": 3.0, "attack_ms": 20, "release_ms": 120, "knee_db": 6},
            {"type": "width", "width": 1.1, "bass_mono_hz": 120},
        ],
    },
}


def _as_stereo(audio):
    a = np.asarray(audio, dtype=np.float32)
    if a.ndim == 1:
        a = a[:, None]
    if a.shape[1] == 1:
        a = np.repeat(a, 2, axis=1)
    return a[:, :2]


def master(audio, sr, preset="clean", target_lufs=None, ceiling_db=-1.0, chain=None):
    """Return (audio, report). `chain` replaces the preset's effects (same format as a patch's fx list)."""
    if chain is None:
        if preset not in PRESETS:
            raise ValueError(f"unknown preset {preset!r}; choose from {', '.join(PRESETS)}")
        chain = PRESETS[preset]["chain"]
        if target_lufs is None:
            target_lufs = PRESETS[preset]["target_lufs"]
    validate_fx(chain, "master chain")
    if target_lufs is None:
        target_lufs = -14.0
    a = _as_stereo(audio)
    before = measure(a, sr)
    if not np.isfinite(before["lufs"]):
        raise ValueError("nothing to master: the audio is silent")
    work = a * np.float32(10.0 ** ((WORK_LUFS - before["lufs"]) / 20.0))
    shaped = apply_fx(work, chain, sr)
    shaped_lufs = integrated_lufs(shaped, sr)
    gain = float(target_lufs) - shaped_lufs
    limiter = {"type": "limiter", "ceiling_db": float(ceiling_db), "lookahead_ms": 5.0, "release_ms": 80.0}
    out, tries = shaped, 0
    for tries in range(1, 6):
        out = apply_fx(shaped, [{**limiter, "gain_db": max(-24.0, min(36.0, gain))}], sr)
        got = integrated_lufs(out, sr)
        if abs(got - target_lufs) <= 0.15:
            break
        gain += target_lufs - got
    after = measure(out, sr)
    boosted = shaped * np.float32(10.0 ** (gain / 20.0))
    loud = np.max(np.abs(boosted), axis=1) > 1e-3
    ratio = np.max(np.abs(out), axis=1)[loud] / np.max(np.abs(boosted), axis=1)[loud] if loud.any() else np.ones(1)
    max_reduction = float(-20.0 * np.log10(max(float(ratio.min()), 1e-6)))
    p99 = float(-20.0 * np.log10(max(float(np.percentile(ratio, 1.0)), 1e-6)))
    warnings = []
    if abs(after["lufs"] - target_lufs) > 0.5:
        warnings.append(f"reached {after['lufs']} LUFS, not {target_lufs}: the target is too loud for this material at this ceiling")
    if p99 > 6.0:
        warnings.append(f"the limiter is taking off more than {p99:.1f} dB on loud passages: expect pumping or a crushed sound")
    report = {"preset": preset if chain is PRESETS.get(preset, {}).get("chain") else "custom", "target_lufs": target_lufs,
              "ceiling_db": ceiling_db, "before": before, "after": after, "gain_into_limiter_db": round(gain, 2),
              "limiter_reduction_db": {"max": round(max_reduction, 1), "p99": round(p99, 1)}, "passes": tries,
              "warnings": warnings}
    return out, report
