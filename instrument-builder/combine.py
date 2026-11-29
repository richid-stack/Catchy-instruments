#!/usr/bin/env python3
"""Build a genre's all-in-one instrument from its finished instruments.

    python3 -I instrument-builder/combine.py --spec generated-instruments/afrobeat/all-in-one/spec.json \
        --datasets datasets --allow-private

The spec names the instruments (directories next to the all-in-one's own, each with its instrument.json):

    {"name": "Afrobeat All-in-One", "genre": "afrobeat", "description": "...",
     "instruments": [{"dir": "drums", "label": "Drums", "parts": [
                        {"name": "Drums", "channel": 9, "part": "kit", "demo": "demo/drums.mid", "target_lufs": -21}]}, ...]}

`dir` is also the id prefix (patches become drums.kit, bass.finger, ...). Each part is one MIDI channel: `part` is the patch it
plays (default: the instrument's default), `demo` a MIDI file (relative to the genre directory) and `target_lufs` the level
the part is balanced to. One instrument can have several parts (a second line on its own channel).
The result is written to instrument.json (every pack clean) or instrument.private.json next to the spec.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

from instrument_builder.combine import CombineError, balance_parts, combine, load_manifest  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--datasets", default="datasets")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()
    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    here = os.path.dirname(os.path.abspath(args.spec))
    genre_dir = os.path.dirname(here)
    entries, targets = [], {}
    try:
        for item in spec["instruments"]:
            entries.append({"label": item["label"], "prefix": item["dir"], "parts": item["parts"],
                            "manifest": load_manifest(os.path.join(genre_dir, item["dir"]), args.allow_private)})
            for part in item["parts"]:
                if part.get("demo") and "target_lufs" in part:
                    targets[part["name"]] = (os.path.join(genre_dir, part["demo"]), part["target_lufs"])
        manifest = combine(entries, spec["name"], spec.get("genre"), spec.get("description", ""))
        report = balance_parts(manifest, args.datasets, targets) if targets else {}
    except CombineError as e:
        sys.exit(f"error: {e}")
    out = os.path.join(here, "instrument.json" if manifest["distributable"] else "instrument.private.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, separators=(",", ":"))
    with open(os.path.join(here, "combine-report.json" if manifest["distributable"] else "combine-report.private.json"), "w", encoding="utf-8") as fh:
        json.dump({"parts": report, "patches": len(manifest["patches"])}, fh, indent=1)
    for part in manifest["parts"]:
        print(f"channel {part['channel'] + 1:2d}  {part['name']:10s} {part['patch']:26s} {part['gain_db']:+5.1f} dB")
    print(f"wrote {out}: {len(manifest['patches'])} patches, {len(manifest['parts'])} parts, distributable={manifest['distributable']}")


if __name__ == "__main__":
    main()
