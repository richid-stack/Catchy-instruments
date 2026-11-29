#!/usr/bin/env python3
"""Master a WAV file to a loudness target.

    python3 -I audio-engine/master.py --in mix.wav --out mix-master.wav --preset warm --lufs -14 --ceiling -1
    python3 -I audio-engine/master.py --list

Presets: clean (transparent), warm, open, heavy. Prints what was measured before and after.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import soundfile as sf  # noqa: E402

from sampler.master import PRESETS, master  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="src")
    ap.add_argument("--out")
    ap.add_argument("--preset", default="clean", choices=sorted(PRESETS))
    ap.add_argument("--lufs", type=float, help="loudness target (default: the preset's)")
    ap.add_argument("--ceiling", type=float, default=-1.0, help="true-peak ceiling in dBTP (default -1)")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        for name, p in PRESETS.items():
            print(f"{name:6s} {p['target_lufs']:>5.1f} LUFS  {p['description']}")
        return
    if not (args.src and args.out):
        ap.error("--in and --out are required")
    audio, sr = sf.read(args.src, dtype="float32", always_2d=True)
    out, report = master(audio, sr, preset=args.preset, target_lufs=args.lufs, ceiling_db=args.ceiling)
    sf.write(args.out, out, sr, subtype="PCM_24")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
