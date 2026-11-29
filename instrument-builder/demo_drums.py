#!/usr/bin/env python3
"""Write a four-bar drum groove (kick, snare with clap, closed and open hats, a hat roll) as MIDI.

    python3 -I instrument-builder/demo_drums.py --out generated-instruments/trap/drums/demo/trap-drums-100bpm.mid
    python3 -I instrument-builder/demo_drums.py --style trap --out drums.mid --bass-out 808.mid

--style trap writes a half-time 140 bpm pattern in C minor with fast hat rolls, and with --bass-out also an 808 line
that follows the kicks. --style drill writes a 140 bpm drill pattern (syncopated kicks, snare on beat 3, triplet hat
rolls, a tick snare ghost note) and with --bass-out an 808 line whose notes overlap, so a patch with glide slides.

Uses only keys that the Trap Drums kits share (kick 36, rim 37, snare 38, clap 39, closed hat 42, open hat 46).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 100.0
TRAP_BPM = 140.0
DRILL_BPM = 140.0


def trap():
    """Half-time trap: kick and 808 together, snare and clap on beat 3, rolling hats, an open hat. Returns (drums, bass)."""
    drums, bass = [], []
    kicks = [(0.0, 1.5, 24), (2.25, 0.75, 27), (3.0, 0.5, 24)]                   # beat, length, 808 key (C1, Eb1)
    for bar in range(4):
        b = bar * 4.0
        lift = {0: 24, 1: 24, 2: 22, 3: 27}[bar]                                 # the 808 follows the chords Cm Cm Bb Eb
        for beat, length, key in kicks:
            drums.append((b + beat, 0.2, 36, 120 if beat == 0 else 100))
            bass.append((b + beat, length, key if beat else lift, 112 if beat == 0 else 96))
        if bar % 2:
            drums.append((b + 3.5, 0.2, 36, 90)); bass.append((b + 3.5, 0.4, lift + 12 if bar == 3 else lift, 88))
        drums.append((b + 2.0, 0.2, 38, 118)); drums.append((b + 2.0, 0.2, 39, 96))
        if bar == 3:
            drums.append((b + 3.75, 0.2, 38, 90))
        for i in range(8):
            drums.append((b + i * 0.5, 0.1, 42, 100 if i % 2 == 0 else 62))
            if i in (3, 7):                                                      # sixteenth and thirty-second rolls
                for j, v in enumerate((54, 66, 80, 94)):
                    drums.append((b + i * 0.5 + 0.25 + j * 0.0625, 0.05, 42, v))
        drums.append((b + 1.5, 0.3, 46, 92))
    return drums, bass


def drill():
    """UK-style drill: kicks on 1, the 'a' of 2 and the 'and' of 3, the snare on 3, hats in eighths with triplet rolls.
    The 808 plays the kick rhythm with every note overlapping the next, so it slides. Returns (drums, bass)."""
    drums, bass = [], []
    lines = [[(0.0, 1.8, 24), (1.75, 0.9, 27), (2.5, 1.7, 24)],        # Cm
             [(0.0, 1.8, 32), (1.75, 0.9, 31), (2.5, 1.7, 29)],        # Ab
             [(0.0, 1.8, 22), (1.75, 0.9, 25), (2.5, 1.7, 22)],        # Bb
             [(0.0, 1.8, 31), (1.75, 0.9, 27), (2.5, 1.2, 24)]]        # Gm, home again
    for bar in range(4):
        b = bar * 4.0
        for beat, length, key in lines[bar]:
            drums.append((b + beat, 0.2, 36, 122 if beat == 0 else 104))
            bass.append((b + beat, length, key, 112 if beat == 0 else 98))
        drums.append((b + 2.0, 0.2, 38, 120))
        drums.append((b + 3.75, 0.1, 37, 70 + 6 * (bar % 2)))                  # a tight ghost snare before the bar line
        for i in range(8):
            if bar % 2 == 1 and i == 7:
                continue                                                       # the last eighth is replaced by the roll below
            drums.append((b + i * 0.5, 0.1, 42, 100 if i % 2 == 0 else 64))
        for j in range(3):                                                     # a triplet burst in the middle of the bar
            drums.append((b + 1.5 + j / 6.0, 0.05, 42, 70 + 8 * j))
        if bar % 2 == 1:                                                       # six rising triplets into the next bar
            for j in range(6):
                drums.append((b + 3.0 + j / 6.0, 0.05, 42, 58 + 9 * j))
        else:
            drums.append((b + 3.5, 0.3, 46, 90))
        for t, vel in ((0.75, 66), (2.75, 60)):
            drums.append((b + t, 0.1, 56, vel))                                # little percussion ticks
    return drums, bass


def groove():
    notes = []
    for bar in range(4):
        b = bar * 4.0
        for beat, vel in ((0.0, 118), (2.5, 104), (3.75, 96) if bar % 2 else (1.75, 92)):
            notes.append((b + beat, 0.2, 36, vel))
        notes.append((b + 1.0, 0.2, 38, 112)); notes.append((b + 1.0, 0.2, 39, 80))
        notes.append((b + 3.0, 0.2, 38, 116)); notes.append((b + 3.0, 0.2, 39, 84))
        if bar == 3:
            notes.append((b + 3.5, 0.2, 38, 52)); notes.append((b + 3.75, 0.2, 38, 70))     # ghost notes into the loop
        for i in range(8):                                                                   # eighth-note hats, accents on the beat
            if bar == 3 and i == 7:
                notes.append((b + 3.5, 0.2, 46, 96))                                          # open hat at the end of the bar
                continue
            notes.append((b + i * 0.5, 0.2, 42, 98 if i % 2 == 0 else 66))
        if bar == 1:                                                                          # a sixteenth roll before beat 3
            for i, v in enumerate((60, 72, 84, 96)):
                notes.append((b + 2.5 + i * 0.125, 0.1, 42, v))
        notes.append((b + 1.5, 0.2, 37, 58))
    return notes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--style", choices=("rnb", "trap", "drill"), default="rnb")
    ap.add_argument("--bass-out", help="with --style trap or drill: also write the 808 line here")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    if args.style in ("trap", "drill"):
        notes, bass = trap() if args.style == "trap" else drill()
        bpm = TRAP_BPM if args.style == "trap" else DRILL_BPM
        write_midi(args.out, notes, bpm=bpm)
        print(f"wrote {args.out} ({len(notes)} notes, {bpm:g} bpm)")
        if args.bass_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.bass_out)), exist_ok=True)
            write_midi(args.bass_out, bass, bpm=bpm)
            print(f"wrote {args.bass_out} ({len(bass)} notes)")
        return
    notes = groove()
    write_midi(args.out, notes, bpm=BPM)
    print(f"wrote {args.out} ({len(notes)} notes, {BPM:g} bpm)")


if __name__ == "__main__":
    main()
