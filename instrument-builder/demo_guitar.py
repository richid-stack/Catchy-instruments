#!/usr/bin/env python3
"""Write a four-bar Afrobeat guitar phrase as MIDI: soft highlife arpeggios over Am7, Fmaj7, G6, Em7 at 100 bpm.

    python3 -I instrument-builder/demo_guitar.py --out generated-instruments/afrobeat/guitar-loops/demo/guitar-100bpm.mid

Offbeat pickups, a high answering note at the end of each bar and varied touch (the velocities move between
about 58 and 104), so the velocity layers and round robins of the guitar patches all get used.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 100.0
# chord: (root, third, fifth, seventh) as MIDI keys, low to high, plus the high answering note
CHORDS = [((57, 60, 64, 67), 76), ((53, 57, 60, 64), 72), ((55, 59, 62, 64), 71), ((52, 55, 59, 62), 74)]
# (sixteenth step, chord tone index or 'hi', length in beats, velocity)
PATTERN = [(0, 0, 1.0, 100), (3, 2, 0.5, 70), (6, 1, 0.75, 82), (8, 3, 1.0, 92), (10, 2, 0.5, 66),
           (12, 1, 0.75, 84), (14, "hi", 1.0, 76)]


def phrase():
    notes = []
    for bar, (tones, hi) in enumerate(CHORDS):
        for step, tone, length, vel in PATTERN:
            key = hi if tone == "hi" else tones[tone]
            wobble = ((bar * 7 + step * 3) % 9) - 4          # a little human touch, repeatable
            notes.append((bar * 4.0 + step * 0.25, length, key, max(40, min(110, vel + wobble))))
    return notes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    notes = phrase()
    write_midi(args.out, notes, bpm=BPM)
    print(f"wrote {args.out} ({len(notes)} notes, {BPM:g} bpm)")


if __name__ == "__main__":
    main()
