#!/usr/bin/env python3
"""Zip the sounds of a pack folder into parts of at most --max-mib each, for places that limit the size of one file.

    python3 -I player/zip_sounds.py --pack <pack folder> --out <folder> --name afrobeat --only instruments/afrobeat [--max-mib 90]

The zips hold only songs/ and instruments/ (no app). The Windows app puts any number of them together, and a sound
that is split over two zips is whole again once they are all imported. Ogg files do not shrink, so a part is about --max-mib.
"""
import argparse
import os
import zipfile


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--only", action="append", help="a folder of the pack (instruments/afrobeat, songs/velvet-hours); repeat for several; default: everything")
    ap.add_argument("--max-mib", type=float, default=90.0)
    a = ap.parse_args()
    limit = int(a.max_mib * 1024 * 1024)
    roots = a.only or ["songs", "instruments"]
    files = []
    for r in roots:
        base = os.path.join(a.pack, r)
        if os.path.isfile(base):
            files.append(r)
            continue
        for d, _, fs in os.walk(base):
            for f in fs:
                files.append(os.path.relpath(os.path.join(d, f), a.pack).replace(os.sep, "/"))
    files.sort()
    os.makedirs(a.out, exist_ok=True)
    parts, cur, size = [], [], 0
    for f in files:
        n = os.path.getsize(os.path.join(a.pack, f))
        if cur and size + n + 200 > limit:
            parts.append(cur)
            cur, size = [], 0
        cur.append(f)
        size += n + 200
    if cur:
        parts.append(cur)
    for i, part in enumerate(parts, 1):
        path = os.path.join(a.out, f"{a.name}-{i}.zip" if len(parts) > 1 else f"{a.name}.zip")
        with zipfile.ZipFile(path, "w") as z:
            for f in part:
                info = zipfile.ZipInfo(f, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED if f.endswith((".ogg", ".mid")) else zipfile.ZIP_DEFLATED
                with open(os.path.join(a.pack, f), "rb") as fh:
                    z.writestr(info, fh.read())
        print(f"{path}: {os.path.getsize(path) / 1048576:.1f} MiB, {len(part)} files")


if __name__ == "__main__":
    main()
