#!/usr/bin/env python3
"""Render a MIDI file through a built instrument.

    python3 -I audio-engine/render.py --instrument generated-instruments/afrobeat/piano/instrument.json \
        --datasets datasets --patch grand --midi song.mid --out song.wav

An all-in-one instrument has parts (a patch per MIDI channel); --parts plays every channel of the file through its part.
--stems-dir (with --parts) also writes one 24-bit WAV per part. All stems have the length of the mix and the mix's scale,
so they add up to it sample for sample and line up when dropped into a DAW at bar 1.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sampler.engine import Engine, write_wav  # noqa: E402
from sampler.instrument import Instrument  # noqa: E402
from sampler.midi import notes_from_midi, read_midi  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--instrument", required=True)
    ap.add_argument("--datasets", default="datasets")
    ap.add_argument("--patch")
    ap.add_argument("--midi", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sr", type=int, default=44100)
    ap.add_argument("--no-pedal", action="store_true")
    ap.add_argument("--parts", action="store_true", help="play each MIDI channel through the instrument's parts")
    ap.add_argument("--stems-dir", help="with --parts: also write each part as its own 24-bit WAV into this directory")
    args = ap.parse_args()

    if args.stems_dir and not args.parts:
        sys.exit("--stems-dir needs --parts")
    inst = Instrument.load(args.instrument)
    if args.patch and args.patch not in inst.patches:
        sys.exit(f"unknown patch {args.patch!r}; choose from {', '.join(inst.patches)}")
    notes = notes_from_midi(read_midi(args.midi), pedal=not args.no_pedal)
    engine = Engine(inst, args.datasets, sr=args.sr)
    if args.parts:
        if not inst.parts:
            sys.exit("this instrument has no parts")
        stems = {} if args.stems_dir else None
        audio, stats = engine.render_parts(notes, stems=stems)
        if stems:
            os.makedirs(args.stems_dir, exist_ok=True)
            for name, stem in stems.items():
                safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.lower())
                write_wav(os.path.join(args.stems_dir, f"{safe}.wav"), stem, args.sr, subtype="PCM_24")
            stats["stems"] = sorted(stems)
    else:
        audio, stats = engine.render(notes, patch=args.patch)
    write_wav(args.out, audio, args.sr)
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
