#!/usr/bin/env python3
"""Pack the Catchy Player and a pack folder into zip files of at most --max-mib each.

    python3 -I player/package.py --pack <pack folder> --out <folder for the zips> [--max-mib 30]

Every zip unpacks into one top-level folder (Catchy-Player/), so that unzipping all of them into the same place gives
the complete player: the first zip holds the app and the first instrument set, the others hold songs and instrument sets.
Ogg files do not shrink in a zip, so the zips are about as big as their contents.
"""
import argparse
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = "Catchy-Player"
APP_FILES = ["index.html", "player.css", "app.js", "visuals.js", "icons.js", "fx.js", "art.js", "serve.py", "library.py", "engine/engine.js", "engine/worklet-src.js",
             "engine/worklet.js"]
LAUNCHERS = {"start-windows.bat": 0o644, "start-mac-linux.command": 0o755, "START-HERE.txt": 0o644, "SFZ-HOW-TO.txt": 0o644}


def files_of(folder):
    out = []
    for r, _, fs in os.walk(folder):
        for f in sorted(fs):
            out.append(os.path.join(r, f))
    return sorted(out)


def add(z, src, arc, mode=0o644):
    info = zipfile.ZipInfo(f"{TOP}/{arc}", date_time=(2026, 1, 1, 0, 0, 0))
    info.external_attr = (0o100000 | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    with open(src, "rb") as fh:
        z.writestr(info, fh.read())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-mib", type=float, default=30.0)
    a = ap.parse_args()
    limit = int(a.max_mib * 1024 * 1024) - 256 * 1024          # a little room for the zip's own headers
    os.makedirs(a.out, exist_ok=True)

    # the groups: the app, then each song folder and each instrument set
    app = [(os.path.join(HERE, f), f) for f in APP_FILES] + [(os.path.join(HERE, "launchers", f), f) for f in LAUNCHERS]
    fonts = os.path.join(HERE, "fonts")                         # the type travels with the app ...
    if os.path.isdir(fonts):
        app += [(os.path.join(fonts, f), f"fonts/{f}") for f in sorted(os.listdir(fonts)) if os.path.isfile(os.path.join(fonts, f))]
    groups = []
    photos = os.path.join(HERE, "photos")                       # ... and each instrument photo is a small group of its own, packed like the rest
    for f in sorted(os.listdir(photos)) if os.path.isdir(photos) else []:
        p = os.path.join(photos, f)
        if os.path.isfile(p):
            groups.append((f"photos/{f}", [(p, f"photos/{f}")], os.path.getsize(p)))
    for kind in ("instruments", "songs"):
        base = os.path.join(a.pack, kind)
        for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            fl = [(p, os.path.relpath(p, a.pack).replace(os.sep, "/")) for p in files_of(os.path.join(base, d))]
            groups.append((f"{kind}/{d}", fl, sum(os.path.getsize(p) for p, _ in fl)))
    app_size = sum(os.path.getsize(p) for p, _ in app)
    bins = [[app_size, app, []]]
    for name, fl, size in sorted(groups, key=lambda g: -g[2]):
        if size > limit:
            raise SystemExit(f"{name} alone is {size / 1048576:.1f} MiB, over the limit")
        for b in bins:
            if b[0] + size <= limit:
                b[0] += size
                b[2].append(name)
                b[1].extend(fl)
                break
        else:
            bins.append([size, list(fl), [name]])
    for i, (size, fl, names) in enumerate(bins, 1):
        label = "player-and-" if i == 1 else ""
        label += "-".join(n.split("/")[1] for n in names if not n.startswith("photos/")) or "app"
        path = os.path.join(a.out, f"{i}-{label[:60]}.zip")
        with zipfile.ZipFile(path, "w") as z:
            for src, arc in fl:
                add(z, src, arc, LAUNCHERS.get(arc, 0o644))
        shown = [n for n in names if not n.startswith("photos/")]
        photos_in = len(names) - len(shown)
        print(f"{path}: {os.path.getsize(path) / 1048576:.1f} MiB ({', '.join(shown) or 'app only'}{f', {photos_in} photos' if photos_in else ''})")


if __name__ == "__main__":
    main()
