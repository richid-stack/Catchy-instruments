#!/usr/bin/env python3
"""Write an eight-bar R&B groove at 68 bpm in F minor as MIDI, one file per instrument.

    python3 -I instrument-builder/demo_rnb.py --out-dir generated-instruments/rnb/demo

Writes drums.mid (R&B Drums keys), 808.mid (an 808 line whose last note of each bar slides into the next root),
keys.mid (rolled chords, Fm9 Dbmaj9 Abmaj7 Ebmaj9), bass.mid (the roots an octave up, for definition, in the second half)
lead.mid (a sparse high line in the second half), guitar.mid (a fingerpicked chord pattern over the same chords, in the second half)
vibes.mid (a slow vibraphone line on the chord tops, from the third bar)
and strings.mid (a warm string pad holding each chord, from the third bar).
band.mid has them all on separate MIDI channels (drums on 10), for an all-in-one instrument's parts.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 68.0
BARS = 8
ROOTS = [29, 25, 32, 27]                       # F1, Db1, Ab1, Eb1
CHORDS = [[53, 56, 60, 63, 67],                # Fm9
          [49, 53, 56, 60, 63],                # Dbmaj9
          [56, 60, 63, 67, 70],                # Abmaj7 (with the ninth)
          [51, 55, 58, 62, 65]]                # Ebmaj9

CHANNELS = {'drums': 9, '808': 0, 'keys': 2, 'bass': 1, 'lead': 3, 'guitar': 4, 'vibes': 5, 'strings': 6}                  # band.mid: one MIDI channel per instrument (drums on channel 10), for an all-in-one's parts


def drums():
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        for beat, vel in ((0.0, 112), (1.75, 84), (2.5, 98)):
            out.append((b + beat, 0.2, 36, vel))
        for beat in (1.0, 3.0):                                                      # backbeat: snare, clap and snap together
            out.append((b + beat, 0.2, 38, 108))
            out.append((b + beat, 0.2, 39, 70))
        out.append((b + 3.0, 0.1, 41, 58))
        for beat, vel in ((2.25, 52), (3.75, 46)):
            if bar % 2 == 1 or beat == 2.25:
                out.append((b + beat, 0.1, 40, vel))
        for i in range(8):
            out.append((b + i * 0.5, 0.1, 42, (96, 58, 76, 58)[i % 4]))
        for beat in (0.75, 1.75, 2.75):
            out.append((b + beat, 0.1, 44, 44))
        if bar % 2 == 1:
            out.append((b + 3.5, 0.3, 46, 80))
        if bar in (3, 7):
            for j, v in enumerate((60, 74, 88)):
                out.append((b + 3.5 + j * 0.1667, 0.1, 47, v))
        if bar == 4:
            out.append((b, 0.3, 49, 70))
    return out


def eight_oh_eight():
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        r = ROOTS[bar % 4]
        out.append((b, 1.65, r, 112))
        out.append((b + 1.75, 0.65, r, 92))
        out.append((b + 2.5, 0.75, r, 100))
        out.append((b + 3.25, 1.0, r + (3 if bar % 2 == 0 else 5), 94))              # runs on into the next bar's root: a slide
    return out


def keys():
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        chord = CHORDS[bar % 4]
        for beat, dur, vel in ((0.0, 1.6, 78), (1.75, 0.5, 58), (2.5, 1.4, 72)):
            for n, key in enumerate(chord):
                out.append((b + beat + n * 0.03, dur, key, max(40, vel - n * 3)))
    return out


def bass():
    out = []
    for bar in range(4, BARS):
        b = bar * 4.0
        r = ROOTS[bar % 4] + 12
        out.append((b, 1.6, r, 90))
        out.append((b + 2.5, 0.9, r, 84))
        out.append((b + 3.25, 0.9, r + (7 if bar % 2 == 0 else 5), 78))
    return out


def lead():
    line = {0: [(0.5, 3.0, 72), (3.0, 1.0, 70)], 1: [(0.5, 2.0, 68), (2.5, 3.0, 72)],
            2: [(0.5, 3.0, 75), (3.0, 1.0, 72)], 3: [(0.5, 2.0, 70), (2.5, 2.5, 67)]}
    out = []
    for bar in range(4, BARS):
        for beat, dur, key in line[bar % 4]:
            out.append((bar * 4.0 + beat, dur * 0.5, key + 12 if key < 70 else key, 70))
    return out


def guitar():
    """Fingerpicked chord tones in eighths, a low note then the upper notes rolling up, so the guitar sits under the Rhodes' rolls."""
    order = (0, 2, 3, 1, 4, 3, 2, 1)
    out = []
    for bar in range(4, BARS):
        b = bar * 4.0
        chord = [k + 12 if k < 52 else k for k in CHORDS[bar % 4]]
        for i, idx in enumerate(order):
            out.append((b + i * 0.5, 1.1 if i % 2 == 0 else 0.6, chord[idx], 70 + (8 if i % 4 == 0 else 0) - (4 if i == 7 else 0)))
    return out


def vibes():
    """One long soft note per bar on the top of the chord, answering a bar later with its neighbour."""
    out = []
    for bar in range(2, BARS):
        b = bar * 4.0
        top = CHORDS[bar % 4][-1] + 12
        if top > 80:
            top -= 12                                                                # the vibes patch ends at key 81
        out.append((b + 1.0, 1.4, top, 64))
        out.append((b + 3.0, 1.9, top - (2 if bar % 2 == 0 else 3), 58))
    return out


def strings():
    """Each chord held for the whole bar by the strings, from the third bar."""
    return [(bar * 4.0, 3.9, key, 58) for bar in range(2, BARS) for key in CHORDS[bar % 4]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    band = []
    for name, fn in (("drums", drums), ("808", eight_oh_eight), ("keys", keys), ("bass", bass), ("lead", lead), ("guitar", guitar), ("vibes", vibes), ("strings", strings)):
        notes = fn()
        path = os.path.join(args.out_dir, f"{name}.mid")
        write_midi(path, notes, bpm=BPM)
        band += [(*n, CHANNELS[name]) for n in notes]
        print(f"wrote {path} ({len(notes)} notes)")
    write_midi(os.path.join(args.out_dir, "band.mid"), band, bpm=BPM)
    print(f"wrote band.mid ({len(band)} notes on {len(CHANNELS)} channels)")


if __name__ == "__main__":
    main()
