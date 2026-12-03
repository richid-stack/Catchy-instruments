#!/usr/bin/env python3
"""Give each genre its own voicing of the soft sounds (Rhodes, mallets, soft winds, soft keys).

    python3 -I instrument-builder/genre_voicing.py            # rewrite the specs
    python3 -I instrument-builder/genre_voicing.py --check    # exit 1 if a spec is not what the profiles give

The recordings are the same in every genre, so the genre has to come from what is done to them. R&B is the reference (hand-tuned: dreamy,
warm, long tails, tape sway). Every other genre's chains are derived from the R&B chain of the same patch by its profile, so the
five stay in step and a change to R&B carries through when this is run again:

- tone: how bright (low-pass, high shelf, presence), how thin or full the lows are
- space: reverb length, size and darkness
- echo: always a dotted eighth at the genre's tempo, with the genre's amount and brightness
- motion: tape wobble and drift, chorus speed, tempo-synced pans
- release: how long a note rings after the key is let go

Each genre also has patches that only it has (Highlife Marimba, Pump Keys, Ice Bells, Dark Piano and so on), written here as small
changes to one of the shared patches. The tremolo, width and compressor settings of the R&B chain are kept, so the mono safety
(narrowed spaced-microphone recordings) carries over.
"""
import argparse
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "audio-engine"))

from sampler.fx import validate_fx  # noqa: E402

FAMILIES = ("rhodes", "mallets", "softwinds", "softkeys")
REFERENCE = "rnb"
REFERENCE_BPM = 68.0
BPM = {"rnb": 68.0, "afrobeat": 104.0, "amapiano": 112.0, "trap": 140.0, "drill": 136.0}
MARK = " Genre voicing: "

PROFILES = {
    "afrobeat": {
        "says": "sunny, bright and dry, with short rooms and a light echo so the rhythm stays in front",
        "lp_mult": 1.6, "lp_max": 14000, "hs_add": 4.0, "low_add": -0.5, "hp_mult": 1.0, "presence": (3800, 2.0),
        "rv_decay": 0.4, "rv_mix": 0.55, "rv_pre": 0.5, "rv_hc": 1.3,
        "dl_mix": 0.55, "dl_fb": 0.65, "dl_lp": 1.5,
        "tape": 0.35, "chorus_rate": 3.0, "chorus_mix": 0.85, "release": 0.7, "trem_rate": 1.35, "trem_depth": 1.2,
    },
    "amapiano": {
        "says": "airy and jazzy, clear in the lows with a bright top, a wide medium room and quick chorus shimmer",
        "lp_mult": 1.3, "lp_max": 13000, "hs_add": 5.0, "low_add": -2.0, "hp_mult": 1.2, "presence": (2800, 1.0),
        "rv_decay": 0.65, "rv_mix": 0.85, "rv_pre": 1.0, "rv_hc": 1.2,
        "dl_mix": 0.75, "dl_fb": 0.9, "dl_lp": 1.3,
        "tape": 0.5, "chorus_rate": 1.5, "chorus_mix": 1.1, "release": 0.85, "trem_rate": 1.1, "trem_depth": 1.3,
    },
    "trap": {
        "says": "dark, cold and spacious, with a long dark reverb, a deep echo and an eerie tape detune",
        "lp_mult": 0.55, "lp_min": 2500, "hs_add": -3.0, "low_add": 1.0, "hp_mult": 1.0, "presence": None,
        "rv_decay": 1.25, "rv_mix": 0.9, "rv_pre": 2.0, "rv_hc": 0.5,
        "dl_mix": 1.35, "dl_fb": 1.2, "dl_lp": 0.7,
        "tape": 3.0, "chorus_rate": 0.8, "chorus_mix": 0.6, "release": 1.3, "trem_rate": 0.5, "trem_depth": 0.7,
    },
    "drill": {
        "says": "dark, dry and cold: a thin, dull top, a short dark room and little echo",
        "lp_mult": 0.45, "lp_min": 2200, "hs_add": -4.5, "low_add": -1.0, "hp_mult": 1.4, "presence": None,
        "rv_decay": 0.5, "rv_mix": 0.5, "rv_pre": 0.7, "rv_hc": 0.45,
        "dl_mix": 0.45, "dl_fb": 0.8, "dl_lp": 0.6,
        "tape": 1.8, "chorus_rate": 0.8, "chorus_mix": 0.5, "release": 0.6, "trem_rate": 0.4, "trem_depth": 0.4,
    },
}


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def first(fx, kind):
    return next((e for e in fx if e["type"] == kind), None)


def band(fx, kind):
    eq = first(fx, "eq")
    return next((b for b in eq["bands"] if b["type"] == kind), None) if eq else None


def tune(fx, kind, **changes):
    """Change an effect's settings where the chain has that effect (a patch without an echo stays without one)."""
    e = first(fx, kind)
    if e:
        e.update(changes)


def dotted_eighth_ms(bpm):
    return round(60000.0 / bpm * 0.75, 1)


def apply_profile(fx, voice, p, bpm):
    """Derive a genre's chain and voice from the reference (R&B) chain and voice of one patch."""
    fx, voice = copy.deepcopy(fx), copy.deepcopy(voice)
    for e in fx:
        kind = e["type"]
        if kind == "eq":
            for b in e["bands"]:
                t = b["type"]
                if t == "lp":
                    b["freq"] = round(clamp(b["freq"] * p["lp_mult"], p.get("lp_min", 1500), p.get("lp_max", 18000)))
                elif t == "hp":
                    b["freq"] = round(min(b["freq"] * p["hp_mult"], 900))
                elif t == "high_shelf":
                    b["gain_db"] = round(clamp(b["gain_db"] + p["hs_add"], -12.0, 8.0), 1)
                elif t == "low_shelf":
                    b["gain_db"] = round(clamp(b["gain_db"] + p["low_add"], -6.0, 6.0), 1)
            if p.get("presence"):
                freq, gain = p["presence"]
                e["bands"].insert(len(e["bands"]) - 1, {"type": "peak", "freq": freq, "gain_db": gain, "q": 1.0})
        elif kind == "reverb":
            e["decay_s"] = round(clamp(e["decay_s"] * p["rv_decay"], 0.3, 9.0), 2)
            e["mix"] = round(e["mix"] * p["rv_mix"], 3)
            e["predelay_ms"] = round(clamp(e.get("predelay_ms", 20) * p["rv_pre"], 0, 120))
            e["high_cut_hz"] = round(clamp(e["high_cut_hz"] * p["rv_hc"], 3000, 16000))
        elif kind == "delay":
            e["time_ms"] = dotted_eighth_ms(bpm)
            e["mix"] = round(e["mix"] * p["dl_mix"], 3)
            e["feedback"] = round(clamp(e["feedback"] * p["dl_fb"], 0.0, 0.6), 3)
            e["lowpass_hz"] = round(clamp(e["lowpass_hz"] * p["dl_lp"], 1500, 9000))
        elif kind == "tape":
            e["wow_cents"] = round(clamp(e["wow_cents"] * p["tape"], 0, 40), 1)
            e["flutter_cents"] = round(clamp(e["flutter_cents"] * min(p["tape"], 1.5), 0, 12), 1)
            e["drift_cents"] = round(clamp(e["drift_cents"] * p["tape"], 0, 30), 1)
        elif kind == "chorus":
            e["rate_hz"] = round(clamp(e["rate_hz"] * p["chorus_rate"], 0.05, 5.0), 3)
            e["mix"] = round(clamp(e["mix"] * p["chorus_mix"], 0.0, 1.0), 3)
        elif kind == "tremolo":
            if abs(e["rate_hz"] - REFERENCE_BPM / 30.0) < 0.02:       # a pan on the eighth notes follows the tempo
                e["rate_hz"] = round(bpm / 30.0, 3)
            else:                                                       # a vibraphone motor: quick and deep or slow and shallow
                e["rate_hz"] = round(clamp(e["rate_hz"] * p["trem_rate"], 0.5, 9.0), 2)
                e["depth"] = round(clamp(e["depth"] * p["trem_depth"], 0.05, 0.9), 2)
    if voice.get("release_s", 0) < 2.0:
        voice["release_s"] = round(max(0.15, voice["release_s"] * p["release"]), 3)
    return fx, voice


# ---- patches only one genre has: small changes to a shared patch (after its genre profile has been applied)

def ex_highlife(fx, voice, bpm):
    peak = next((b for b in band_list(fx) if b["type"] == "peak" and b["freq"] < 3000), None)
    if peak:
        peak.update(freq=2600, gain_db=3.0)
    hs = band(fx, "high_shelf")
    if hs:
        hs["gain_db"] = 1.5
    voice["release_s"] = 0.28
    tune(fx, "reverb", decay_s=0.9, mix=0.12)
    tune(fx, "delay", feedback=0.2, mix=0.1)


def ex_sun_pan(fx, voice, bpm):
    voice["release_s"] = 0.6
    i = fx.index(first(fx, "delay"))
    fx.insert(i, {"type": "chorus", "rate_hz": 1.2, "depth_ms": 2.0, "delay_ms": 12.0, "mix": 0.3, "voices": 2})
    tune(fx, "reverb", decay_s=1.0, mix=0.14)


def ex_bounce_upright(fx, voice, bpm):
    voice["release_s"] = 0.35
    hs = band(fx, "high_shelf")
    if hs:
        hs["gain_db"] = 3.0
    tune(fx, "reverb", decay_s=0.8, mix=0.1)
    tune(fx, "delay", mix=0.08)


def ex_pump_keys(fx, voice, bpm):
    """A pulse on every beat, like chords ducking under a kick. A sine tremolo, so an approximation of a sidechain."""
    i = min(fx.index(e) for e in fx if e["type"] in ("delay", "reverb"))
    fx.insert(i, {"type": "tremolo", "rate_hz": round(bpm / 60.0, 3), "depth": 0.55, "pan": 0.0})
    voice["release_s"] = 0.45
    tune(fx, "reverb", decay_s=1.6, mix=0.2)


def ex_air_pad(fx, voice, bpm):
    tune(fx, "chorus", mix=0.55)
    tune(fx, "reverb", decay_s=4.0, mix=0.5)


def ex_jazz_rhodes(fx, voice, bpm):
    voice["release_s"] = 0.5
    eq = first(fx, "eq")
    eq["bands"].insert(len(eq["bands"]) - 1, {"type": "peak", "freq": 1800, "gain_db": 1.5, "q": 0.9})
    tune(fx, "reverb", decay_s=1.4, mix=0.18)


def ex_ice_bells(fx, voice, bpm):
    eq = first(fx, "eq")
    for b in eq["bands"]:
        if b["type"] == "hp":
            b["freq"] = 700
        elif b["type"] == "lp":
            b["freq"] = 7000
        elif b["type"] == "high_shelf":
            b["gain_db"] = 0.0
    tune(fx, "tape", wow_cents=26.0, drift_cents=20.0)
    tune(fx, "reverb", decay_s=6.5, mix=0.55, high_cut_hz=7000)
    tune(fx, "delay", feedback=0.5, mix=0.3)


def ex_cold_keys(fx, voice, bpm):
    band(fx, "lp")["freq"] = 2300
    tune(fx, "reverb", decay_s=5.0, mix=0.4, predelay_ms=45)
    tune(fx, "delay", feedback=0.45, mix=0.22)


def ex_ghost_flute(fx, voice, bpm):
    band(fx, "lp")["freq"] = 3400
    tape = first(fx, "tape")
    if tape:
        tape.update(wow_cents=28.0, flutter_cents=6.0, drift_cents=18.0)
    else:
        i = fx.index(first(fx, "delay"))
        fx.insert(i, {"type": "tape", "wow_cents": 28.0, "wow_hz": 0.5, "flutter_cents": 6.0, "flutter_hz": 6.5, "drift_cents": 18.0, "seed": 41})
    tune(fx, "reverb", decay_s=6.0, mix=0.5)
    tune(fx, "delay", feedback=0.5, mix=0.3, lowpass_hz=2000)


def ex_grave_bells(fx, voice, bpm):
    eq = first(fx, "eq")
    for b in eq["bands"]:
        if b["type"] == "lp":
            b["freq"] = 3400
        elif b["type"] == "hp":
            b["freq"] = 450
    tune(fx, "tape", wow_cents=12.0, drift_cents=18.0)
    tune(fx, "reverb", decay_s=2.2, mix=0.22)
    tune(fx, "delay", feedback=0.25, mix=0.1)


def ex_dark_piano(fx, voice, bpm):
    band(fx, "lp")["freq"] = 1900
    band(fx, "hp")["freq"] = 90
    voice["release_s"] = 0.45
    tune(fx, "reverb", decay_s=1.1, mix=0.1)
    tune(fx, "delay", mix=0.05)


def ex_cold_flute(fx, voice, bpm):
    band(fx, "hp")["freq"] = 420
    band(fx, "lp")["freq"] = 3000
    tune(fx, "reverb", decay_s=1.4, mix=0.2)
    tune(fx, "delay", feedback=0.2, mix=0.1)


def band_list(fx):
    eq = first(fx, "eq")
    return eq["bands"] if eq else []


# genre: [(family, shared patch it starts from, new id, name, note, change)]
EXTRAS = {
    "afrobeat": [
        ("mallets", "marimba", "highlife", "Highlife Marimba", "A bright, dry marimba with a short echo: the sound of a highlife band, tight and rhythmic.", ex_highlife),
        ("mallets", "steel_drum", "sun_pan", "Sunny Pan", "The steel pan bright and quick, with a light chorus and a short room: it sits on top of the groove.", ex_sun_pan),
        ("softkeys", "upright", "bounce", "Bounce Upright", "A bright upright with a short release and almost no room: chords that bounce.", ex_bounce_upright),
    ],
    "amapiano": [
        ("softkeys", "upright", "pump_keys", "Pump Keys", "A bright upright that breathes on every beat, like chords ducking under the kick (a pulse, not a true sidechain).", ex_pump_keys),
        ("softwinds", "cloud", "air_pad", "Air Pad", "A wide, airy flute pad with a shimmer: the open top of a piano-house chord bed.", ex_air_pad),
        ("rhodes", "stage73", "jazz", "Jazz Rhodes", "The plain Stage 73 pushed forward in the mids, with a short, clear room: jazzy chords.", ex_jazz_rhodes),
    ],
    "trap": [
        ("mallets", "music_box", "ice_bells", "Ice Bells", "A cold music box with a deep tape detune and a very long echo and room: the trap bell melody.", ex_ice_bells),
        ("softkeys", "felt", "cold_keys", "Cold Keys", "A dull, dark felt piano in a long, dark hall.", ex_cold_keys),
        ("softwinds", "flute_pure", "ghost_flute", "Ghost Flute", "A pure flute dulled and detuned, lost in a long reverb and a dark echo.", ex_ghost_flute),
    ],
    "drill": [
        ("mallets", "music_box", "grave_bells", "Grave Bells", "A dark, dry music box with a slow drift in its pitch: the drill bell.", ex_grave_bells),
        ("softkeys", "felt", "dark_piano", "Dark Piano", "A felt piano with the top cut off, almost dry: a cold, sparse minor-key piano.", ex_dark_piano),
        ("softwinds", "flute_pure", "cold_flute", "Cold Flute", "A thin, dull flute with a short room: breath without warmth.", ex_cold_flute),
    ],
}


def load(genre, family):
    path = os.path.join(ROOT, "generated-instruments", genre, family, "spec.json")
    if not os.path.exists(path):
        return path, None
    with open(path, encoding="utf-8") as fh:
        return path, json.load(fh)


def derive(genre, family, ref, current):
    """The spec this genre should have for a family, given the reference spec and the genre's current one."""
    spec = copy.deepcopy(current)
    profile, bpm = PROFILES[genre], BPM[genre]
    ref_by_id = {p["id"]: p for p in ref["patches"]}
    extra_ids = {e[2] for e in EXTRAS.get(genre, []) if e[0] == family}
    patches = []
    for p in spec["patches"]:
        if p["id"] in extra_ids:
            continue
        base = ref_by_id[p["id"]]
        p["fx"], p["voice"] = apply_profile(base["fx"], base["voice"], profile, bpm)
        patches.append(p)
    by_id = {p["id"]: p for p in patches}
    for fam, base_id, new_id, name, note, change in EXTRAS.get(genre, []):
        if fam != family:
            continue
        p = copy.deepcopy(by_id[base_id])
        p.update(id=new_id, name=name, note=note)
        change(p["fx"], p["voice"], bpm)
        patches.append(p)
    spec["patches"] = patches
    text = spec.get("description", "")
    if MARK in text:
        text = text[:text.index(MARK)]
    names = [e[3] for e in EXTRAS.get(genre, []) if e[0] == family]
    extra = f" Only in {genre.capitalize()}: {', '.join(names)}." if names else ""
    spec["description"] = text.rstrip() + MARK + profile["says"] + "." + extra
    for p in spec["patches"]:
        validate_fx(p["fx"], f"{genre} {family} {p['id']}")
    return spec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="change nothing; exit 1 if a spec differs from what the profiles give")
    args = ap.parse_args()
    stale = 0
    for family in FAMILIES:
        _, ref = load(REFERENCE, family)
        for genre in PROFILES:
            path, current = load(genre, family)
            if current is None:
                continue
            new = derive(genre, family, ref, current)
            if new != current:
                stale += 1
                if not args.check:
                    with open(path, "w", encoding="utf-8") as fh:
                        json.dump(new, fh, indent=1, ensure_ascii=False)
                        fh.write("\n")
                print(("stale: " if args.check else "wrote ") + os.path.relpath(path, ROOT))
    if args.check and stale:
        sys.exit(1)
    print("all specs match their profiles" if not stale else f"{stale} specs rewritten" if not args.check else "")


if __name__ == "__main__":
    main()
