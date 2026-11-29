#!/usr/bin/env python3
"""Write short Afrobeat demo parts as MIDI files (108 BPM, A minor, eight bars: Am9 Am9 D9 Am9, twice).

    python3 -I instrument-builder/demo_afrobeat.py [keys|bass|guitar|horns|drums] OUT.mid

keys (the default): syncopated chord stabs with ghost notes, a bass line in the left hand and a
pentatonic lick in the second half. guitar: sixteenth-note muted chops on the off-beats with ghost notes
and a high pentatonic lick in the second half. horns: short off-beat chord stabs for four bars, then
held chords with a stab at the end of each bar. bass: a syncopated root/octave/fifth line with passing notes,
some of them overlapping so monophonic patches show their note cutting. Velocities are humanized
with a fixed seed so the files are reproducible. drums: a groove for the Afrobeat Drums keys (kick, cross stick, hats, a shaker
that alternates down and up strokes, an agogo bell line, then congas, bongos, tumba, claves and cowbell joining), with a tom fill in
the last bar.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

STEP = 0.25  # one sixteenth, in beats
BPM = 108.0
CHORDS = {
    "Am9": {"stab": [57, 60, 64, 67, 71], "bass": [33, 45, 40]},
    "D9": {"stab": [54, 57, 60, 64, 69], "bass": [38, 50, 45]},
}
BARS = ["Am9", "Am9", "D9", "Am9", "Am9", "Am9", "D9", "Am9"]
STAB_STEPS = [(0, 2, 96), (3, 2, 78), (6, 2, 102), (8, 2, 84), (11, 2, 74), (14, 1, 92)]
GHOST_STEPS = [(1, 1, 46), (5, 1, 52), (9, 1, 44), (13, 1, 50)]
BASS_STEPS = [(0, 3, 94, 0), (6, 2, 88, 1), (10, 2, 92, 2), (13, 2, 86, 1)]
LICK = [(2, 69), (4, 72), (7, 74), (9, 76), (12, 79), (14, 76)]  # A minor pentatonic, bars 5-8


def lcg(seed):
    state = seed
    while True:
        state = (1103515245 * state + 12345) % (2 ** 31)
        yield state / 2 ** 31


BASS_NOTES = {   # sounding MIDI keys: root, octave, fifth, third, seventh, fourth/passing
    "Am9": {"r": 33, "o": 45, "f": 40, "t": 36, "s": 43, "p": 38},
    "D9": {"r": 38, "o": 50, "f": 45, "t": 42, "s": 48, "p": 40},
}
# (step, length in steps, note name, velocity); two bar shapes that alternate.
BASS_BAR_A = [(0, 3, "r", 100), (3, 1, "o", 70), (6, 2, "f", 92), (8, 2, "r", 98), (10, 1, "t", 80), (11, 3, "o", 94), (14, 2, "s", 86)]
BASS_BAR_B = [(0, 2, "r", 104), (2, 1, "r", 66), (4, 3, "f", 90), (7, 1, "p", 72), (8, 3, "r", 98), (11, 2, "o", 88), (13, 1, "s", 76), (14, 2, "f", 90)]


def bass_part(rnd, bars):
    notes = []
    for bar, name in enumerate(bars):
        shape = BASS_BAR_A if bar % 2 == 0 else BASS_BAR_B
        for step, length, which, vel in shape:
            jitter = (next(rnd) - 0.5) * 0.02
            vel = max(1, min(127, int(vel + (next(rnd) - 0.5) * 8)))
            # Some notes run a little into the next one, as a bassist plays legato.
            overlap = 1.15 if (step + bar) % 5 == 0 else 0.92
            notes.append((max(bar * 4 + step * STEP + jitter, 0.0), length * STEP * overlap, BASS_NOTES[name][which], vel))
    return notes


GUITAR_CHORDS = {"Am9": [57, 60, 64, 67], "D9": [54, 57, 60, 64]}
GUITAR_CHOPS = [(0, 96), (2, 58), (3, 88), (6, 92), (8, 98), (10, 56), (11, 90), (14, 86)]   # (step, velocity)
GUITAR_LICK = [(2, 69), (4, 72), (7, 74), (9, 76), (12, 79), (14, 76)]


def guitar_part(rnd, bars):
    notes = []
    for bar, name in enumerate(bars):
        for step, vel in GUITAR_CHOPS:
            for i, key in enumerate(GUITAR_CHORDS[name]):     # a quick down-strum, 6 ms between strings
                jitter = (next(rnd) - 0.5) * 0.015
                v = max(1, min(127, int(vel + (next(rnd) - 0.5) * 10)))
                notes.append((max(bar * 4 + step * STEP + i * 0.011 + jitter, 0.0), 0.16 if vel < 70 else 0.2, key, v))
        if bar >= 4:
            for step, key in GUITAR_LICK:
                notes.append((bar * 4 + step * STEP + (next(rnd) - 0.5) * 0.015, 0.4, key, 104))
    return notes


HORN_CHORDS = {"Am9": [69, 72, 76], "D9": [66, 69, 72, 76]}
HORN_STABS_A = [(3, 90), (6, 84), (10, 96)]            # (step, velocity), even bars
HORN_STABS_B = [(0, 104), (3, 86), (7, 92), (11, 88)]  # odd bars


def horns_part(rnd, bars):
    notes = []
    for bar, name in enumerate(bars):
        chord = HORN_CHORDS[name]
        if bar < 4:
            hits = [(step, 0.5, vel) for step, vel in (HORN_STABS_A if bar % 2 == 0 else HORN_STABS_B)]
        else:
            hits = [(0, 12, 88), (14, 0.5, 106)]           # a held chord, then a stab leading into the next bar
        for step, length, vel in hits:
            for i, key in enumerate(chord):
                jitter = (next(rnd) - 0.5) * 0.012
                v = max(1, min(127, int(vel + (next(rnd) - 0.5) * 8)))
                notes.append((max(bar * 4 + step * STEP + jitter, 0.0), length * STEP * (0.95 if length > 1 else 1.0), key, v))
    return notes


def drums_part(rnd, bars):
    """Kit and percussion on the Afrobeat Drums keys. Steps are sixteenths; the percussion enters in layers."""
    notes = []

    def hit(bar, step, key, vel, dur=0.12):
        jitter = (next(rnd) - 0.5) * 0.012
        v = max(1, min(127, int(vel + (next(rnd) - 0.5) * 10)))
        notes.append((max(bar * 4 + step * STEP + jitter, 0.0), dur, key, v))

    for bar in range(len(bars)):
        for step, vel in ((0, 104), (6, 82), (10, 92)) + (((13, 56),) if bar % 2 else ()):
            hit(bar, step, 36, vel, 0.2)
        for step in (4, 12):
            hit(bar, step, 37, 92, 0.2)
        for step, vel in ((7, 48), (15, 52)) + (((9, 44),) if bar % 2 else ()):
            hit(bar, step, 40, vel)
        if bar % 4 == 3:
            hit(bar, 11, 39, 84)
        for step in range(0, 16, 2):
            hit(bar, step, 42, 84 if step % 4 == 0 else 62)
        hit(bar, 14, 46, 78, 0.3)
        for step in range(16):
            hit(bar, step, 54 if step % 2 == 0 else 55, (82 if step % 4 == 0 else 66) if step % 2 == 0 else 50)
        for step, key, vel in ((0, 59, 84), (3, 60, 72), (6, 59, 80), (8, 60, 70), (10, 59, 80), (13, 60, 68)):
            hit(bar, step, key, vel, 0.3)
        if bar >= 2:
            for step, key, vel in ((2, 61, 84), (7, 61, 76), (10, 62, 70), (15, 61, 80), (4, 62, 60)):
                hit(bar, step, key, vel, 0.3)
        if bar >= 4:
            for step, key, vel in ((3, 63, 76), (11, 63, 72), (6, 64, 74), (14, 64, 70), (0, 65, 86), (8, 65, 78)):
                hit(bar, step, key, vel, 0.3)
            for step in (0, 3, 6, 10, 12):
                hit(bar, step, 66, 66)
            for step in (4, 12):
                hit(bar, step, 58, 64)
        if bar == len(bars) - 1:                 # tom and snare fill into the loop
            for j, (key, vel) in enumerate(((45, 84), (45, 90), (41, 96), (41, 102))):
                hit(bar, 12 + j, key, vel, 0.25)
    return notes


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    kind = sys.argv[1] if len(sys.argv) == 3 else "keys"
    out = sys.argv[-1]
    rnd = lcg(7)
    if kind == "bass":
        notes = bass_part(rnd, BARS)
        write_midi(out, notes, bpm=BPM)
        print(f"wrote {out}: {len(notes)} bass notes, {len(BARS)} bars at {BPM:g} BPM")
        return
    if kind == "horns":
        notes = horns_part(rnd, BARS)
        write_midi(out, notes, bpm=BPM)
        print(f"wrote {out}: {len(notes)} horn notes, {len(BARS)} bars at {BPM:g} BPM")
        return
    if kind == "drums":
        notes = drums_part(rnd, BARS)
        write_midi(out, notes, bpm=BPM)
        print(f"wrote {out}: {len(notes)} drum notes, {len(BARS)} bars at {BPM:g} BPM")
        return
    if kind == "guitar":
        notes = guitar_part(rnd, BARS)
        write_midi(out, notes, bpm=BPM)
        print(f"wrote {out}: {len(notes)} guitar notes, {len(BARS)} bars at {BPM:g} BPM")
        return
    if kind != "keys":
        sys.exit(f"unknown part {kind!r}\n{__doc__}")
    notes = []

    def add(bar, step, dur_steps, key, vel):
        jitter = (next(rnd) - 0.5) * 0.02          # up to 10 ms early or late at this tempo
        vel = max(1, min(127, int(vel + (next(rnd) - 0.5) * 10)))
        start = max(bar * 4 + step * STEP + jitter, 0.0)
        notes.append((start, dur_steps * STEP * 0.9, key, vel))

    for bar, name in enumerate(BARS):
        chord = CHORDS[name]
        for step, dur, vel in STAB_STEPS:
            for key in chord["stab"]:
                add(bar, step, dur, key, vel)
        for step, dur, vel in GHOST_STEPS:
            for key in chord["stab"][1:4]:
                add(bar, step, dur, key, vel)
        for step, dur, vel, which in BASS_STEPS:
            add(bar, step, dur, chord["bass"][which], vel)
        if bar >= 4:
            for step, key in LICK:
                add(bar, step, 2, key + 12 * (bar == 7), 100)
    write_midi(out, notes, bpm=BPM)
    print(f"wrote {out}: {len(notes)} notes, {len(BARS)} bars at {BPM:g} BPM")


if __name__ == "__main__":
    main()
