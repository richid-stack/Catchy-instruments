#!/usr/bin/env python3
"""Build the whole library for the Catchy Player: one instrument per genre with every sound in its all-in-one.

    python3 -I player/build_library.py --datasets datasets --out <pack folder> [--genres afrobeat,rnb]

The all-in-one of each genre holds every sound of that genre's single instruments (bass, keys, strings, drums, guitars ...),
under the same ids, so one set per genre is the whole palette, and no sample is stored twice. The sounds that are only layers of
another sound (the violin section inside the string ensemble, say) are listed too: they are good sounds on their own.

The samples of the private tier stay out of git: write the pack outside the repository.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_pack  # noqa: E402

GENRES = {"afrobeat": "Afrobeat", "amapiano": "Amapiano", "rnb": "R&B", "trap": "Trap", "drill": "Drill"}


def manifest_of(genre):
    folder = os.path.join(HERE, "..", "generated-instruments", genre, "all-in-one")
    for name in ("instrument.private.json", "instrument.json"):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
    raise SystemExit(f"no all-in-one for {genre}")


def patch_ids(path):
    with open(path, encoding="utf-8") as fh:
        man = json.load(fh)
    ids = [p["id"] for p in man["patches"]]
    first = man.get("default_patch")
    if first in ids:                                # the default sound opens first
        ids.remove(first)
        ids.insert(0, first)
    return ids


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--datasets", default="datasets")
    ap.add_argument("--out", required=True)
    ap.add_argument("--genres", default=",".join(GENRES))
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--reuse", action="store_true", help="keep samples an earlier build already wrote (after adding a few sounds)")
    a = ap.parse_args()
    for g in [x for x in a.genres.split(",") if x]:
        if g not in GENRES:
            raise SystemExit(f"unknown genre {g}; known: {', '.join(GENRES)}")
        path = manifest_of(g)
        ids = patch_ids(path)
        print(f"{g}: {len(ids)} sounds from {os.path.relpath(path)}", flush=True)
        build_pack.build_instrument(path, a.datasets, ids, g, GENRES[g], a.out, jobs=a.jobs, genre=GENRES[g], reuse=a.reuse)


if __name__ == "__main__":
    main()
