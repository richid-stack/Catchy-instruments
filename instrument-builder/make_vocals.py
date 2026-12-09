#!/usr/bin/env python3
"""Write the spec of a genre's Vocals instrument from the vocal files in the packs.

    python3 -I instrument-builder/make_vocals.py --genre rnb            # writes generated-instruments/rnb/vocals/spec.json
    python3 -I instrument-builder/make_vocals.py --genre rnb --list     # only prints what would be in it

Producer packs name their vocals by tempo, key and a few words of the lyric ("91V_JVR_70_vocal_hook_take_you_back_dry_Em.wav"),
so each vocal becomes one key of a kit patch with a readable name: "Take you back · Em · 70 BPM". A patch holds one kind (hooks, phrases,
adlibs, one-shots, chops, stacks), dry or wet, sorted by key so the vocals that fit a song are together. The vocals play to their
end when the key goes down (a new hook or phrase cuts the one before it) and are not re-pitched: the key only picks the vocal.

Most vocals come from the private tier: that is for private builds, and the pack licences must be cleared before any of it is sold.
"""
import argparse
import gzip
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")

NOTES = {"C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8, "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11}
KEY_RX = re.compile(r"^([A-Ga-g][#b]?)(m|min|Min|MIN|maj|Maj|MAJ)?$")
BPM_RX = re.compile(r"^(\d{2,3})(?:bpm|BPM)?$")
NOISE = {"91v", "jvr", "pw", "jsb", "vbnd", "afp", "aae", "fa", "ba", "kit", "vocal", "vocals", "vox", "one", "shot", "hook", "phrase", "adlib", "adlibs", "chop", "chops",
         "stack", "stacks", "resampled", "ambient", "dry", "wet", "choir", "bpm", "loop", "melody"}

PREFIX = {"91v", "jvr", "pw", "jsb", "vbnd", "afp", "aae", "fa", "ba", "kit", "dry", "wet"}      # pack codes and the dry/wet word: never part of a name


def norm_key(root, minor):
    """"Bb", "d#" -> "Bb", "D#" ; minor adds an m."""
    return root[0].upper() + root[1:].lower() + ("m" if minor else "")


TIER = {"stargate-sample-pack": "clean"}        # every other pack is in the private tier


def tier_of(pack):
    return TIER.get(pack, "research-private")


# What goes in each patch, per genre: id, name, which pack and folder, what the pack calls it, and a note for the sound list.
RNB = "91vocals-jaded-vinyl-rnb-soul"
PW = "pure-water-rnb-flips"
ESS = "afrobeats-and-amapiano-essentials"
BAMBA = "bamba"
AMA = "amaterasu-ethnic-one-shot-kit-free-version"
ORIAH = "oriah-dlala-ipiano-amapiano-vibes-wav-midi-arcadia"
STAR = "stargate-sample-pack"
JAZZ = "jazzfeezy-jazzfeezy-x-sikky-beats-verified-bounce-nu-drill"
GENRES = {
    "rnb": {
        "name": "R&B Vocals",
        "description": "Real sung R&B vocals from the Jaded and Pure Water packs, one on each key: whole hooks and phrases (dry, or with their own reverb and tape), adlibs, one-shot words and runs, vocal chops and harmony stacks. Each key's name is the lyric, the key of the song and its tempo.",
        "patches": [
            ("hooks", "Hooks", "Sung hooks, dry. One on each key, sorted by key. A new hook cuts the one before.", [(RNB, r"/loops/Vocal_Loops/Vocal_Hooks/Dry/")], True),
            ("hooks_wet", "Hooks (wet)", "The same kind of hooks with their reverb, delay and tape.", [(RNB, r"/loops/Vocal_Loops/Vocal_Hooks/Wet/")], True),
            ("phrases", "Phrases", "Sung phrases, lead and harmonies, dry.", [(RNB, r"/loops/Vocal_Loops/Vocal_Phrases/Dry/"), (PW, r"/loops/Vocal_Loops/Vocal_Phrases/")], True),
            ("phrases_wet", "Phrases (wet)", "Sung phrases with their own space.", [(RNB, r"/loops/Vocal_Loops/Vocal_Phrases/Wet/")], True),
            ("adlibs", "Adlibs", "Short adlibs and ad-lib stacks, dry and wet.", [(RNB, r"/loops/Vocal_Loops/Vocal_Adlibs/"), (PW, r"/loops/Vocal_Loops/Vocal_Adlibs/")], False),
            ("oneshots", "One-shots", "Single words, runs and accents: eeh yah, hold up, oh yeah, soulful run, risers.", [(RNB, r"/one_shots/Vocal_One_Shots/")], False),
            ("chops", "Chops", "Vocal chops from Pure Water.", [(PW, r"/loops/Vocal_Loops/Vocal_Chops/")], False),
            ("stacks", "Stacks", "Stacked harmonies, dry.", [(PW, r"/loops/Vocal_Loops/Vocal_Stacks/Dry/")], True),
        ],
    },
    "afrobeat": {
        "name": "Afrobeat Vocals",
        "description": "Vocals for Afrobeat: the long vocal loops of the Afroplug Afrobeats and Amapiano Essentials pack, the Bamba vocal instruments (dry and with their space) and the Amaterasu choir one-shots, one on each key and named by what they are, their key and tempo.",
        "patches": [
            ("loops", "Vocal loops", "Sung and chanted vocal loops, with their key and tempo in the name.", [(ESS, r"/Melody_Loops/Vocal_Loops/")], True),
            ("bamba", "Vocal instruments", "Bamba's vocal instruments, dry: sustained vocal lines in C minor at 140 BPM.", [(BAMBA, r"/Loops/Vocal Instruments/DRY/")], True),
            ("bamba_wet", "Vocal instruments (wet)", "The same lines with their effects.", [(BAMBA, r"/Loops/Vocal Instruments/WET/")], True),
            ("choir", "Choir", "Choir one-shots: held chords and calls.", [(AMA, r"/ONE SHOT/CHOIR/")], False),
        ],
    },
    "amapiano": {
        "name": "Amapiano Vocals",
        "description": "Vocals for Amapiano: the vocal loops of the Afroplug Essentials pack and the Oriah Dlala vocal chops and chants, one on each key.",
        "patches": [
            ("loops", "Vocal loops", "Sung and chanted vocal loops, with their key and tempo in the name.", [(ESS, r"/Melody_Loops/Vocal_Loops/")], True),
            ("chops", "Chops", "Vocal chops and vocal loops from the Oriah Dlala kits (112 to 115 BPM) and the chants.", [(ORIAH, r"/Vocals (&|and) Other[s]? [Ll]oops/"), (ORIAH, r"/Vocal Chants/")], False),
        ],
    },
    "trap": {
        "name": "Trap Vocals",
        "description": "Vocal one-shots for trap from the Stargate sample pack: short words and shouts, one on each key.",
        "patches": [("oneshots", "One-shots", "Short words and shouts.", [(STAR, r"/microlag/One-Shots/Vocals/")], False)],
    },
    "drill": {
        "name": "Drill Vocals",
        "description": "Vocal one-shots for drill from the Verified Bounce pack: short words and chops, one on each key.",
        "patches": [("oneshots", "One-shots", "Short words and chops.", [(JAZZ, r"/one_shots/vocals/")], False)],
    },
}


def parse(path):
    """tempo, key and a title from a vocal's file name."""
    stem = os.path.splitext(path.rsplit("/", 1)[-1])[0]
    stem = re.sub(r"([a-z])([A-Z])\2{2,}", r"\1 \2\2\2", stem)         # "ChoirRRRRRR" is "Choir RRR"
    toks = [re.sub(r"[()]", "", t) for t in re.split(r"[_ ]+", stem)]
    toks = [t for t in toks if t]
    bpm = key = None
    rest = []
    for t in toks:
        m = BPM_RX.match(t)
        if m and bpm is None and 60 <= int(m.group(1)) <= 200:
            bpm = int(m.group(1))
            continue
        gm = re.match(r"^([A-G][#b]?)(m|min|maj|Min|Maj)?(\d{2,3})(?:BPM|bpm)?$", t)   # "Abm112BPM": key and tempo glued together
        if gm and bpm is None and key is None and 60 <= int(gm.group(3)) <= 200:
            bpm = int(gm.group(3))
            key = norm_key(gm.group(1), bool(gm.group(2)) and gm.group(2).lower().startswith("m") and gm.group(2).lower() != "maj")
            continue
        km = re.match(r"^([A-G][#b]?)(min|maj|Min|Maj|MIN|MAJ)$", t)         # "Cmin" or "Gmaj" is a key wherever it stands
        if km and key is None:
            key = norm_key(km.group(1), km.group(2).lower() == "min")
            continue
        rest.append(t)
    # the key is the last word, or the last two ("G Maj", "C min")
    if rest and key is None:
        last = rest[-1]
        km = KEY_RX.match(last)
        if km and km.group(1).upper() in NOTES and (km.group(2) or len(last) <= 2) and not (len(last) == 1 and last.upper() in "ABCDEFG" and len(rest) > 1 and last.islower()):
            key = norm_key(km.group(1), bool(km.group(2)) and km.group(2).lower().startswith("m") and km.group(2).lower() != "maj")
            rest = rest[:-1]
        elif last.lower() in ("maj", "min") and len(rest) > 1 and rest[-2].upper() in NOTES:
            key = norm_key(rest[-2], last.lower() == "min")
            rest = rest[:-2]
    tail = rest[-1] if len(rest) > 1 and re.fullmatch(r"[1-9]\d?", rest[-1]) else None      # "Vocal 2", "Chants 2": a take number is part of the name
    words = [t for t in rest if t.lower() not in NOISE and not t.isdigit()]
    if words and tail:
        words.append(tail)
    if not words:                                   # a name that is only "Vocal 2" or "Choir 1": keep the word and its number
        words = [t for t in rest if t.lower() not in PREFIX]
        words = [t for i, t in enumerate(words) if not t.isdigit() or (i == len(words) - 1 and not t.startswith("0"))]
        if not words:
            words = [stem]
    title = " ".join(words)
    title = title[0].upper() + title[1:]
    wet = bool(re.search(r"(?i)(^|[_ /])wet([_ /.]|$)", path))
    return {"bpm": bpm, "key": key, "title": title, "wet": wet}


def sort_key(item):
    k = item["key"]
    root = NOTES.get(k.rstrip("m").upper(), 99) if k else 99
    return (root, 1 if k and k.endswith("m") else 0, item["title"].lower(), item["path"])


FIX = {"dont": "don't", "whos": "who's", "ive": "I've", "ill": "I'll", "its": "it's", "bout": "'bout", "rnb": "R&B", "im": "I'm", "cant": "can't",
       "wont": "won't", "didnt": "didn't", "thats": "that's", "youre": "you're", "lets": "let's", "i": "I"}


def nice(title):
    def one(w):
        if w.lower() in FIX:
            return FIX[w.lower()]
        if w.isupper() and len(w) > 2 and len(set(w)) > 1:
            return w.capitalize()
        return w
    words = [one(w) for w in title.split()]
    out = " ".join(words)
    return out[0].upper() + out[1:]


def slot_name(item, mark_wet=False):
    bits = [nice(item["title"]) + (" (wet)" if mark_wet and item["wet"] else "")]
    if item["key"]:
        bits.append(item["key"])
    if item["bpm"]:
        bits.append(f"{item['bpm']} BPM")
    return " · ".join(bits)


def load_pack(inv_dir, pack):
    with gzip.open(os.path.join(inv_dir, pack + ".jsonl.gz"), "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def catalogue(genre, inv_dir):
    out = []
    cache = {}
    for pid, name, note, sources, cut in GENRES[genre]["patches"]:
        items, seen = [], set()
        for pack, rx in sources:
            recs = cache.setdefault(pack, load_pack(inv_dir, pack))
            for r in recs:
                if re.search(rx, "/" + r["path"]) and r["path"] not in seen:
                    seen.add(r["path"])
                    items.append({"pack": pack, "path": r["path"], "dur": r.get("dur_s") or 0.0, "pitched": bool(r.get("pitched")), **parse(r["path"])})
        out.append((pid, name, note, cut, sorted(items, key=sort_key)))
    return out


def make_spec(genre, inv_dir, first_key=36, max_keys=61):
    g = GENRES[genre]
    patches = []
    for pid, name, note, cut, items in catalogue(genre, inv_dir):
        if not items:
            continue
        items = items[:max_keys]
        slots = []
        mixed = len({it["wet"] for it in items}) > 1                   # dry and wet in one patch: say which
        seen = {}
        for n, it in enumerate(items):
            fname = it["path"].rsplit("/", 1)[-1]
            nm = slot_name(it, mixed)
            seen[nm] = seen.get(nm, 0) + 1
            if seen[nm] > 1:                                           # two takes with the same name
                nm += f" ({seen[nm]})"
            s = {"key": first_key + n, "name": nm, "pack": it["pack"], "tier": tier_of(it["pack"]), "rr": 1, "peak_db": -3, "full": True,
                 "include": "(?i)" + re.escape(it["path"].rsplit("/", 1)[0] + "/"), "name_include": "^" + re.escape(fname) + "$"}
            if cut:
                s["grp"] = 1
                s["off_by"] = 1
            slots.append(s)
        patches.append({
            "id": pid, "name": name, "note": f"{note} {len(items)} vocals on keys {first_key} to {first_key + len(items) - 1}.",
            "source": {"tier": tier_of(items[0]["pack"]), "mode": "kit", "pack": items[0]["pack"], "options": {"slots": slots}},
            "voice": {"attack_s": 0.003, "release_s": 0.25}, "key_names": True,
            "measure": {"keys": [first_key, first_key + len(items) - 1, 3], "vel": 100, "dur": 1.0, "window_s": 1.0},
        })
    return {
        "name": g["name"], "genre": genre, "type": "vocals", "description": g["description"], "default_patch": patches[0]["id"],
        "match_loudness": True, "target_rms_db": -26.0, "max_trim_db": 18, "patches": patches,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--genre", required=True, choices=sorted(GENRES))
    ap.add_argument("--inventory", default=os.path.join(ROOT, "analysis", "inventory"))
    ap.add_argument("--out", help="folder for spec.json (default generated-instruments/<genre>/vocals)")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    spec = make_spec(a.genre, a.inventory)
    for p in spec["patches"]:
        slots = p["source"]["options"]["slots"]
        print(f"{p['id']}: {len(slots)} vocals")
        if a.list:
            for s in slots:
                print(f"   {s['key']:3d}  {s['name']}")
    if not a.list:
        out = a.out or os.path.join(ROOT, "generated-instruments", a.genre, "vocals")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "spec.json"), "w", encoding="utf-8") as fh:
            json.dump(spec, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print("wrote", os.path.join(out, "spec.json"))


if __name__ == "__main__":
    main()
