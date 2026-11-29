#!/usr/bin/env python3
"""Write a sixteen-bar modern Afrobeats groove at 104 bpm in G major (G D Em C) as MIDI, one file per instrument plus band.mid.

    python3 -I instrument-builder/demo_afrobeats.py --out-dir generated-instruments/afrobeat/demo

Writes drums.mid (Afrobeat Drums keys), bass.mid, guitar.mid (muted staccato strums), keys.mid (a soft sustained bed),
hook.mid (a sparse high call-and-response line) and band.mid, which has them all on separate MIDI channels (drums 10,
bass 1, guitar 2, keys 3, hook 4) for an all-in-one instrument's parts.

The pattern follows how modern Afrobeats is usually programmed: kick on 1, the "and" of 2 and 3 (with a pickup every other
bar), clap and snare on 2 and 4, straight eighth hats with a light swing, a shaker in sixteenths that alternates down and up
strokes, a 3-2 clave, sparse congas, a bouncy bass that follows the kick, and a guitar that plays short muted strums that
lean on the downbeat and the "and" of 3 and leaves beat 1 free every other bar. Layers come in one by one, as the arrangement of a
real track does: guitar and shaker, then the beat, then bass, bed and percussion, then the hook.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 104.0
BARS = 16
SW = 0.03                                       # light swing: off-beat eighths and sixteenths land this much (beats) late
STEP = 0.25
# chord per bar: G D Em C
ROOTS = [31, 38, 40, 36]
WALK = [35, 42, 38, 43]
GUITAR = [[55, 59, 62], [54, 57, 62], [52, 55, 59], [55, 60, 64]]
BED = [[55, 59, 62, 67], [57, 62, 66, 69], [55, 59, 62, 64], [55, 60, 64, 67]]
RUN = [[62, 64, 67], [64, 66, 69], [62, 64, 67], [64, 67, 69]]
HOOK_A = [(1.5, 0.5, 79), (2.0, 0.5, 83), (2.5, 1.0, 81)]
HOOK_B = [(1.5, 0.5, 78), (2.0, 0.5, 81), (2.5, 1.5, 79)]


def lcg(seed):
    state = seed
    while True:
        state = (1103515245 * state + 12345) % (2 ** 31)
        yield state / 2 ** 31


def _humanize(rnd, vel, spread=8):
    return max(1, min(127, int(vel + (next(rnd) - 0.5) * spread)))


def drums(rnd):
    out = []

    def hit(bar, step, key, vel, dur=0.12, swing=False):
        t = bar * 4.0 + step * STEP + (SW if swing else 0.0) + (next(rnd) - 0.5) * 0.008
        out.append((max(t, 0.0), dur, key, _humanize(rnd, vel)))

    for bar in range(BARS):
        if bar >= 0:                                                   # shaker: sixteenths, down and up strokes, from the start
            for step in range(16):
                hit(bar, step, 54 if step % 2 == 0 else 55, (78, 52, 90, 52)[step % 4], swing=step % 2 == 1)
        if bar >= 2:
            for step, vel in ((0, 108), (6, 84), (8, 92)) + (((14, 66),) if bar % 2 else ()):
                hit(bar, step, 36, vel, 0.2)
            for step in (4, 12):
                hit(bar, step, 39, 104, 0.2)
                hit(bar, step, 38, 58, 0.2)
            if bar % 2:
                hit(bar, 13, 38, 38)                                   # ghost snare before the last beat
                hit(bar, 10, 37, 46)
            for step in range(0, 16, 2):
                hit(bar, step, 42, 76 if step % 4 == 0 else 56, swing=step % 4 == 2)
            if bar % 2:
                hit(bar, 6, 46, 70, 0.3)
        if bar >= 4:
            for step, vel in ((0, 74), (2, 62), (6, 66), (12, 70), (14, 60)):     # 3-2 clave
                hit(bar, step, 57, vel)
            for step, key, vel in ((4, 61, 92), (8, 61, 86), (3, 62, 46), (6, 62, 42), (11, 62, 48)):
                hit(bar, step, key, vel, 0.25)
        if bar >= 8:
            for step, vel in ((7, 62), (10, 58), (15, 66)):
                hit(bar, step, 63, vel, 0.25)
        if bar in (7, 11):                                             # short bongo fill
            for j, key in enumerate((63, 64, 63)):
                hit(bar, 13 + j, key, 66 + j * 6, 0.2)
        if bar == BARS - 1:                                            # snare fill into the loop
            for j, vel in enumerate((56, 70, 86, 104)):
                hit(bar, 12 + j, 38, vel, 0.2)
    return out


def bass(rnd):
    out = []
    for bar in range(4, BARS):
        c = bar % 4
        b = bar * 4.0
        r, w = ROOTS[c], WALK[c]
        out.append((b, 1.3, r, _humanize(rnd, 100)))
        out.append((b + 1.5, 0.4, r + 12, _humanize(rnd, 80)))
        out.append((b + 2.0, 1.2, w, _humanize(rnd, 90)))
        if bar % 2:
            out.append((b + 3.5, 0.4, ROOTS[(c + 1) % 4] + 12, _humanize(rnd, 74)))
    return out


def guitar(rnd):
    out = []
    for bar in range(BARS):
        c = bar % 4
        b = bar * 4.0
        steps = [(3, 58), (6, 62), (8, 56), (10, 100), (12, 56), (14, 60)]
        if bar % 2 == 0:                                               # beat 1 is free every other bar
            steps.insert(0, (0, 100))
        for step, vel in steps:
            for i, key in enumerate(GUITAR[c]):
                out.append((max(b + step * STEP + i * 0.02 + (next(rnd) - 0.5) * 0.01, 0.0), 0.14, key, _humanize(rnd, vel - i * 4, 10)))
        if bar % 2 == 1 and bar >= 4:                                  # a little run into the next chord
            for j, key in enumerate(RUN[c]):
                out.append((b + 3.5 + j * 0.125, 0.12, key, _humanize(rnd, 74 + j * 6)))
    return out


def keys(rnd):
    out = []
    for bar in range(4, BARS):
        for key in BED[bar % 4]:
            out.append((bar * 4.0 + (next(rnd) - 0.5) * 0.01, 3.8, key, _humanize(rnd, 50, 6)))
    return out


def hook(rnd):
    out = []
    for bar in range(8, BARS):
        if bar % 2 == 0:
            line = HOOK_A if (bar // 2) % 2 == 0 else HOOK_B
            for beat, dur, key in line:
                out.append((bar * 4.0 + beat, dur, key, _humanize(rnd, 72)))
    return out


PARTS = (("drums", drums, 9), ("bass", bass, 0), ("guitar", guitar, 1), ("keys", keys, 2), ("hook", hook, 3))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    band = []
    for name, fn, channel in PARTS:
        notes = fn(lcg(7))
        write_midi(os.path.join(args.out_dir, f"{name}.mid"), notes, bpm=BPM)
        band += [(*n, channel) for n in notes]
        print(f"wrote {name}.mid ({len(notes)} notes)")
    write_midi(os.path.join(args.out_dir, "band.mid"), band, bpm=BPM)
    print(f"wrote band.mid ({len(band)} notes on {len(PARTS)} channels)")


if __name__ == "__main__":
    main()
