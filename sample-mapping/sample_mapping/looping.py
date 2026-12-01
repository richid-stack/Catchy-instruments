"""Find loop points for sustained tones so held notes do not end when the recording does."""
from __future__ import annotations

import math

import numpy as np


def _upward_zero_crossings(x, lo, hi):
    lo = max(lo, 1)
    hi = min(hi, len(x) - 1)
    if hi <= lo:
        return np.zeros(0, dtype=np.int64)
    seg = x[lo - 1:hi + 1]
    idx = np.nonzero((seg[:-1] <= 0.0) & (seg[1:] > 0.0))[0] + lo
    return idx.astype(np.int64)


def _corr(a, b):
    na = float(np.sqrt(np.dot(a, a)))
    nb = float(np.sqrt(np.dot(b, b)))
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _best_for_length(mono, sr, f0_hz, length_s, end_limit, max_level_step_db):
    period = sr / f0_hz
    xf = int(min(max(0.03 * sr, 2 * period), 0.1 * sr))
    k = max(1, int(round(length_s * f0_hz)))
    target = k * period
    start_min = max(int(0.15 * sr), xf)
    ends = _upward_zero_crossings(mono, end_limit - int(2 * period), end_limit)
    best = None
    for e in ends[::-1][:6]:
        s0 = e - target
        starts = _upward_zero_crossings(mono, int(s0 - period), int(s0 + period))
        starts = starts[starts >= start_min]
        w = min(xf, int(e))
        tail_e = mono[e - w:e]
        rms_e = float(np.sqrt(np.mean(tail_e * tail_e))) + 1e-12
        for s in starts:
            if s - w < 0 or s >= e - 8:
                continue
            head = mono[s - w:s]
            score = _corr(head, tail_e)
            ratio = (float(np.sqrt(np.mean(head * head))) + 1e-12) / rms_e
            if abs(20.0 * math.log10(ratio)) > max_level_step_db:
                continue
            total = score - 0.5 * abs(math.log(ratio))
            if best is None or total > best[0]:
                best = (total, int(s), int(e), score)
    if best is None:
        return None
    return {"start": best[1], "end": best[2], "xfade": xf, "score": round(best[3], 3)}


def _steadiest_end(mono, sr, window_s=0.8):
    """End point (frames) of the steadiest stretch of a tone, away from its attack and its release.

    Used for blown and bowed sounds, whose sustain sits in the middle of the file and whose end
    is a release. Steadiness is the spread of the level in dB over a sliding window.
    """
    hop = max(int(0.02 * sr), 1)
    n = len(mono) // hop
    if n < 10:
        return None
    env = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(mono[: n * hop].reshape(n, hop) ** 2, axis=1)), 1e-6))
    w = max(int(window_s / 0.02), 5)
    lo = int(0.25 / 0.02) + w
    hi = int(0.85 * n)
    if hi - lo < 3:
        return None
    best = None
    for end in range(lo, hi):
        seg = env[end - w:end]
        if seg.max() < env.max() - 25.0:
            continue
        spread = float(np.std(seg - np.linspace(seg[0], seg[-1], w)))
        slope = abs(float(seg[-1] - seg[0]))
        score = spread + 0.5 * slope
        if best is None or score < best[0]:
            best = (score, end)
    return None if best is None else best[1] * hop


def find_loop(mono, sr, f0_hz, lengths_s=(1.0, 0.7, 0.5, 0.35, 0.25), tail_guard_s=0.05,
              min_score=0.85, max_level_step_db=2.5, stable_region=False):
    """Pick loop start/end frames near the end of a held tone.

    The loop spans a whole number of pitch periods. Both points sit on upward zero crossings,
    and the waveform leading into the end point must resemble the waveform leading into the
    start point, so the wrap does not click. The level at the two points must also agree to
    within max_level_step_db, otherwise a decaying tone would pulse once per loop. Longer loops
    are tried first and shorter ones are used when the tone decays too fast for a long loop.
    With stable_region=True the loop sits in the steadiest stretch of the tone instead of at the
    end of the file (for sounds whose end is a release).
    Returns {'start', 'end', 'xfade', 'score'} in frames, or None when no good loop exists.
    """
    n = len(mono)
    if not f0_hz or f0_hz <= 0 or n < int(0.6 * sr):
        return None
    end_limit = n - int(tail_guard_s * sr)
    if stable_region:
        end_limit = _steadiest_end(mono, sr) or end_limit
    for length_s in lengths_s:
        if length_s > 0.45 * n / sr:
            continue
        found = _best_for_length(mono, sr, f0_hz, length_s, end_limit, max_level_step_db)
        if found and found["score"] >= min_score:
            return found
    return None


def find_long_loop(mono, sr, lengths_s=(2.5, 1.8, 1.2), xfade_frac=0.35, max_level_step_db=3.0, plateau_db=6.0):
    """A long crossfaded loop inside the steady middle of a tone, for ensembles and pads.

    A string section or a pad has no single repeating waveform (many players, chorus, vibrato), so the
    pitch-period loops of find_loop cannot match their two ends. A long loop with a long equal-power
    crossfade hides the seam instead, which is how orchestral libraries loop sections.
    The 20 ms level is smoothed over 0.2 s, and the steady middle is the longest stretch within plateau_db of
    the tone's steady level (its 90th percentile). Inside it, loops of each length (longest first) are tried at
    every candidate end point, and the first length with an end point where the level at the loop's two ends
    agrees to within max_level_step_db wins (the smallest step among its end points), so a held note does not
    pulse once per loop. The crossfade is xfade_frac of the loop. Returns {'start', 'end', 'xfade', 'score'}
    in frames, or None.
    """
    hop = max(int(0.02 * sr), 1)
    n = len(mono) // hop
    if n < 60:
        return None
    env = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(mono[: n * hop].reshape(n, hop) ** 2, axis=1)), 1e-6))
    sm = np.convolve(env, np.ones(10) / 10.0, mode="same")
    steady = float(np.percentile(env, 90))
    ok = sm >= steady - plateau_db
    best, run = (0, 0), None
    for i, v in enumerate(list(ok) + [False]):
        if v and run is None:
            run = i
        elif not v and run is not None:
            if i - run > best[1] - best[0]:
                best = (run, i)
            run = None
    a, b = best[0] * hop, best[1] * hop
    guard = int(0.1 * sr)
    for length_s in lengths_s:
        length = int(length_s * sr)
        xf = int(xfade_frac * length)
        if b - guard - a < length + xf:
            continue
        top = None
        for end in range(b - guard, a + length + xf - 1, -int(0.1 * sr)):
            start = end - length
            head, tail = mono[start - xf:start], mono[end - xf:end]
            rh = float(np.sqrt(np.mean(head * head))) + 1e-12
            rt = float(np.sqrt(np.mean(tail * tail))) + 1e-12
            step = abs(20.0 * math.log10(rh / rt))
            if step <= max_level_step_db and (top is None or step < top[0]):
                top = (step, start, end, xf)
        if top:
            return {"start": int(top[1]), "end": int(top[2]), "xfade": int(top[3]), "score": round(1.0 - top[0] / 10.0, 3)}
    return None


def find_swell_start(mono, sr, within_db=6.0):
    """Seconds into a tone where its level first comes within within_db of its steady level.

    Sectional strings are recorded as slow swells; starting the sample at this point gives a key press a
    usable attack instead of a two-second fade-in. The steady level is the 90th percentile of the 20 ms levels."""
    hop = max(int(0.02 * sr), 1)
    n = len(mono) // hop
    if n < 10:
        return 0.0
    env = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(mono[: n * hop].reshape(n, hop) ** 2, axis=1)), 1e-6))
    steady = float(np.percentile(env, 90))
    above = np.nonzero(env >= steady - within_db)[0]
    return 0.0 if len(above) == 0 else float(above[0] * hop / sr)
