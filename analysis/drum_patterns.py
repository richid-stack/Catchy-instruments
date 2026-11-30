#!/usr/bin/env python3
"""Read the hit positions out of drum loops, so patterns are programmed from real music instead of from memory.

For each WAV (a stem or a full drum loop with its tempo in the name) this finds the onsets, works out how many bars the loop
is, and puts every hit on a 16th-note grid: one line per bar, one character per step, a digit for the loudness (1 to 9, relative
to the loudest hit of that stem) and `.` for a rest. A hit that lands more than a quarter of a step from the grid is reported
as the microtiming offset, because that is where swing and feel live.

    python3 -I analysis/drum_patterns.py --bpm 108 "datasets/research-private/.../YGANA_Kick.wav" ... [--json out.json]
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import scipy.signal as ss
import soundfile as sf

HOP_S = 0.002
STEPS_PER_BEAT = 4                              # 4 = sixteenths; use 8 for thirty-seconds or 12 for triplet rolls


def envelope_db(x, sr):
    """Short-time level in dB, one value per HOP_S."""
    hop = int(sr * HOP_S)
    n = len(x) // hop
    frames = x[: n * hop].reshape(n, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-9)


def find_onsets(x, sr, min_gap_s=0.045, rise_db=9.0, floor_below_peak_db=40.0):
    """Hit times in seconds with a peak level in dB. A hit is a rise of `rise_db` within 12 ms above the quiet before it."""
    x = ss.sosfilt(ss.butter(2, 60, "hp", fs=sr, output="sos"), x)
    env = envelope_db(x, sr)
    peak = env.max()
    onsets = []
    last = -1e9
    for i in range(6, len(env) - 3):
        before = env[max(0, i - 6): i - 2].min()
        if env[i] - before >= rise_db and env[i] > peak - floor_below_peak_db and (i - last) * HOP_S >= min_gap_s:
            if env[i] >= env[i - 1]:
                j = i
                while j + 1 < len(env) and env[j + 1] > env[j] and (j - i) < 12:
                    j += 1
                onsets.append(((i - 1) * HOP_S, float(env[j])))
                last = i
    return onsets


def bars_of(duration_s, bpm):
    bars = max(1, int(round(duration_s * bpm / 240.0)))
    return bars, bars * 240.0 / duration_s       # the loop's own tempo, corrected for a rounded name


def grid(path, bpm, bars=None, spb=STEPS_PER_BEAT):
    x, sr = sf.read(path, always_2d=True)
    x = x.mean(axis=1).astype(np.float32)
    dur = len(x) / sr
    n_bars, loop_bpm = bars_of(dur, bpm)
    if bars:
        n_bars, loop_bpm = bars, bars * 240.0 / dur
    per_bar = 4 * spb
    step_s = 60.0 / loop_bpm / spb
    hits = find_onsets(x, sr)
    top = max((h[1] for h in hits), default=0.0)
    rows = [["."] * per_bar for _ in range(n_bars)]
    detail = []
    for t, level in hits:
        pos = t / step_s
        step = int(round(pos))
        off = pos - step
        bar, s = divmod(step, per_bar)
        if bar >= n_bars:
            bar, s = n_bars - 1, per_bar - 1
        rel = max(0.0, min(1.0, 1.0 - (top - level) / 24.0))
        rows[bar][s] = str(max(1, min(9, int(round(rel * 9)))))
        detail.append({"bar": bar, "step": s, "level": round(rel, 2), "offset_steps": round(off, 2), "t": round(t, 3)})
    return {"file": Path(path).name, "spb": spb, "bars": n_bars, "loop_bpm": round(loop_bpm, 1), "rows": ["".join(r) for r in rows], "hits": detail}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--bpm", type=float, help="tempo for every file; default is read from a number in the file or folder name")
    ap.add_argument("--bars", type=int, help="force the number of bars in the loop")
    ap.add_argument("--spb", type=int, default=STEPS_PER_BEAT, help="steps per beat: 4 sixteenths (default), 8 thirty-seconds, 12 triplets")
    ap.add_argument("--json")
    a = ap.parse_args()
    out = []
    for f in a.files:
        bpm = a.bpm
        if bpm is None:
            m = re.findall(r"(?<![\d.])(\d{2,3})(?:\s?BPM)?(?![\d.])", Path(f).parent.name + " " + Path(f).stem)
            m = [int(v) for v in m if 60 <= int(v) <= 200]
            if not m:
                print("no tempo in the name of", f, "(use --bpm)", file=sys.stderr)
                continue
            bpm = m[-1]
        r = grid(f, bpm, a.bars, a.spb)
        out.append(r)
        print(f"{r['file'][:34]:34s} {r['bars']} bars at {r['loop_bpm']} bpm, {len(r['hits'])} hits")
        for i, row in enumerate(r["rows"]):
            print("   " + " ".join(row[j:j + a.spb] for j in range(0, len(row), a.spb)))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
