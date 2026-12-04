"""What a pack folder holds: the songs and instrument sets in it. No dependencies, so that serve.py runs on a plain Python."""
import json
import os

PACK_FORMAT = "catchy-player-pack/1"


def scan_library(root):
    """What a pack folder holds, read from the song.json and instrument.json files in it."""
    lib = {"format": PACK_FORMAT, "songs": [], "instruments": []}
    sdir = os.path.join(root, "songs")
    for d in sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []:
        p = os.path.join(sdir, d, "song.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                s = json.load(fh)
            lib["songs"].append({"id": s["id"], "title": s["title"], "genre": s.get("genre", ""), "bpm": s["bpm"], "key": s["key"],
                                 "seconds": s["seconds"], "path": f"songs/{d}/song.json"})
    idir = os.path.join(root, "instruments")
    for d in sorted(os.listdir(idir)) if os.path.isdir(idir) else []:
        p = os.path.join(idir, d, "instrument.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                m = json.load(fh)
            lib["instruments"].append({"id": m["id"], "name": m["name"], "genre": m.get("genre", ""), "path": f"instruments/{d}/instrument.json",
                                       "patches": m.get("listed", [])})
    return lib
