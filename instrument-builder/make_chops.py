#!/usr/bin/env python3
"""Cut the pack's sung vocals into short chops, the way R&B producers use a voice: not as a sung line, as texture under the beat.

    python3 -I instrument-builder/make_chops.py --list        # cut the vocals and print the chops, write nothing
    python3 -I instrument-builder/make_chops.py               # write the audio, the spec and the manifest

Each of the dry, 75 BPM vocal takes in A# minor (the hook "Don't go", the phrases, the adlib) is cut at the dips between syllables and at the
changes of note. The best of the cuts of each take stay, each with its pitch. Every chop is made in five ways, one folder each:

    dry   the chop as sung
    low   an octave down, darkened: the slowed, smoky chop
    high  an octave up: the shimmer that rides above the chords
    wet   with a dotted-eighth echo (0.6 s at 75 BPM) and a long, dark room, so it keeps ringing after the beat
    rev   a reverse swell of the chop, 2 beats (1.6 s) long, that ends on the beat: the breath in before the drop

The audio goes in datasets/research-private/derived-vocal-chops (never in git: it is made from the private tier). What goes in git is only
the spec of the instrument and the manifest (which chop is on which key, its pitch, where its first hit lands).
Chop i is on the same key in every patch, so a pattern played on one patch can be tried on the others.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf
from scipy import signal
from scipy.ndimage import uniform_filter1d

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")

PACK = "91vocals-jaded-vinyl-rnb-soul"
BASE = "91Vocals Jaded - Vinyl RnB & Soul/loops/Vocal_Loops/"
SOURCES = [      # id, how the name reads, file under BASE: all dry, 75 BPM, A# minor
    ("dont_go", "Don't go", "Vocal_Hooks/Dry/91V_JVR_75_vocal_hook_dont_go_lead_dry_A#m.wav"),
    ("could_have_been_you", "Could have been you", "Vocal_Phrases/Dry/91V_JVR_75_vocal_phrase_could_have_been_you_dry_A#m.wav"),
    ("i_like_it_yeah", "I like it yeah", "Vocal_Phrases/Dry/91V_JVR_75_vocal_phrase_i_like_it_yeah_dry_A#m.wav"),
    ("you_you_you", "You you you", "Vocal_Phrases/Dry/91V_JVR_75_vocal_phrase_you_you_you_dry_A#m.wav"),
    ("i_like_it_like_that", "I like it like that", "Vocal_Phrases/Dry/91V_JVR_75_vocal_phrase_i_like_it_like_that_lead_dry_A#m.wav"),
    ("steal_your_heart", "Steal your heart", "Vocal_Adlibs/Dry/91V_JVR_75_vocal_adlib_steal_your_heart_dry_A#m.wav"),
]
DERIVED = "derived-vocal-chops"
TIER = "research-private"
BPM = 75.0
BEAT = 60.0 / BPM
DOTTED = 0.75 * BEAT                # a dotted eighth: 0.6 s
SWELL = 2 * BEAT                    # the reverse swell: 2 beats
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
VARIANTS = ["dry", "low", "high", "wet", "rev"]
PATCH_NAMES = {"dry": "Chops", "low": "Chops low", "high": "Chops high", "wet": "Chops wet", "rev": "Reverse swells"}
PATCH_NOTES = {
    "dry": "Short syllables of the sung vocals, as sung. One chop on each key; the same key holds the same chop in the other patches.",
    "low": "The same chops an octave down and darker: slowed, smoky.",
    "high": "The same chops an octave up: a shimmer for above the chords.",
    "wet": "The same chops with a dotted-eighth echo and a long, dark room: they keep ringing after the beat.",
    "rev": "Reverse swells of the same chops, 2 beats long, ending on the beat: play one two beats before the drop.",
}
PER_SOURCE = 8          # pitched chops kept from each take
BREATHS = 1             # and this many unpitched ones (breath, "sh", "t") from each take
MIN_DUR, MAX_DUR = 0.16, 1.3
FIRST_KEY = 36
MAX_KEYS = 61


# ---------------------------------------------------------------------------------------------------------------- analysis
def env_db(m, sr, hop_s=0.01, win_s=0.03):
    win = max(int(sr * win_s), 2)
    hop = int(round(sr * hop_s))
    ms = uniform_filter1d(m.astype(np.float64) ** 2, win, mode="nearest")[::hop]
    return 10.0 * np.log10(ms + 1e-12), hop / sr


def yin_track(x, sr, fmin=80.0, fmax=800.0, frame=2048, hop_s=0.01, thr=0.15):
    """Pitch in Hz every 10 ms (0 where there is no pitch). x is mono. Returns (f0, times of the frame centres)."""
    hop = int(round(sr * hop_s))
    tmax, tmin = int(sr / fmin), int(sr / fmax)
    n = max((len(x) - frame - tmax) // hop, 0)
    f0 = np.zeros(n)
    for i in range(n):
        f = x[i * hop: i * hop + frame + tmax].astype(np.float64)
        a = f[:frame]
        if np.sqrt(np.mean(a * a)) < 2e-3:
            continue
        cs = np.concatenate([[0.0], np.cumsum(f * f)])
        lags = np.arange(tmax + 1)
        d = cs[frame] + (cs[frame + lags] - cs[lags]) - 2.0 * signal.fftconvolve(f, a[::-1], mode="valid")[: tmax + 1]
        cm = np.ones(tmax + 1)
        cm[1:] = d[1:] * np.arange(1, tmax + 1) / np.maximum(np.cumsum(d[1:]), 1e-12)
        t = tmin
        while t < tmax:
            if cm[t] < thr:
                while t + 1 < tmax and cm[t + 1] < cm[t]:
                    t += 1
                f0[i] = sr / t
                break
            t += 1
    return f0, (np.arange(n) * hop + frame / 2) / sr


def midi_of(f0):
    return np.where(f0 > 0, 12.0 * np.log2(np.maximum(f0, 1.0) / 440.0) + 69.0, 0.0)


def cut_points(m, sr):
    """Where the take can be cut: the dips between syllables, the edges of silence and the changes of note. -> (cuts, hard, env, hop)."""
    e, h = env_db(m, sr)
    ref = np.percentile(e, 98)
    act = e > ref - 36.0
    es = uniform_filter1d(e, 3)
    dips, _ = signal.find_peaks(-es, prominence=5.0, distance=max(int(0.09 / h), 1))
    cuts = {int(i): False for i in dips}
    for i in np.where(np.diff(act.astype(int)) != 0)[0]:
        cuts[int(i) + 1] = True
    f0, ft = yin_track(m, sr)
    mid = midi_of(f0)
    k = 6
    for i in range(k, len(mid) - k):
        a, b = mid[i - k: i], mid[i: i + k]
        if (a > 0).sum() < 4 or (b > 0).sum() < 4:
            continue
        if abs(np.median(b[b > 0]) - np.median(a[a > 0])) >= 1.2:
            c = int(round(ft[i] / h))
            lo, hi = max(c - 5, 0), min(c + 6, len(es))
            cuts.setdefault(lo + int(np.argmin(es[lo:hi])), False)      # a change of note is cut where it is quietest
    cuts[0] = True
    cuts[len(e)] = True
    return cuts, e, es, act, h, (f0, ft)


def merge_short(cuts, es, h, min_s):
    """Take out the shallowest soft cut next to any piece that is too short."""
    cs = sorted(cuts)
    changed = True
    while changed:
        changed = False
        for a, b in zip(cs[:-1], cs[1:]):
            if (b - a) * h >= min_s:
                continue
            soft = [c for c in (a, b) if not cuts[c]]
            if not soft:
                continue
            drop = max(soft, key=lambda c: es[min(c, len(es) - 1)])
            cs.remove(drop)
            cuts.pop(drop)
            changed = True
            break
    return cs


def chops_of(path, sr_want=None):
    """All the usable pieces of one take: dicts with start, end (s), level (dB re the loud part), pitch (MIDI float or None), hit (s into the piece)."""
    x, sr = sf.read(path, always_2d=True)
    m = x.mean(axis=1)
    cuts, e, es, act, h, (f0, ft) = cut_points(m, sr)
    cs = merge_short(cuts, es, h, MIN_DUR)
    ref = np.percentile(e, 98)
    mid = midi_of(f0)
    out = []
    for a, b in zip(cs[:-1], cs[1:]):
        t0, t1 = a * h, b * h
        if t1 - t0 < MIN_DUR or act[a:b].mean() < 0.75:
            continue
        pieces = [(t0, t1)]
        if t1 - t0 > MAX_DUR:                                       # a held note: take its first stretch
            pieces = [(t0, t0 + 1.1)]
        for s0, s1 in pieces:
            i0, i1 = int(s0 / h), int(s1 / h)
            lvl = float(np.mean(e[i0:i1][act[i0:i1]])) - ref
            sel = (ft >= s0 + 0.03) & (ft <= s1 - 0.03)
            v = mid[sel][mid[sel] > 0]
            voiced = float(len(v)) / max(int(sel.sum()), 1)
            pitch = float(np.median(v)) if len(v) >= 4 and voiced >= 0.5 else None
            rise = np.diff(es[i0: min(i0 + 26, i1)])
            hit = float(np.argmax(rise) + 1) * h if len(rise) else 0.0       # where the first strong attack lands
            out.append({"start": float(s0), "end": float(s1), "level": lvl, "pitch": pitch, "hit": hit})
    return x, sr, out


def choose(pieces):
    """The best pitched pieces, loud ones, no more than two of the same note, and a few unpitched (breaths, consonants)."""
    pitched = sorted([p for p in pieces if p["pitch"] is not None], key=lambda p: -p["level"])
    keep, seen = [], {}
    for p in pitched:
        pc = int(round(p["pitch"])) % 12
        if seen.get(pc, 0) >= 2:
            continue
        seen[pc] = seen.get(pc, 0) + 1
        keep.append(p)
        if len(keep) == PER_SOURCE:
            break
    unpitched = sorted([p for p in pieces if p["pitch"] is None and p["level"] > -22.0], key=lambda p: -p["level"])[:BREATHS]
    keep += unpitched
    return sorted(keep, key=lambda p: p["start"])


# ------------------------------------------------------------------------------------------------------------------ effects
def fades(x, sr, fin=0.006, fout=0.03):
    y = x.copy()
    n = len(y)
    a, b = min(int(sr * fin), n // 2), min(int(sr * fout), n // 2)
    if a:
        y[:a] *= np.linspace(0, 1, a)[:, None]
    if b:
        y[-b:] *= np.linspace(1, 0, b)[:, None]
    return y


def room(sr, rt60=2.6, pre=0.02, bright=9000.0, dark=2200.0, seed=7):
    """A synthetic room: decaying noise that darkens as it goes, a little predelay, unit energy. (n, 2)."""
    n = int(sr * rt60 * 1.15)
    t = np.arange(n) / sr
    rng = np.random.default_rng(seed)
    b1, a1 = signal.butter(2, bright / (sr / 2))
    b2, a2 = signal.butter(2, dark / (sr / 2))
    bh, ah = signal.butter(2, 180 / (sr / 2), "high")
    ir = np.zeros((n, 2))
    w = np.clip(t / (rt60 * 0.6), 0, 1)
    for c in range(2):
        nz = rng.standard_normal(n)
        ir[:, c] = (signal.lfilter(b1, a1, nz) * (1 - w) + signal.lfilter(b2, a2, nz) * w) * 10 ** (-3 * t / rt60)
    ir = signal.lfilter(bh, ah, ir, axis=0)
    ir[: int(sr * 0.004)] *= np.linspace(0, 1, int(sr * 0.004))[:, None]
    ir = np.concatenate([np.zeros((int(sr * pre), 2)), ir])
    return ir / np.sqrt((ir ** 2).sum() / 2.0)


def convolve(x, ir):
    return np.stack([signal.fftconvolve(x[:, c % x.shape[1]], ir[:, c]) for c in range(2)], axis=1)


def stereo(x):
    return x if x.shape[1] == 2 else np.repeat(x, 2, axis=1)


def trim_tail(y, sr, floor_db=-62.0):
    pk = np.abs(y).max() + 1e-12
    idx = np.where(np.abs(y).max(axis=1) > pk * 10 ** (floor_db / 20))[0]
    return y[: idx[-1] + 1] if len(idx) else y


def make_wet(x, sr):
    """The chop with a dotted-eighth ping-pong echo and a long dark room."""
    x = stereo(x)
    n = len(x)
    d = int(round(DOTTED * sr))
    total = n + int(sr * 3.4)
    dry = np.zeros((total, 2))
    dry[:n] = x
    echo = np.zeros((total, 2))
    mono = x.mean(axis=1)
    for k in range(1, 5):
        b, a = signal.butter(2, 6500 * 0.72 ** (k - 1) / (sr / 2))
        tap = signal.lfilter(b, a, mono) * 0.6 ** k
        s = k * d
        echo[s: s + n, (k - 1) % 2] += tap[: max(0, min(n, total - s))] if s < total else 0
    send = dry + 0.6 * echo
    wet = convolve(send, room(sr))[:total]
    y = dry + 0.85 * echo + 0.55 * wet
    y = trim_tail(y, sr)
    return fades(y, sr, 0.0, 0.25)


def make_rev(x, sr):
    """Reverse swell: the reverb of the chop played backwards, 2 beats long, loudest at its very end (the beat)."""
    x = stereo(x)
    word = x[: int(sr * 0.5)]
    word = fades(word, sr, 0.01, 0.06)[::-1]
    pad = np.concatenate([word, np.zeros((int(sr * 2.4), 2))])
    wet = convolve(pad, room(sr, rt60=2.0, pre=0.0, seed=11))[: len(pad)]
    rev = wet[::-1]
    n = int(sr * SWELL)
    rev = rev[-n:]
    rev = rev * np.linspace(0, 1, n)[:, None] ** 0.6            # starts from nothing
    return fades(rev, sr, 0.0, 0.012)


def rubber(x, sr, pitch, lowpass=None):
    """Pitch with ffmpeg's rubberband (time stays the same)."""
    with tempfile.TemporaryDirectory() as td:
        a, b = os.path.join(td, "in.wav"), os.path.join(td, "out.wav")
        sf.write(a, x, sr, subtype="PCM_24")
        flt = f"rubberband=pitch={pitch}"
        if lowpass:
            flt += f",lowpass=f={lowpass}"
        r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", a, "-af", flt, b], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("ffmpeg rubberband failed: " + r.stderr[-400:])
        y, sr2 = sf.read(b, always_2d=True)
    return stereo(y)


def make_variant(kind, x, sr):
    if kind == "dry":
        return fades(stereo(x), sr)
    if kind == "low":
        return fades(rubber(fades(stereo(x), sr), sr, 0.5, 3600), sr)
    if kind == "high":
        return fades(rubber(fades(stereo(x), sr), sr, 2.0), sr)
    if kind == "wet":
        return make_wet(fades(stereo(x), sr), sr)
    if kind == "rev":
        return make_rev(fades(stereo(x), sr), sr)
    raise ValueError(kind)


# ------------------------------------------------------------------------------------------------------------------ plan
def note_name(p):
    return None if p is None else NAMES[int(round(p)) % 12]


def plan(datasets):
    """Cut every take. -> list of chops (dicts) in key order, each with its audio."""
    chops = []
    for sid, label, rel in SOURCES:
        path = os.path.join(datasets, "research-private", PACK, BASE + rel)
        if not os.path.exists(path):
            raise SystemExit("missing " + path)
        x, sr, pieces = chops_of(path)
        for n, p in enumerate(choose(pieces), 1):
            nm = note_name(p["pitch"])
            seg = x[int(p["start"] * sr): int(p["end"] * sr)]
            pk = np.abs(seg).max()
            seg = seg * (0.5 / pk) if pk > 0 else seg                # about -6 dB: leaves room for the effects; the build levels them anyway
            fid = f"{sid}_{n:02d}_{(nm or 'breath').replace('#', 's')}"
            chops.append({"id": fid, "source": sid, "label": label, "n": n, "note": nm, "midi": None if p["pitch"] is None else round(float(p["pitch"]), 2),
                          "src_start": round(p["start"], 3), "src_beat": round(p["start"] / BEAT, 3), "dur": round(p["end"] - p["start"], 3),
                          "hit": round(p["hit"], 3), "level": round(p["level"], 1), "audio": seg, "sr": sr})
    # keys: by note (C up to B, breaths last), then take, so the same notes sit together
    order = {nm: i for i, nm in enumerate(["F", "F#", "G", "G#", "A", "A#", "B", "C", "C#", "D", "D#", "E"])}
    chops.sort(key=lambda c: (order.get(c["note"], 99), c["source"], c["n"]))
    if len(chops) > MAX_KEYS:
        chops = chops[:MAX_KEYS]
    for i, c in enumerate(chops):
        c["key"] = FIRST_KEY + i
        c["name"] = f"{c['label']} {c['n']} · {c['note']}" if c["note"] else f"{c['label']} {c['n']} · breath"
    return chops


def write_audio(chops, datasets):
    base = os.path.join(datasets, "research-private", DERIVED)
    for kind in VARIANTS:
        os.makedirs(os.path.join(base, kind), exist_ok=True)
    for c in chops:
        for kind in VARIANTS:
            y = make_variant(kind, c["audio"], c["sr"])
            pk = np.abs(y).max()
            if pk > 0.89:
                y = y * (0.89 / pk)
            sf.write(os.path.join(base, kind, c["id"] + ".wav"), y.astype(np.float32), c["sr"], subtype="PCM_24")
    return base


def make_spec(chops):
    patches = []
    for kind in VARIANTS:
        slots = [{"key": c["key"], "name": c["name"], "pack": DERIVED, "tier": TIER, "rr": 1, "peak_db": -3, "full": True,
                  "include": "(?i)^" + kind + "/", "name_include": "^" + re.escape(c["id"] + ".wav") + "$"} for c in chops]
        patches.append({
            "id": kind, "name": PATCH_NAMES[kind], "note": f"{PATCH_NOTES[kind]} {len(slots)} chops on keys {chops[0]['key']} to {chops[-1]['key']}.",
            "source": {"tier": TIER, "mode": "kit", "pack": DERIVED, "options": {"slots": slots}},
            "voice": {"attack_s": 0.002, "release_s": 0.3}, "key_names": True,
            "measure": {"keys": [chops[0]["key"], chops[-1]["key"], 3], "vel": 100, "dur": 1.0, "window_s": 1.0},
        })
    return {
        "name": "R&B Vocal Chops", "genre": "rnb", "type": "vocals",
        "description": "The sung vocals the way modern R&B uses them: short chops of syllables, not lines. Dry, an octave down, an octave up, wet with echo and room, and reverse swells that end on the beat. The same key holds the same chop in every patch.",
        "default_patch": "dry", "match_loudness": True, "target_rms_db": -26.0, "max_trim_db": 18, "patches": patches,
    }


def manifest(chops):
    return {"bpm": BPM, "beat_s": BEAT, "key": "A#m", "swell_s": SWELL, "dotted_eighth_s": DOTTED, "variants": VARIANTS,
            "note": "hit = seconds from the start of the chop to its first strong attack; play it hit seconds early so the attack lands on the beat. "
                    "The rev patch ends on the beat: play it SWELL seconds before.",
            "chops": [{k: c[k] for k in ("key", "id", "name", "source", "n", "note", "midi", "src_beat", "dur", "hit", "level")} for c in chops]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--datasets", default=os.path.join(ROOT, "datasets"))
    ap.add_argument("--out", default=os.path.join(ROOT, "generated-instruments", "rnb", "chops"))
    ap.add_argument("--list", action="store_true", help="only print the chops")
    a = ap.parse_args()
    chops = plan(a.datasets)
    for c in chops:
        print(f"{c['key']:3d}  {c['name']:34s} {c['dur']:.2f}s  hit {c['hit']:.2f}  {c['level']:+.1f} dB  beat {c['src_beat']:6.2f} of {c['source']}")
    print(len(chops), "chops")
    if a.list:
        return
    base = write_audio(chops, a.datasets)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "spec.json"), "w", encoding="utf-8") as fh:
        json.dump(make_spec(chops), fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    with open(os.path.join(a.out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest(chops), fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print("audio in", base)
    print("wrote", os.path.join(a.out, "spec.json"), "and manifest.json")


if __name__ == "__main__":
    main()
