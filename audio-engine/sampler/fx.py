"""Effects a patch can put on its output: EQ, tape-style saturation, tape wow and flutter, chorus, tremolo
and auto-pan, ping-pong delay, reverb, stereo width, a glue compressor and a brickwall limiter.

A patch lists its effects in order, for example

    "fx": [{"type": "eq", "bands": [{"type": "hp", "freq": 80}, {"type": "high_shelf", "freq": 4000, "gain_db": -3}]},
           {"type": "saturation", "drive_db": 5},
           {"type": "chorus", "mix": 0.35},
           {"type": "delay", "time_ms": 430, "feedback": 0.35, "mix": 0.25},
           {"type": "reverb", "decay_s": 2.2, "mix": 0.5}]

`validate_fx` checks the list (unknown types or parameters, values out of range) so a typo is an
error instead of a silently dry sound. `tail_seconds` says how long the effects ring on after the
last note, so the engine can leave room for them. `apply_fx` processes a (frames, 2) float32 array.

Everything is deterministic: the reverb's noise comes from a seed, so the same instrument renders
the same audio every time.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import fftconvolve, resample_poly, sosfilt

KINDS = ("eq", "saturation", "chorus", "delay", "reverb", "width", "compressor", "limiter", "tremolo", "tape")
BAND_TYPES = ("hp", "lp", "peak", "low_shelf", "high_shelf", "notch")

# parameter -> (low, high); the type name is always allowed
_RANGES = {
    "eq": {"bands": None},
    "saturation": {"drive_db": (0.0, 30.0), "ref_db": (-40.0, 0.0), "bias": (-0.5, 0.5), "mix": (0.0, 1.0)},
    "chorus": {"rate_hz": (0.05, 5.0), "depth_ms": (0.1, 10.0), "delay_ms": (3.0, 40.0), "mix": (0.0, 1.0),
               "voices": (1, 4)},
    "delay": {"time_ms": (20.0, 2000.0), "feedback": (0.0, 0.9), "mix": (0.0, 1.0), "lowpass_hz": (500.0, 18000.0),
              "highpass_hz": (20.0, 2000.0), "pingpong": None},
    "reverb": {"decay_s": (0.1, 10.0), "predelay_ms": (0.0, 200.0), "damping": (0.0, 1.0), "mix": (0.0, 2.0),
               "low_cut_hz": (20.0, 1000.0), "high_cut_hz": (1000.0, 20000.0), "width": (0.0, 1.0),
               "early": (0.0, 2.0), "seed": (0, 2 ** 31 - 1)},
    "width": {"width": (0.0, 2.5), "bass_mono_hz": (20.0, 400.0)},
    "compressor": {"threshold_db": (-60.0, 0.0), "ratio": (1.0, 20.0), "attack_ms": (0.1, 200.0),
                   "release_ms": (5.0, 2000.0), "knee_db": (0.0, 24.0), "makeup_db": (-12.0, 24.0)},
    "limiter": {"ceiling_db": (-12.0, 0.0), "lookahead_ms": (1.0, 20.0), "release_ms": (10.0, 1000.0),
                "gain_db": (-24.0, 36.0), "true_peak": None},
    "tremolo": {"rate_hz": (0.1, 14.0), "depth": (0.0, 1.0), "pan": (0.0, 1.0)},
    "tape": {"wow_cents": (0.0, 60.0), "wow_hz": (0.1, 2.0), "flutter_cents": (0.0, 30.0), "flutter_hz": (3.0, 16.0),
             "drift_cents": (0.0, 40.0), "mix": (0.0, 1.0), "seed": (0, 2 ** 31 - 1)},
}
_BAND_RANGES = {"freq": (10.0, 20000.0), "gain_db": (-24.0, 24.0), "q": (0.1, 20.0), "slope": (0.2, 2.0)}


def _check_numbers(fx, where, ranges, allowed_extra=("type",)):
    for key, val in fx.items():
        if key in allowed_extra:
            continue
        if key not in ranges:
            raise ValueError(f"{where}: unknown parameter {key!r}")
        rng = ranges[key]
        if rng is None:
            continue
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not rng[0] <= val <= rng[1]:
            raise ValueError(f"{where}: {key} must be a number from {rng[0]} to {rng[1]}")


def validate_fx(chain, where="fx"):
    """Raise ValueError if the effect list is malformed. Returns the list."""
    if not isinstance(chain, list):
        raise ValueError(f"{where}: must be a list")
    if len(chain) > 16:
        raise ValueError(f"{where}: at most 16 effects")
    for i, fx in enumerate(chain):
        w = f"{where}[{i}]"
        if not isinstance(fx, dict) or fx.get("type") not in KINDS:
            raise ValueError(f"{w}: type must be one of {', '.join(KINDS)}")
        kind = fx["type"]
        _check_numbers(fx, w, _RANGES[kind])
        if kind == "eq":
            bands = fx.get("bands")
            if not isinstance(bands, list) or not bands or len(bands) > 12:
                raise ValueError(f"{w}: eq needs 1 to 12 bands")
            for j, b in enumerate(bands):
                bw = f"{w}.bands[{j}]"
                if not isinstance(b, dict) or b.get("type") not in BAND_TYPES:
                    raise ValueError(f"{bw}: type must be one of {', '.join(BAND_TYPES)}")
                if "freq" not in b:
                    raise ValueError(f"{bw}: needs freq")
                _check_numbers(b, bw, _BAND_RANGES)
        for flag in ("pingpong", "true_peak"):
            if flag in fx and not isinstance(fx[flag], bool):
                raise ValueError(f"{w}: {flag} must be true or false")
    return chain


def filter_fx(chain, kinds):
    """Keep only the effects whose type is in `kinds` (None keeps all, an empty set drops all)."""
    if kinds is None:
        return list(chain)
    return [fx for fx in chain if fx["type"] in kinds]


# ---------------------------------------------------------------- EQ
def biquad(kind, freq, sr, gain_db=0.0, q=0.707, slope=1.0):
    """One RBJ cookbook biquad as a second-order section [b0 b1 b2 1 a1 a2]."""
    f0 = min(float(freq), 0.49 * sr)
    w0 = 2.0 * math.pi * f0 / sr
    cw, sw = math.cos(w0), math.sin(w0)
    A = 10.0 ** (gain_db / 40.0)
    if kind in ("lp", "hp", "peak", "notch"):
        alpha = sw / (2.0 * q)
    else:
        alpha = sw / 2.0 * math.sqrt(max((A + 1.0 / A) * (1.0 / slope - 1.0) + 2.0, 0.0))
    if kind == "lp":
        b, a = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2], [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "hp":
        b, a = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2], [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "notch":
        b, a = [1.0, -2 * cw, 1.0], [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "peak":
        b, a = [1 + alpha * A, -2 * cw, 1 - alpha * A], [1 + alpha / A, -2 * cw, 1 - alpha / A]
    else:
        s = 2.0 * math.sqrt(A) * alpha
        if kind == "low_shelf":
            b = [A * ((A + 1) - (A - 1) * cw + s), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - s)]
            a = [(A + 1) + (A - 1) * cw + s, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - s]
        else:  # high_shelf
            b = [A * ((A + 1) + (A - 1) * cw + s), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - s)]
            a = [(A + 1) - (A - 1) * cw + s, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - s]
    return np.array([b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0]])


def eq_sos(bands, sr):
    return np.array([biquad(b["type"], b["freq"], sr, b.get("gain_db", 0.0), b.get("q", 0.707), b.get("slope", 1.0))
                     for b in bands])


def _eq(x, p, sr):
    return sosfilt(eq_sos(p["bands"], sr), x, axis=0).astype(np.float32)


# ---------------------------------------------------------------- saturation
def _saturation(x, p, sr):
    """Soft tape-style clipping. `ref_db` is the level (peak) that counts as 1.0 for the curve, so the
    amount of drive depends on how loud the signal is, as it does in analogue gear. Small signals pass
    at unity gain; `bias` makes the curve asymmetric, which adds even harmonics (the 'warm' ones)."""
    drive = 10.0 ** (float(p.get("drive_db", 6.0)) / 20.0)
    ref = 10.0 ** (float(p.get("ref_db", -12.0)) / 20.0)
    bias = float(p.get("bias", 0.0))
    mix = float(p.get("mix", 1.0))
    up = resample_poly(x / np.float32(ref), 4, 1, axis=0)            # 4x oversampling keeps the harmonics from aliasing
    y = (np.tanh(drive * up + bias) - math.tanh(bias)) / (drive * (1.0 - math.tanh(bias) ** 2))
    y = resample_poly(y, 1, 4, axis=0)[: x.shape[0]].astype(np.float32)
    if bias:
        y = sosfilt(np.array([biquad("hp", 20.0, sr)]), y, axis=0).astype(np.float32)   # an asymmetric curve leaves a DC offset
    return ((1.0 - mix) * x + mix * ref * y).astype(np.float32)


# ---------------------------------------------------------------- chorus
def _chorus(x, p, sr):
    """Voices of a slowly modulated delay, the left and right ears modulated in opposite directions.
    A mono-sounding source comes out wide because the two channels no longer match."""
    rate = float(p.get("rate_hz", 0.35))
    depth = float(p.get("depth_ms", 3.0)) * sr / 1000.0
    base = float(p.get("delay_ms", 14.0)) * sr / 1000.0
    mix = float(p.get("mix", 0.4))
    voices = int(p.get("voices", 2))
    n = x.shape[0]
    idx = np.arange(n, dtype=np.float64)
    t = idx / sr
    wet = np.zeros_like(x)
    for ch in range(2):
        src = x[:, ch].astype(np.float64)
        for v in range(voices):
            phase = 2.0 * math.pi * (rate * (1.0 + 0.11 * v) * t + v / voices + 0.5 * ch)
            pos = idx - (base * (1.0 + 0.18 * v) + depth * np.sin(phase))
            wet[:, ch] += np.interp(pos, idx, src, left=0.0).astype(np.float32) / math.sqrt(voices)   # separate voices add as power, so the level holds
    return ((x + mix * wet) / math.sqrt(1.0 + mix * mix)).astype(np.float32)


# ---------------------------------------------------------------- delay
def _delay_tail_s(p):
    fb = float(p.get("feedback", 0.35))
    t = float(p.get("time_ms", 430.0)) / 1000.0
    reps = 1 if fb <= 0 else min(int(math.ceil(math.log(1e-3) / math.log(max(fb, 1e-3)))), 40)
    return min(t * (reps + 1), 12.0)


def _delay(x, p, sr):
    """Echoes that bounce between the ears, each repeat darker (a band-pass in the feedback loop)."""
    d = max(int(round(float(p.get("time_ms", 430.0)) * sr / 1000.0)), 1)
    fb = float(p.get("feedback", 0.35))
    mix = float(p.get("mix", 0.25))
    pingpong = bool(p.get("pingpong", True))
    sos = np.array([biquad("hp", p.get("highpass_hz", 180.0), sr), biquad("lp", p.get("lowpass_hz", 3200.0), sr)])
    n = x.shape[0]
    blocks = int(math.ceil(n / d)) + 1
    padded = np.zeros((blocks * d, 2), dtype=np.float32)
    padded[:n] = x
    mono = padded.mean(axis=1) if pingpong else None
    out = np.zeros_like(padded)
    zi = [np.zeros((sos.shape[0], 2)) for _ in range(2)]
    for k in range(blocks - 1):
        cur = slice(k * d, (k + 1) * d)
        nxt = slice((k + 1) * d, (k + 2) * d)
        if pingpong:     # the left line hears the input; the right line only hears the left echoes (and the reverse)
            feeds = (mono[cur] + fb * out[cur, 1], fb * out[cur, 0])
        else:
            feeds = (padded[cur, 0] + fb * out[cur, 0], padded[cur, 1] + fb * out[cur, 1])
        for ch in range(2):
            seg, zi[ch] = sosfilt(sos, feeds[ch].astype(np.float64), zi=zi[ch])
            out[nxt, ch] = seg
    return (x + mix * out[:n]).astype(np.float32)


# ---------------------------------------------------------------- reverb
def reverb_ir(p, sr):
    """A synthetic room: sparse early reflections, then noise that dies away faster in the highs.
    Returns (frames, 2) with unit energy per channel, left and right only partly alike (width)."""
    decay = float(p.get("decay_s", 2.0))
    pre = int(float(p.get("predelay_ms", 25.0)) * sr / 1000.0)
    damping = float(p.get("damping", 0.5))
    width = float(p.get("width", 0.85))
    early = float(p.get("early", 0.6))
    rng = np.random.default_rng(int(p.get("seed", 7)))
    n = int(decay * 1.2 * sr) + 1
    t = np.arange(n) / sr

    def noise():
        w = rng.standard_normal(n)
        lo = sosfilt(np.array([biquad("lp", 300.0, sr), biquad("lp", 300.0, sr)]), w)
        hi = sosfilt(np.array([biquad("hp", 3200.0, sr), biquad("hp", 3200.0, sr)]), w)
        mid = w - lo - hi
        env = lambda t60: np.exp(-6.9078 * t / max(t60, 0.05))       # noqa: E731  (-60 dB at t60)
        return (lo * env(decay * 1.25) + mid * env(decay) + hi * env(decay * (1.0 - 0.85 * damping))) \
            * (1.0 - np.exp(-t / 0.012))                              # density builds up over the first 12 ms or so

    common = noise()
    side = [noise(), noise()]
    ir = np.stack([math.sqrt(1.0 - width) * common + math.sqrt(width) * side[0],
                   math.sqrt(1.0 - width) * common + math.sqrt(width) * side[1]], axis=1)
    # early reflections: a handful of discrete taps in the first 80 ms, different for each ear
    for ch in range(2):
        times = np.sort(rng.uniform(0.006, 0.08, 9))
        for tt in times:
            i = int(tt * sr)
            if i < n:
                ir[i, ch] += early * rng.choice([-1.0, 1.0]) * math.exp(-tt / 0.045) * (0.6 + 0.4 * rng.random()) * 12.0
    # tone of the wet signal
    sos = np.array([biquad("hp", p.get("low_cut_hz", 180.0), sr), biquad("lp", p.get("high_cut_hz", 9500.0), sr)])
    ir = sosfilt(sos, ir, axis=0)
    ir /= np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True)) + 1e-12
    return np.concatenate([np.zeros((pre, 2)), ir], axis=0).astype(np.float32)


def _reverb(x, p, sr):
    ir = reverb_ir(p, sr)
    mono = x.mean(axis=1)
    wet = np.stack([fftconvolve(mono, ir[:, ch])[: x.shape[0]] for ch in range(2)], axis=1)
    return (x + float(p.get("mix", 0.5)) * wet).astype(np.float32)


# ---------------------------------------------------------------- width
def _width(x, p, sr):
    """Mid/side width: 1.0 leaves the image alone, 0 is mono, 2 doubles the sides. bass_mono_hz keeps everything
    below that frequency in the middle, which tightens the low end and holds up on a mono speaker."""
    m = 0.5 * (x[:, 0] + x[:, 1])
    s = 0.5 * (x[:, 0] - x[:, 1]) * float(p.get("width", 1.0))
    if p.get("bass_mono_hz"):
        s = sosfilt(np.array([biquad("hp", p["bass_mono_hz"], sr), biquad("hp", p["bass_mono_hz"], sr)]), s)
    return np.stack([m + s, m - s], axis=1).astype(np.float32)


# ---------------------------------------------------------------- compressor
def _compressor(x, p, sr):
    """Feed-forward, stereo-linked compressor that works on a 1.5 ms control grid: fast to compute,
    and plenty fast for a slow 'glue' attack. Soft knee."""
    thr = float(p.get("threshold_db", -18.0))
    ratio = float(p.get("ratio", 2.0))
    knee = float(p.get("knee_db", 6.0))
    hop = max(int(0.0015 * sr), 8)
    n = x.shape[0]
    blocks = int(math.ceil(n / hop))
    pad = np.zeros((blocks * hop, 2), dtype=np.float32)
    pad[:n] = x
    rms = np.sqrt(np.mean(pad.reshape(blocks, hop, 2) ** 2, axis=(1, 2)))
    # a ~6 ms RMS window (4 hops) rather than a bare peak, so single spikes do not pump the gain
    rms = np.sqrt(np.convolve(rms ** 2, np.ones(4) / 4.0, mode="same"))
    lvl = 20.0 * np.log10(np.maximum(rms, 1e-6))
    over = lvl - thr
    if knee > 0:
        soft = (over + knee / 2.0) ** 2 / (2.0 * knee)
        red = np.where(over <= -knee / 2.0, 0.0, np.where(over >= knee / 2.0, over, soft))
    else:
        red = np.maximum(over, 0.0)
    target = red * (1.0 - 1.0 / ratio)                                # dB of gain reduction wanted
    atk = math.exp(-hop / (sr * float(p.get("attack_ms", 15.0)) / 1000.0))
    rel = math.exp(-hop / (sr * float(p.get("release_ms", 120.0)) / 1000.0))
    gr = np.zeros(blocks)
    cur = 0.0
    for i in range(blocks):
        c = atk if target[i] > cur else rel
        cur = c * cur + (1.0 - c) * target[i]
        gr[i] = cur
    centres = (np.arange(blocks) + 0.5) * hop
    gain_db = np.interp(np.arange(n), centres, -gr) + float(p.get("makeup_db", 0.0))
    return (x * (10.0 ** (gain_db / 20.0)).astype(np.float32)[:, None]).astype(np.float32)


# ---------------------------------------------------------------- limiter
def _limiter(x, p, sr):
    """Brickwall peak limiter with look-ahead. The gain starts falling `lookahead_ms` before a peak, so nothing is
    clipped, and recovers over `release_ms`. Stereo-linked, so the image does not shift. With true_peak (the
    default) the inter-sample peaks that a converter would reconstruct are held under the ceiling as well."""
    ceiling = 10.0 ** (float(p.get("ceiling_db", -1.0)) / 20.0)
    x = x * np.float32(10.0 ** (float(p.get("gain_db", 0.0)) / 20.0))
    n = x.shape[0]
    la = max(int(float(p.get("lookahead_ms", 5.0)) * sr / 1000.0), 2)
    peak = np.max(np.abs(x), axis=1)
    if p.get("true_peak", True) and n:
        up = np.abs(resample_poly(x, 4, 1, axis=0))[: 4 * n].reshape(n, 4, 2)
        peak = np.maximum(peak, up.max(axis=(1, 2)))
    need = np.minimum(1.0, ceiling / np.maximum(peak, 1e-9))
    hold = minimum_filter1d(need, size=2 * la + 1, mode="nearest")           # the lowest gain wanted within the look-ahead either side
    hop = max(la // 4, 1)
    blocks = int(math.ceil(n / hop))
    padded = np.ones(blocks * hop)
    padded[:n] = hold
    coarse = padded.reshape(blocks, hop).min(axis=1)
    k = math.exp(-hop / (sr * float(p.get("release_ms", 80.0)) / 1000.0))
    cur, rel = 1.0, np.empty(blocks)
    for i in range(blocks):                                                  # gain goes down at once and comes back up over the release
        cur = min(float(coarse[i]), 1.0 - (1.0 - cur) * k)
        rel[i] = cur
    gain = uniform_filter1d(np.repeat(rel, hop)[:n], size=la, mode="nearest")   # smooth the corners; never above what the peaks allow
    gain = np.minimum(gain, need)                                                  # and a last guard at every single sample
    return (x * gain.astype(np.float32)[:, None]).astype(np.float32)


# ---------------------------------------------------------------- tremolo / auto-pan
def _tremolo(x, p, sr):
    """A slow level wobble. `depth` is how far the level falls at the bottom of each swing (1.0 reaches silence).
    `pan` turns it into the suitcase-Rhodes auto-pan: at 0 both ears swell together, at 1 the right ear swells
    while the left falls, so the sound swings from side to side."""
    rate = float(p.get("rate_hz", 4.5))
    depth = float(p.get("depth", 0.4))
    pan = float(p.get("pan", 0.0))
    lfo = np.sin(2.0 * math.pi * rate * np.arange(x.shape[0], dtype=np.float64) / sr)
    left = 1.0 - depth * 0.5 * (1.0 - lfo)
    right = 1.0 - depth * 0.5 * (1.0 - (1.0 - 2.0 * pan) * lfo)
    return (x * np.stack([left, right], axis=1).astype(np.float32)).astype(np.float32)


# ---------------------------------------------------------------- tape wow and flutter
def _tape(x, p, sr):
    """The pitch drift of a worn tape machine. A delay line whose length swings makes the pitch swing
    (the pitch moves by minus the rate of change of the delay), so the deviations are given in cents:
    `wow` is the slow sway (under 2 Hz), `flutter` the fast shimmer, `drift` the slow random wander.
    Both ears get the same modulation, as on one tape transport: a different delay in each ear would
    leave comb-filter notches when the two are summed to mono."""
    seed = int(p.get("seed", 11))
    wow_c, wow_hz = float(p.get("wow_cents", 8.0)), float(p.get("wow_hz", 0.55))
    flut_c, flut_hz = float(p.get("flutter_cents", 3.0)), float(p.get("flutter_hz", 7.0))
    drift_c = float(p.get("drift_cents", 4.0))
    mix = float(p.get("mix", 1.0))
    n = x.shape[0]
    idx = np.arange(n, dtype=np.float64)
    t = idx / sr
    k = math.log(2.0) / 1200.0                       # delay change per second for one cent of pitch change
    a_wow = k * wow_c / (2.0 * math.pi * wow_hz)       # seconds of delay swing that give `wow_c` cents at `wow_hz`
    a_flut = k * flut_c / (2.0 * math.pi * flut_hz)
    a_drift = k * drift_c / (2.0 * math.pi * 0.7)
    noise = sosfilt(np.array([biquad("lp", 0.7, sr, q=0.6)]), np.random.default_rng(seed).standard_normal(n))
    noise = np.clip(noise / (np.std(noise) + 1e-12), -3.0, 3.0)
    base = a_wow + a_flut + 3.0 * a_drift + 0.001     # keep the line from ever running ahead of the signal
    tau = (base + a_wow * np.sin(2.0 * math.pi * wow_hz * t) + a_flut * np.sin(2.0 * math.pi * flut_hz * t + 1.1)
           + a_drift * noise) * sr
    wet = np.stack([np.interp(idx - tau, idx, x[:, ch].astype(np.float64), left=0.0) for ch in range(2)],
                   axis=1).astype(np.float32)
    return ((1.0 - mix) * x + mix * wet).astype(np.float32)


_APPLY = {"eq": _eq, "saturation": _saturation, "chorus": _chorus, "delay": _delay, "reverb": _reverb,
          "width": _width, "compressor": _compressor, "limiter": _limiter, "tremolo": _tremolo, "tape": _tape}


def tail_seconds(chain):
    """How long the effects keep sounding after their input has ended."""
    total = 0.0
    for fx in chain:
        k = fx["type"]
        if k == "delay":
            total += _delay_tail_s(fx)
        elif k == "reverb":
            total += float(fx.get("predelay_ms", 25.0)) / 1000.0 + 1.2 * float(fx.get("decay_s", 2.0))
        elif k == "chorus":
            total += 0.06
        elif k == "tape":
            total += 0.02
        elif k == "eq":
            total += 0.05
    return total


def apply_fx(audio, chain, sr):
    """Run the chain over a (frames, 2) float32 array. The caller leaves room for tail_seconds(chain)."""
    out = audio
    for fx in chain:
        out = _APPLY[fx["type"]](out, fx, sr)
    return out
