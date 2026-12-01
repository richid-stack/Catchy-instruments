#!/usr/bin/env python3
"""Write a sixteen-bar trap or drill demo as MIDI, one file per instrument plus band.mid with a channel for each.

    python3 -I instrument-builder/demo_trapdrill.py --style trap  --out-dir generated-instruments/trap/demo
    python3 -I instrument-builder/demo_trapdrill.py --style drill --out-dir generated-instruments/drill/demo

The drums are real: the grooves are read from the SampleHub stems (`trap_grooves.py`, made with analysis/drum_patterns.py), so the
sparse syncopated kick, the snare on beat 3 and the triplet hat rolls come from real loops. The 808 follows those kicks. Trap is
140 bpm in F minor (Fm Db Ab Eb, two bars each); drill is 136 bpm in C# minor (C#m A E B), where the 808 notes overlap so a patch with glide
slides, and the last kick of a bar slides up a fourth. Over them: a keys chord, a pad, a bell melody and a flute answer.

Writes drums.mid, 808.mid, keys.mid, pad.mid, bell.mid, lead.mid, guitar.mid, strings.mid and band.mid (drums channel 10, 808 1, keys 2, pad 3, bell 4, lead 5,
guitar 6, strings 7). The strings play tremolo chords from bar 9, and the guitar picks the chord tones in a dotted 3-3-2 pattern from bar 9, answering the bell.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))
sys.path.insert(0, HERE)

from sampler.midi import write_midi  # noqa: E402
from grooves import groove_hits, lcg  # noqa: E402
from trap_grooves import DRILL_GROOVES, TRAP_GROOVES  # noqa: E402

BARS = 16
CHANNELS = {"drums": 9, "808": 0, "keys": 1, "pad": 2, "bell": 3, "lead": 4, "guitar": 5, "strings": 6}

STYLES = {
    "trap": {
        "bpm": 140.0,
        "roots": [29, 25, 32, 27],                                               # F1 Db1 Ab1 Eb1
        "keys": [[53, 56, 60, 63], [49, 53, 56, 60], [56, 60, 63, 67], [51, 55, 58, 62]],
        "pad": [[65, 68, 72], [61, 65, 68], [68, 72, 75], [63, 67, 70]],
        "bell": [[(0, 1, 84), (1.5, 0.5, 80), (2, 1, 77), (4, 1.5, 80), (6, 1, 77)],
                 [(0, 1, 80), (1.5, 0.5, 77), (2, 1, 72), (4, 1.5, 77), (6, 1, 75)],
                 [(0, 1, 84), (1.5, 0.5, 80), (2, 1, 75), (4, 1.5, 80), (6, 1, 84)],
                 [(0, 1, 82), (1.5, 0.5, 79), (2, 1, 75), (4, 1.5, 79), (6, 1, 75)]],
        "lead": [72, 68, 75, 70],
        "slide": False,
    },
    "drill": {
        "bpm": 136.0,
        "roots": [25, 21, 28, 23],                                               # C#1 A0 E1 B0
        "keys": [[61, 64, 68, 71], [57, 61, 64, 69], [59, 64, 68, 71], [59, 63, 66, 71]],
        "pad": [[73, 76, 80], [69, 73, 76], [71, 76, 80], [71, 75, 78]],
        "bell": [[(0, 1, 80), (1.5, 0.5, 78), (2, 1, 76), (4, 1.5, 80), (6, 1, 83)],
                 [(0, 1, 76), (1.5, 0.5, 73), (2, 1, 69), (4, 1.5, 76), (6, 1, 73)],
                 [(0, 1, 83), (1.5, 0.5, 80), (2, 1, 76), (4, 1.5, 80), (6, 1, 76)],
                 [(0, 1, 78), (1.5, 0.5, 75), (2, 1, 71), (4, 1.5, 78), (6, 1, 75)]],
        "lead": [68, 64, 68, 66],
        "slide": True,
    },
}


def _trap_kicks(rnd):
    """Kicks of the trap demo: the SampleHub 05 loop for bars 4-11 and the busier SampleHub 01 loop for bars 12-15.
    The snare owns beat three (step 8), so a kick that lands on it is dropped."""
    out = groove_hits(rnd, TRAP_GROOVES["hub05"], ("Kick",), 4, 8)
    out += [n for n in groove_hits(rnd, TRAP_GROOVES["hub01"], ("Kick",), 12, 4) if int(round((n[0] % 4.0) * 4)) != 8]
    return sorted(out)


def _drums(rnd, style, kicks=None):
    if style == "trap":
        g5, g1 = TRAP_GROOVES["hub05"], TRAP_GROOVES["hub01"]
        out = groove_hits(rnd, g5, ("Hihat",), 0, 4)                                              # intro: hats only
        out += kicks if kicks is not None else _trap_kicks(rnd)
        out += groove_hits(rnd, g5, ("Snare",), 4, 12)                                            # a half-time backbeat on beat three in every bar
        out += groove_hits(rnd, g5, ("Hihat",), 4, 8)
        out += groove_hits(rnd, g1, ("Open hat", "Hihat"), 12, 4)                                 # the denser loop's hats and open hat
        for n in groove_hits(rnd, g1, ("Clap", "Snare"), 12, 4):                                  # its displaced snares stay, as quiet accents in the last two bars
            step = int(round((n[0] % 4.0) * 4)) % 16
            if n[0] >= 56.0 and step in (10, 12, 14):
                out.append((n[0], n[1], n[2], max(1, int(n[3] * 0.7))))
        out.append((16.0, 1.5, 49, 100))                                                           # crashes where the beat comes in and changes
        out.append((48.0, 1.5, 49, 96))
        return out
    g = DRILL_GROOVES["hub04"]
    out = groove_hits(rnd, g, ("Hihat",), 0, 4)
    out += groove_hits(rnd, g, ("Kick", "Snare", "Hihat", "Perc 1", "Perc 2"), 4, 12)
    out.append((16.0, 1.5, 85, 90))                                                                # an impact where the beat comes in
    return out


def _808(rnd, style, cfg, kicks=None):
    """An 808 note on every kick of the groove, on the root of the chord for that bar, lasting until the next kick."""
    if style == "trap":
        kicks = list(kicks) if kicks is not None else _trap_kicks(rnd)
    else:
        kicks = groove_hits(rnd, DRILL_GROOVES["hub04"], ("Kick",), 4, 12)
    kicks.sort()
    out = []
    for i, (t, _, _, vel) in enumerate(kicks):
        bar = int(t // 4)
        root = cfg["roots"][(bar // 2) % 4]
        nxt = kicks[i + 1][0] if i + 1 < len(kicks) else (bar + 1) * 4.0
        gap = nxt - t
        if cfg["slide"]:
            key = root + 5 if (t - bar * 4.0) >= 3.0 and gap > 0.4 else root                    # the last kick of a bar slides up a fourth
            out.append((t, gap + 0.12, key, min(118, vel + 6)))                                  # overlaps the next note, so a gliding patch slides
        else:
            out.append((t, max(0.4, min(gap * 0.95, 2.0)), root, min(118, vel + 6)))
    return out


def _keys(rnd, style, cfg):
    out = []
    for bar in range(2, BARS):
        chord = cfg["keys"][(bar // 2) % 4]
        b = bar * 4.0
        for beat, dur, vel in ((0.0, 1.5, 84), (2.0, 1.0, 70)):                                  # stab on 1 and on 3
            for i, key in enumerate(chord):
                out.append((b + beat + i * 0.012 + (next(rnd) - 0.5) * 0.006, dur, key, max(1, min(127, int(vel + (next(rnd) - 0.5) * 10)))))
    return out


def _pad(rnd, style, cfg):
    out = []
    for bar in range(0, BARS, 2):
        for key in cfg["pad"][(bar // 2) % 4]:
            out.append((bar * 4.0, 7.6, key, 72))
    return out


def _bell(rnd, style, cfg):
    out = []
    for bar in range(0, BARS, 2):
        for beat, dur, key in cfg["bell"][(bar // 2) % 4]:
            out.append((bar * 4.0 + beat + (next(rnd) - 0.5) * 0.008, dur, key, max(1, min(127, int(82 + (next(rnd) - 0.5) * 12)))))
    return out


def _lead(rnd, style, cfg):
    out = []
    for bar in range(8, BARS, 2):
        out.append((bar * 4.0 + 5.0, 2.5, cfg["lead"][(bar // 2) % 4], 84))
    return out


GUITAR_PICKS = ((0.0, 0, 1.1, 78), (0.75, 2, 0.6, 66), (1.5, 3, 1.1, 74), (2.25, 1, 0.6, 64), (3.0, 2, 0.5, 70), (3.5, 3, 0.4, 62))     # (beat, chord tone, length, velocity)


def _guitar(rnd, style, cfg):
    out = []
    for bar in range(8, BARS):
        chord = cfg["keys"][(bar // 2) % 4]
        for beat, idx, dur, vel in GUITAR_PICKS:
            out.append((bar * 4.0 + beat + (next(rnd) - 0.5) * 0.008, dur, chord[idx], max(1, min(127, int(vel + (next(rnd) - 0.5) * 8)))))
    return out


def _strings(rnd, style, cfg):
    """Tremolo strings holding the pad chords, two bars at a time, from bar 9."""
    return [(bar * 4.0, 7.8, key, 62) for bar in range(8, BARS, 2) for key in cfg["pad"][(bar // 2) % 4]]


def build(style):
    cfg = STYLES[style]
    rnd = lcg(11)
    kicks = _trap_kicks(rnd) if style == "trap" else None                                          # the drums and the 808 share one list of kicks
    return cfg, [("drums", _drums(rnd, style, kicks)), ("808", _808(rnd, style, cfg, kicks)), ("keys", _keys(rnd, style, cfg)),
                 ("pad", _pad(rnd, style, cfg)), ("bell", _bell(rnd, style, cfg)), ("lead", _lead(rnd, style, cfg)),
                 ("guitar", _guitar(rnd, style, cfg)), ("strings", _strings(rnd, style, cfg))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--style", choices=sorted(STYLES), required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    cfg, parts = build(a.style)
    band = []
    for name, notes in parts:
        write_midi(os.path.join(a.out_dir, f"{name}.mid"), notes, bpm=cfg["bpm"])
        band += [(*n, CHANNELS[name]) for n in notes]
        print(f"wrote {name}.mid ({len(notes)} notes)")
    write_midi(os.path.join(a.out_dir, "band.mid"), band, bpm=cfg["bpm"])
    print(f"wrote band.mid ({len(band)} notes on {len(parts)} channels)")


if __name__ == "__main__":
    main()
