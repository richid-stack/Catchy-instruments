#!/usr/bin/env python3
"""Render a listening set: one short phrase per patch of a genre's all-in-one instrument, so each sound can be judged by ear.

    python3 -I listening/build_audition.py --instrument generated-instruments/afrobeat/all-in-one/instrument.private.json \\
        --datasets datasets --out <folder>

Writes <folder>/audio/<patch id>.ogg and <folder>/audition.json (name, group, note, length, peak and loudness of every patch, and
how many phrase notes had no sample). The phrase fits the kind of sound: chords for keys and pads, a melody for mallets, winds and
horns, a riff for guitars, a bass line, a groove for drums. Every patch plays the same progression (Em7, Am7, C, D) at 104 bpm, at its
own level, so a sound that is too loud, too quiet, too dull or too short shows up against its neighbours.

Samples of private-tier packs go into these files: keep the folder out of git.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))
sys.path.insert(0, os.path.join(HERE, "..", "instrument-builder"))

from sampler.engine import Engine  # noqa: E402
from sampler.instrument import Instrument  # noqa: E402
from sampler.midi import Note  # noqa: E402
from afrobeats_grooves import GROOVES  # noqa: E402
from grooves import groove_hits, lcg  # noqa: E402
from song_afrobeat_sunrise import CHORD, RHYTHM_A, ACCENT, HORN_HITS  # noqa: E402

BPM = 104.0
SPB = 60.0 / BPM
PROGRESSION = ["Em7", "Am7", "C", "D"]
LINE = [(0, 0.75, 71, 84), (1, 0.5, 74, 72), (1.5, 0.5, 76, 90), (2, 1.0, 79, 100), (3.25, 0.5, 76, 80),
        (4, 0.75, 74, 70), (5, 0.5, 71, 88), (5.5, 0.5, 74, 76), (6, 3.0, 76, 96)]

KIND_TEXT = {
    "chords": "Em7, Am7, C, D held for two beats each, then Em7 held for four",
    "line": "an eight-note melody in E minor ending on a long held note",
    "pluck": "the six-note riff over Em7 and Am7, then one long held note",
    "stabs": "horn stabs on the kick places over Em7 and Am7",
    "bass": "a bass line over Em7 and Am7, then a long held C",
    "drums": "two bars of the Ygana groove, every part of the kit",
}
SUSTAINED_STRINGS = ("strings.basses", "strings.cellos", "strings.violas", "strings.violins", "strings.pad_warm", "strings.ensemble")
GROUP_ORDER = ["Rhodes", "Soft Keys", "Keys", "Mallets and Bells", "Soft Winds", "Strings", "Horns", "Guitar", "Guitar (sampled)",
               "Bass", "Drums", "Live Drums"]


def kind_of(pid, group):
    if group in ("Drums", "Live Drums"):
        return "drums"
    if group == "Bass":
        return "bass"
    if pid.startswith("guitar"):
        return "pluck"
    if group in ("Rhodes", "Keys", "Soft Keys") or pid in SUSTAINED_STRINGS:
        return "chords"
    if "pizz" in pid or "stac" in pid:
        return "pluck"
    if "stab" in pid or pid == "horns.section":
        return "stabs"
    return "line"


def phrase(kind):
    """Notes as (start beat, beats held, key, velocity)."""
    out = []
    if kind == "chords":
        for i, c in enumerate(PROGRESSION):
            out += [(i * 2 + j * 0.03, 1.9, k, 80) for j, k in enumerate(CHORD[c]["v"])]
        out += [(8 + j * 0.03, 4.0, k, 96) for j, k in enumerate(CHORD["Em7"]["v"])]
    elif kind == "line":
        out = list(LINE)
    elif kind == "pluck":
        for bar, c in enumerate(PROGRESSION[:2]):
            for step, k, v in zip(RHYTHM_A, CHORD[c]["m"], ACCENT):
                out.append((bar * 4 + step / 4.0, 0.35, k, v))
        out.append((8, 3.0, CHORD["Em7"]["m"][0], 90))
    elif kind == "stabs":
        for bar, c in enumerate(PROGRESSION[:2]):
            for t, d, v in HORN_HITS:
                out += [(bar * 4 + t, d, k, v) for k in CHORD[c]["h"]]
    elif kind == "bass":
        for bar, c in enumerate(PROGRESSION[:2]):
            r = CHORD[c]["r"]
            out += [(bar * 4, 0.9, r, 100), (bar * 4 + 1.5, 0.4, r, 76), (bar * 4 + 2.5, 0.4, r + 12, 70), (bar * 4 + 3, 0.9, r + 7, 88)]
        out.append((8, 3.0, CHORD["C"]["r"], 96))
    elif kind == "drums":
        roles = list(GROOVES["ygana"]["roles"])
        out = [(t, d, k, v) for t, d, k, v in groove_hits(lcg(7), GROOVES["ygana"], roles, 0, 2, dur=0.12, jitter=0.006)]
    return out


def key_range(inst_patches, pid):
    p = inst_patches[pid]
    if p.get("stack"):
        ranges = []
        for layer in p["stack"]:
            lo, hi = key_range(inst_patches, layer["patch"])
            t = layer.get("transpose", 0)
            ranges.append((lo - t, hi - t))
        lo, hi = max(r[0] for r in ranges), min(r[1] for r in ranges)
        return (lo, hi) if lo <= hi else (min(r[0] for r in ranges), max(r[1] for r in ranges))
    zones = p.get("zones") or []
    return min(z["lk"] for z in zones), max(z["hk"] for z in zones)


def fit(notes, lo, hi, kind):
    """Move the phrase by whole octaves to where the patch has samples (drums keep their keys)."""
    if kind == "drums" or not notes:
        return notes
    best = None
    for k in range(-5, 6):
        outside = sum(1 for n in notes if not lo <= n[2] + 12 * k <= hi)
        score = (outside, abs(k))
        if best is None or score < best[0]:
            best = (score, k)
    shift = 12 * best[1]
    return [(t, d, key + shift, v) for t, d, key, v in notes]


def encode(audio, sr, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "a.wav")
        sf.write(wav, audio, sr, subtype="PCM_16")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-c:a", "libvorbis", "-q:a", "4", dst], check=True)


def db(x):
    return round(20 * math.log10(max(x, 1e-9)), 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--instrument", required=True)
    ap.add_argument("--datasets", default="datasets")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", help="comma-separated patch ids (default: all)")
    ap.add_argument("--sr", type=int, default=44100)
    a = ap.parse_args()

    with open(a.instrument, encoding="utf-8") as fh:
        man = json.load(fh)
    patches = {p["id"]: p for p in man["patches"]}
    inst = Instrument.load(a.instrument)
    engine = Engine(inst, a.datasets, sr=a.sr, cache_mb=500)
    order = {g: i for i, g in enumerate(GROUP_ORDER)}
    ids = sorted(patches, key=lambda pid: (order.get(patches[pid].get("group", ""), 99), list(patches).index(pid)))
    if a.only:
        ids = [i for i in ids if i in a.only.split(",")]
    meta_dir = os.path.join(a.out, "meta")
    os.makedirs(meta_dir, exist_ok=True)
    t0 = time.time()
    for n, pid in enumerate(ids, 1):
        meta_path = os.path.join(meta_dir, pid + ".json")
        if os.path.exists(meta_path) and os.path.exists(os.path.join(a.out, "audio", pid + ".ogg")):
            continue                                    # done in an earlier run
        p = patches[pid]
        kind = kind_of(pid, p.get("group", ""))
        lo, hi = key_range(patches, pid)
        notes = [Note(t * SPB, d * SPB, k, v, 0) for t, d, k, v in fit(phrase(kind), lo, hi, kind)]
        audio, stats = engine.render(notes, patch=pid, tail_s=1.0)
        mono = np.abs(audio).max(axis=1)
        loud = np.nonzero(mono > 10 ** (-60 / 20))[0]          # drop the silence after the tail has died away
        if loud.size:
            end = min(audio.shape[0], int(loud[-1]) + int(0.25 * a.sr))
            audio = audio[:end]
            stats["seconds"] = round(end / a.sr, 2)
            mono = mono[:end]
        active = audio[mono > 10 ** (-50 / 20)]
        rms = float(np.sqrt(np.mean(active ** 2))) if active.size else 0.0
        encode(audio, a.sr, os.path.join(a.out, "audio", pid + ".ogg"))
        meta = {"id": pid, "name": p.get("name", pid), "group": p.get("group", ""), "note": p.get("note", ""), "kind": kind,
                "phrase": KIND_TEXT[kind], "seconds": stats["seconds"], "peak_db": db(stats["peak"]), "rms_db": db(rms),
                "notes": len(notes), "notes_without_sample": stats["notes_without_sample"]}
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False)
        print(f"[{n}/{len(ids)}] {pid}: {kind}, {stats['seconds']} s, peak {meta['peak_db']} dB, rms {meta['rms_db']} dB, "
              f"{stats['notes_without_sample']} notes without a sample ({time.time() - t0:.0f} s)", flush=True)
    rows = []
    for pid in ids:
        mp = os.path.join(meta_dir, pid + ".json")
        if os.path.exists(mp):
            with open(mp, encoding="utf-8") as fh:
                rows.append(json.load(fh))
    out = {"genre": man.get("genre", ""), "bpm": BPM, "progression": PROGRESSION, "patches": rows}
    with open(os.path.join(a.out, "audition.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    print(f"done: {len(rows)} patches")


if __name__ == "__main__":
    main()
