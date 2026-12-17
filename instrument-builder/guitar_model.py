#!/usr/bin/env python3
"""A guitar made by physical modelling, turned into an ordinary sampled instrument.

Our guitar patches are notes cut out of loops: about a fifth of a second long, so a held guitar note dies at once. This makes real
sustain: every note of a nylon-string guitar is computed as a plucked string and written out as a long sample (3 to 8 seconds, with
its natural decay), three dynamic layers and two round robins per key, and an instrument file that the engine and the player load
like any other. Nothing in it comes from a recording, so it is ours to give away.

    python3 -I instrument-builder/guitar_model.py build --samples datasets/generated/guitar-model \\
        --instrument generated-instruments/shared/guitar-model/instrument.json

The string is the Karplus-Strong loop in its extended form (Jaffe and Smith): a delay line one period long whose loop filter lets the
highs die faster than the lows, fed with a burst of noise that has the pick position's comb notch and a brightness that follows how
hard the string was plucked. Two slightly detuned strings of different decay stand for the two directions a string can swing
(the double decay of a real guitar note, and its slow beating). The result goes through the resonances of a guitar body, with a
little pick noise and finger thump. The loop is computed one period at a time with numpy, so a note takes a fraction of a second.

I cannot hear it. The tests measure what can be measured (pitch, decay time, level, no clipping); only an ear can say whether it is
a good guitar, so the amount of body, brightness and noise are plain numbers at the top of this file.
"""
import argparse
import concurrent.futures
import json
import math
import os

import numpy as np
import soundfile as sf
from scipy.signal import fftconvolve, lfilter

SR = 44100
OPEN = (40, 45, 50, 55, 59, 64)                  # E2 A2 D3 G3 B3 E4, low string first
KEY_LO, KEY_HI = 38, 88                          # D2 to E6
LAYERS = ((1, 52, 34), (53, 96, 76), (97, 127, 118))   # velocity range of the layer, and the pluck strength it is made with
ROUND_ROBINS = 2
TARGET_DB = -18.0                                # every sample is levelled here; the engine's velocity curve gives the dynamics

# the tone, in numbers to turn when it is judged by ear
T60_LOW = 6.2                                    # seconds for the low E to fall 60 dB (a 20 dB drop in about two seconds)
T60_SLOPE = -0.55                                # higher notes die faster: T60 = T60_LOW * (f / 82.4) ** slope
BRIGHT_RATIO = 14.0                              # the partial at 2 kHz (or the fifth) lasts this many times shorter than the fundamental
PLUCK_POS = 0.17                                 # distance of the pluck from the bridge, as a fraction of the string
PICK_FC = (1400.0, 6600.0)                       # brightness of the pluck, soft and hard (a low-pass cut-off, Hz)
SECOND_STRING = (0.30, 1.5, 1.1)                 # weight, decay time factor and detune (cents) of the second direction of swing
BODY_DRY = 0.30                                  # how much of the bare string stays beside the body's sound
CLICK = 0.07                                     # pick/finger noise, as a fraction of the loudest part of the note
BODY_MODES = (                                   # frequency Hz, Q, gain: air, top plate, back and the higher plate modes of a classical guitar
    (98, 11, 1.00), (196, 17, 0.95), (290, 20, 0.55), (395, 24, 0.45), (470, 26, 0.38), (560, 28, 0.30), (690, 30, 0.30),
    (830, 32, 0.22), (1050, 34, 0.22), (1380, 36, 0.16), (1700, 38, 0.12), (2300, 40, 0.10), (3100, 42, 0.07))


def hz(key):
    return 440.0 * 2.0 ** ((key - 69.0) / 12.0)


def t60_of(f0):
    return min(8.0, T60_LOW * (f0 / 82.41) ** T60_SLOPE)


def string_loop(x, f0, t60, n, sr=SR, ratio=BRIGHT_RATIO, min_sigma=0.65):
    """n samples of a plucked string: y[i] = x[i] + sum_j c_j y[i - P - j], computed a block at a time.

    The loop filter is a Gaussian-shaped smoothing kernel (a low-pass whose width follows the pitch). Its centre is shifted by the fraction
    of a sample that the period does not hold, which tunes the string. Its width is set so that the fundamental dies in `t60` seconds and the
    partial at 2 kHz (or the fifth harmonic, for high notes) `ratio` times faster."""
    d = sr / f0
    p = int(round(d))
    delta = d - p
    w1 = 2 * math.pi * f0 / sr
    w_ref = 2 * math.pi * max(2000.0, 5 * f0) / sr
    base = 6.908 / (t60 * f0)                                          # amplitude lost per period by the fundamental
    sigma2 = 2 * base * (ratio - 1) / max(w_ref ** 2 - w1 ** 2, 1e-9)
    sigma2 = min(max(sigma2, min_sigma ** 2), 1.8 * base / w1 ** 2)    # never more damping than the fundamental's own loss
    sigma = math.sqrt(sigma2)
    half = max(2, int(math.ceil(3 * sigma + abs(delta))))
    j = np.arange(-half, half + 1)
    c = np.exp(-((j - delta) ** 2) / (2 * sigma2))
    c /= c.sum()
    gain1 = abs(np.sum(c * np.exp(-1j * j * w1)))
    c *= math.exp(-base) / max(gain1, 1e-6)                            # the fundamental's loop gain is exactly what t60 asks for
    block = p - half
    pad = p + half + 2
    y = np.zeros(pad + n)
    m = min(len(x), n)
    y[pad:pad + m] = x[:m]
    for start in range(0, n, block):
        end = min(start + block, n)
        acc = y[pad + start:pad + end]
        for jj, cj in zip(j, c):
            lag = p + int(jj)
            acc += cj * y[pad + start - lag:pad + end - lag]
    return y[pad:]


def excitation(rng, period, strength):
    """The shape the string is let go in: noise, softened by how hard it was plucked, with the notch the pluck position puts in."""
    x = rng.uniform(-1.0, 1.0, period)
    fc = PICK_FC[0] + (PICK_FC[1] - PICK_FC[0]) * (strength / 127.0) ** 1.3
    a = math.exp(-2 * math.pi * fc / SR)
    x = lfilter([1 - a], [1, -a], x)
    x -= x.mean()
    m = max(1, int(round(PLUCK_POS * period)))
    shaped = x.copy()
    shaped[m:] -= x[:-m]
    return shaped / (np.abs(shaped).max() + 1e-9)


_BODY = None


def body_ir(sr=SR, length_s=0.4):
    """The body as a sum of ringing resonances (fixed phases, so it is the same every time)."""
    global _BODY
    if _BODY is None:
        rng = np.random.default_rng(12345)
        t = np.arange(int(length_s * sr)) / sr
        ir = np.zeros_like(t)
        for f, q, g in BODY_MODES:
            tau = q / (math.pi * f)
            ir += g * np.exp(-t / tau) * np.sin(2 * math.pi * f * t + rng.uniform(0, 2 * math.pi))
        _BODY = ir / (np.abs(ir).max() + 1e-9)
    return _BODY


def measure_f0(y, f_guess, sr=SR):
    """Pitch of a note from the peak of its spectrum (parabola through the peak, on a log scale)."""
    a, b = int(0.06 * sr), min(len(y), int(0.9 * sr))
    seg = y[a:b] * np.hanning(b - a)
    nfft = 1 << int(math.ceil(math.log2(len(seg) * 8)))
    mag = np.abs(np.fft.rfft(seg, nfft))
    lo, hi = int(f_guess * 0.97 * nfft / sr), int(f_guess * 1.03 * nfft / sr) + 1
    k = lo + int(np.argmax(mag[lo:hi]))
    l, c, r = np.log(mag[k - 1] + 1e-12), np.log(mag[k] + 1e-12), np.log(mag[k + 1] + 1e-12)
    off = 0.5 * (l - r) / (l - 2 * c + r) if (l - 2 * c + r) != 0 else 0.0
    return (k + off) * sr / nfft


def pluck(key, strength, rr=0, sr=SR):
    """One note of the guitar: a float32 mono array that rings until it has died away."""
    f0 = hz(key)
    t60 = t60_of(f0)
    n = int((min(t60 * 1.05, 8.0) + 0.6) * sr)
    rng = np.random.default_rng(1000 * key + 7 * strength + 100003 * rr)
    p = int(round(sr / f0))
    w2, t2, cents = SECOND_STRING
    s1 = string_loop(excitation(rng, p, strength), f0, t60, n, sr)
    f2 = f0 * 2.0 ** (cents / 1200.0)
    s2 = string_loop(excitation(rng, int(round(sr / f2)), strength), f2, t60 * t2, n, sr)
    string = (1.0 - w2) * s1 / (np.abs(s1).max() + 1e-9) + w2 * s2 / (np.abs(s2).max() + 1e-9)
    wet = fftconvolve(string, body_ir(sr))[:n]
    wet *= np.abs(string).max() / (np.abs(wet).max() + 1e-9)
    out = BODY_DRY * string + (1.0 - BODY_DRY) * wet
    peak = np.abs(out).max()
    # pick and finger noise: a few milliseconds of brightened noise, and a soft low thump
    k = int(0.008 * sr)
    click = rng.uniform(-1, 1, k) * np.exp(-np.arange(k) / (0.0022 * sr))
    click = np.diff(np.concatenate([[0.0], click]))
    out[:k] += CLICK * peak * (0.4 + 0.6 * strength / 127.0) * click
    kt = int(0.05 * sr)
    tt = np.arange(kt) / sr
    out[:kt] += 0.05 * peak * np.sin(2 * math.pi * 105 * tt) * np.exp(-tt / 0.012)
    fade = int(0.04 * sr)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out.astype(np.float32)


def level_db(y, sr=SR, window_s=0.4):
    seg = y[: int(window_s * sr)]
    return 20 * math.log10(float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) + 1e-12)


def make_sample(args):
    key, layer, rr, folder = args
    lv, hv, strength = LAYERS[layer]
    y = pluck(key, strength, rr)
    y *= 10 ** ((TARGET_DB - level_db(y)) / 20.0)
    peak = float(np.abs(y).max())
    if peak > 0.98:
        y *= 0.98 / peak
    name = f"nylon_{key}_v{layer + 1}_rr{rr + 1}.wav"
    sf.write(os.path.join(folder, name), y, SR, subtype="PCM_24")
    f_meas = measure_f0(y, hz(key))
    return {"s": None, "name": name, "lk": key, "hk": key, "lv": lv, "hv": hv, "root": round(69 + 12 * math.log2(f_meas / 440.0), 3),
            "g": 0.0, "st": 0.0, "rr": [rr + 1, ROUND_ROBINS], "rl": 0.0}


def build(samples_dir, instrument_path, rel_root, workers=None):
    os.makedirs(samples_dir, exist_ok=True)
    jobs = [(key, layer, rr, samples_dir) for key in range(KEY_LO, KEY_HI + 1) for layer in range(len(LAYERS)) for rr in range(ROUND_ROBINS)]
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
        zones = list(pool.map(make_sample, jobs, chunksize=6))
    for z in zones:
        z["s"] = f"{rel_root}/{z.pop('name')}"
    zones.sort(key=lambda z: (z["lk"], z["lv"], z["rr"][0]))
    patch = {
        "id": "nylon", "name": "Nylon Classic",
        "note": "A classical guitar played with the fingers: warm and round, notes that ring for seconds and die away the way a plucked string does.",
        "voice": {"attack_s": 0.002, "release_s": 0.22, "gain_db": 0.0, "dynamic_range_db": 24, "velocity_curve": 1.15, "lowpass_hz": None,
                  "highpass_hz": 60, "loop_decay_s": None, "extend_semitones": 3},
        "fx": [{"type": "eq", "bands": [{"type": "hp", "freq": 65}, {"type": "peak", "freq": 260, "gain_db": -1.0, "q": 0.9},
                                        {"type": "high_shelf", "freq": 5500, "gain_db": -1.5, "slope": 0.8}]},
               {"type": "reverb", "decay_s": 1.3, "predelay_ms": 10, "damping": 0.5, "mix": 0.16, "low_cut_hz": 160, "high_cut_hz": 9000, "width": 0.7}],
        "output_db": 0.0, "zones": zones}
    manifest = {"format": "catchy-instrument/1", "name": "Guitar Model (Catchy)", "genre": "shared", "type": "guitar",
                "description": "A guitar made by physical modelling (a plucked string, a guitar body and the noise of the pick), written out as long samples with their natural decay.",
                "default_patch": "nylon", "distributable": True,
                "credits": [{"pack": "guitar_model.py", "tier": "generated", "license": "made by code in this repository; no recordings", "attribution": "Catchy"}],
                "patches": [patch]}
    os.makedirs(os.path.dirname(os.path.abspath(instrument_path)), exist_ok=True)
    with open(instrument_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--samples", required=True, help="folder for the sample files (under the datasets folder)")
    b.add_argument("--instrument", required=True, help="where to write the instrument file")
    b.add_argument("--datasets", default="datasets", help="the datasets folder the sample paths are relative to")
    b.add_argument("--workers", type=int, default=None)
    a = ap.parse_args()
    rel = os.path.relpath(os.path.abspath(a.samples), os.path.abspath(a.datasets)).replace(os.sep, "/")
    if rel.startswith(".."):
        raise SystemExit("--samples must be inside the datasets folder")
    m = build(a.samples, a.instrument, rel, a.workers)
    print(f"{len(m['patches'][0]['zones'])} samples in {a.samples}, instrument {a.instrument}")


if __name__ == "__main__":
    main()
