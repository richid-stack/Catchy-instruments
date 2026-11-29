"""Loudness and peak measurement the way broadcast and streaming services do it (ITU-R BS.1770-4).

    measure(audio, sr) -> {"lufs": integrated loudness, "momentary_max_lufs", "sample_peak_db", "true_peak_db",
                           "rms_db", "crest_db", "seconds"}

Integrated loudness is K-weighted (a shelf that lifts the highs, a high-pass that drops the lows, as the ear hears),
measured in 400 ms blocks with 75% overlap, then gated: blocks under -70 LUFS are ignored, and so are blocks more
than 10 LU under the average of the rest, so silence and quiet tails do not pull the number down. A 1 kHz sine at
-23 dBFS in both channels reads -23.0 LUFS. True peak is the highest level of the signal after 4x oversampling,
which is what a converter reconstructs between the samples.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import lfilter, resample_poly

ABS_GATE = -70.0
REL_GATE = -10.0


def _k_weighting(sr):
    """The two filter stages of BS.1770 as (b, a) pairs for any sample rate (the standard gives 48 kHz values only)."""
    f0, gain_db, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / sr)
    vh = 10.0 ** (gain_db / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    shelf = ([(vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0],
             [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0])
    f0, q = 38.13547087602444, 0.5003270373238773
    k = math.tan(math.pi * f0 / sr)
    a0 = 1.0 + k / q + k * k
    high_pass = ([1.0, -2.0, 1.0], [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0])
    return shelf, high_pass


def k_weighted(audio, sr):
    shelf, high_pass = _k_weighting(sr)
    y = lfilter(*shelf, np.asarray(audio, dtype=np.float64), axis=0)
    return lfilter(*high_pass, y, axis=0)


def _block_loudness(audio, sr):
    """Mean-square power (summed over channels) of each 400 ms block, hopping 100 ms."""
    z = k_weighted(audio, sr) ** 2
    size, hop = int(round(0.4 * sr)), int(round(0.1 * sr))
    if z.shape[0] < size:
        return np.array([z.sum(axis=1).mean()]) if z.shape[0] else np.zeros(0)
    csum = np.concatenate([np.zeros((1, z.shape[1])), np.cumsum(z, axis=0)])
    starts = np.arange(0, z.shape[0] - size + 1, hop)
    return ((csum[starts + size] - csum[starts]) / size).sum(axis=1)


def _lufs(power):
    return -0.691 + 10.0 * np.log10(np.maximum(power, 1e-12))


def integrated_lufs(audio, sr):
    power = _block_loudness(audio, sr)
    if power.size == 0:
        return float("-inf")
    keep = power[_lufs(power) > ABS_GATE]
    if keep.size == 0:
        return float("-inf")
    relative = _lufs(keep.mean()) + REL_GATE
    keep = keep[_lufs(keep) > relative]
    return float(_lufs(keep.mean())) if keep.size else float("-inf")


def true_peak_db(audio, sr):
    a = np.asarray(audio, dtype=np.float32)
    if a.size == 0:
        return float("-inf")
    up = resample_poly(a, 4, 1, axis=0)
    return float(20.0 * math.log10(max(float(np.abs(up).max()), 1e-9)))


def measure(audio, sr):
    a = np.asarray(audio, dtype=np.float32)
    if a.ndim == 1:
        a = a[:, None]
    power = _block_loudness(a, sr)
    sample_peak = float(20.0 * math.log10(max(float(np.abs(a).max()) if a.size else 0.0, 1e-9)))
    rms = float(10.0 * math.log10(max(float(np.mean(a.astype(np.float64) ** 2)), 1e-12)))
    tp = true_peak_db(a, sr)
    return {"lufs": round(integrated_lufs(a, sr), 2),
            "momentary_max_lufs": round(float(_lufs(power.max())) if power.size else float("-inf"), 2),
            "sample_peak_db": round(sample_peak, 2), "true_peak_db": round(tp, 2),
            "rms_db": round(rms, 2), "crest_db": round(tp - rms, 2), "seconds": round(a.shape[0] / sr, 2)}
