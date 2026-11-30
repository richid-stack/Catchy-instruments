#!/usr/bin/env python3
"""Write a sixteen-bar modern Afrobeats groove at 104 bpm in G major (G D Em C) as MIDI, one file per instrument plus band.mid.

    python3 -I instrument-builder/demo_afrobeats.py --out-dir generated-instruments/afrobeat/demo

Also writes grooves/<name>-<bpm>bpm.mid, each real groove on its own for the Afrobeat kit.
Writes drums.mid (Afrobeat Drums keys), bass.mid, guitar.mid (a palm-muted single-note ostinato), lick.mid (pentatonic answers) and melody.mid (a long singing line), keys.mid (a soft sustained bed),
hook.mid (a sparse high call-and-response line) and band.mid, which has them all on separate MIDI channels (drums 10,
bass 1, guitar 2, keys 3, hook 4, lick 5, melody 6) for an all-in-one instrument's parts.

The drums are real: the groove is read from the Surge Afrobeats drum stems (afrobeats_grooves.py, made with analysis/drum_patterns.py),
where the snare and clap sit on the last sixteenth of beat 1 and around beat 4, the kick on 1, the "and" of 2 and 3, and the
shaker accents the last sixteenth of each beat. The bass follows that kick, and a palm-muted single-note guitar riff (six notes on a 3+3+2
grid, a second rhythm every other bar) with pentatonic lick answers and a long melody line over the later bars. Layers come in one by one, as the arrangement of a
real track does: guitar and shaker, then the beat, then bass, bed and percussion, then the hook.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sampler.midi import write_midi  # noqa: E402
from afrobeats_grooves import GROOVES  # noqa: E402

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


def groove_hits(rnd, name, roles, bar0, bars, dur=0.12):
    """The hits of some roles of a real groove (afrobeats_grooves.py), repeated over `bars` bars from `bar0`."""
    g = GROOVES[name]["roles"]
    out = []
    for bar in range(bar0, bar0 + bars):
        for role in roles:
            spec = g[role]
            row = spec["rows"][(bar - bar0) % 4]
            for step, ch in enumerate(row):
                if ch == ".":
                    continue
                vel = min(118, 36 + int(ch) * 10)
                t = bar * 4.0 + step * STEP + (next(rnd) - 0.5) * 0.006
                if spec["to"] == "shaker":
                    keys = [(54 if step % 2 == 0 else 55, 1.0)]
                else:
                    keys = spec["to"]
                for key, scale in keys:
                    long = key in (36, 46)
                    out.append((max(t, 0.0), 0.3 if key == 46 else (0.2 if long else dur), key, _humanize(rnd, vel * scale, 6)))
    return out


def drums(rnd):
    """The real DELULU groove (107 bpm, from the Surge stems) as the spine, with EMPTY's hats and YGANA's congas laid over it later.

    Snare and clap hit on the last sixteenth of beat 1 and around beat 4, kick on 1, the "and" of 2 and 3, the open hat just
    before the bar line and the shaker accents the last sixteenth of every beat."""
    out = groove_hits(rnd, "delulu", ("shaker", "rim", "tom"), 0, 4)                      # intro: shaker, rim and tom only
    out += groove_hits(rnd, "delulu", ("Kick", "Snare", "rim", "shaker", "Open hat", "tom"), 4, 12)
    out += groove_hits(rnd, "empty", ("Closed Hat",), 8, 8)
    out += groove_hits(rnd, "ygana", ("Perc 1", "Perc 2", "Perc 3"), 8, 8, 0.25)
    out += groove_hits(rnd, "dame", ("Snare 2",), 12, 3)                                  # a second snare line, the way DAME stacks them

    def hit(bar, step, key, vel, dur=0.12):
        out.append((bar * 4.0 + step * STEP + (next(rnd) - 0.5) * 0.008, dur, key, _humanize(rnd, vel)))

    if True:                                                            # short bongo fill, then a snare fill into the loop
        for j, key in enumerate((63, 64, 63)):
            hit(11, 13 + j, key, 66 + j * 6, 0.2)
        for j, vel in enumerate((56, 70, 86, 104)):
            hit(BARS - 1, 12 + j, 38, vel, 0.2)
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


# Palm-muted single-note ostinato, the way Afrobeats rhythm guitar is played: a six-note motif per chord on a 3+3+2 grid, with a
# second rhythm every other bar and a dyad on the "and" of 3. The motifs walk chord tones with one passing note.
MOTIF = [[59, 62, 67, 62, 59, 64],             # G:  B D G D B E
         [62, 66, 69, 66, 62, 64],             # D:  D F# A F# D E
         [59, 64, 67, 64, 59, 62],             # Em: B E G E B D
         [60, 64, 67, 64, 60, 62]]             # C:  C E G E C D
RHYTHM_A = [0, 3, 6, 8, 10, 14]
RHYTHM_B = [0, 3, 6, 10, 11, 14]
ACCENT = [100, 70, 88, 72, 84, 66]
LICKS = [[(2, 0.5, 74), (2.5, 0.5, 71), (3, 1.0, 69)],                      # pentatonic answers in G major, one every second bar
         [(1.5, 0.5, 71), (2, 0.5, 74), (2.5, 0.5, 76), (3, 1.0, 74)],
         [(2, 0.5, 69), (2.5, 0.5, 71), (3, 0.5, 74), (3.5, 0.5, 71)],
         [(1.5, 0.5, 76), (2, 1.0, 74), (3, 0.5, 71), (3.5, 0.5, 69)]]
MELODY = [(0.0, 1.5, 74), (1.5, 0.5, 71), (2.0, 1.0, 69), (3.0, 1.0, 71)]   # long, singing line over the chorus bars


def guitar(rnd):
    out = []
    for bar in range(BARS):
        c = bar % 4
        b = bar * 4.0
        grid = RHYTHM_A if bar % 2 == 0 else RHYTHM_B
        for i, step in enumerate(grid):
            t = b + step * STEP + (SW if step % 2 else 0.0) + (next(rnd) - 0.5) * 0.01
            out.append((max(t, 0.0), 0.12, MOTIF[c][i], _humanize(rnd, ACCENT[i], 10)))
            if step == 10 and bar % 2 == 1:                           # a dyad on the "and" of 3
                out.append((max(t + 0.01, 0.0), 0.12, MOTIF[c][i] + 5, _humanize(rnd, 74, 8)))
        if bar % 4 == 3 and bar >= 4:                                 # a little run into the next chord
            for j, key in enumerate(RUN[c]):
                out.append((b + 3.5 + j * 0.125, 0.12, key + 12, _humanize(rnd, 74 + j * 6)))
    return out


def lick(rnd):
    out = []
    for bar in range(8, BARS):
        if bar % 2 == 1:
            for beat, dur, key in LICKS[(bar // 2) % 4]:
                out.append((bar * 4.0 + beat + (next(rnd) - 0.5) * 0.01, dur, key, _humanize(rnd, 78, 10)))
    return out


def melody(rnd):
    out = []
    for bar in range(12, BARS):
        if bar % 2 == 0:
            for beat, dur, key in MELODY:
                out.append((bar * 4.0 + beat + (next(rnd) - 0.5) * 0.01, dur, key, _humanize(rnd, 80, 8)))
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


PARTS = (("drums", drums, 9), ("bass", bass, 0), ("guitar", guitar, 1), ("keys", keys, 2), ("hook", hook, 3), ("lick", lick, 4), ("melody", melody, 5))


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
    os.makedirs(os.path.join(args.out_dir, "grooves"), exist_ok=True)           # each real groove on its own, eight bars, for the Afrobeat kit
    for name, g in GROOVES.items():
        notes = groove_hits(lcg(3), name, tuple(g["roles"]), 0, 8)
        write_midi(os.path.join(args.out_dir, "grooves", f"{name}-{g['bpm']}bpm.mid"), notes, bpm=float(g["bpm"]))
    print(f"wrote {len(GROOVES)} groove loops to grooves/")


if __name__ == "__main__":
    main()
