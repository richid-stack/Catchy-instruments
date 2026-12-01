#!/usr/bin/env python3
"""Write an eight-bar amapiano groove at 112 bpm in A minor as MIDI, one file per instrument.

    python3 -I instrument-builder/demo_amapiano.py --out-dir generated-instruments/amapiano/demo

Writes drums.mid (Amapiano Drums keys), log.mid (log drum riff that slides into each next bar), bass.mid (sub bass),
keys.mid (piano stabs and runs), rhodes.mid (held chords), bells.mid (a high line that joins in the second half), guitar.mid (picked chord tones in the second half),
flute.mid (a hook over the second half) sax.mid (a low answer in the last two bars)
and strings.mid (an airy string pad holding each chord from the third bar).
band.mid has them all on separate MIDI channels (drums on 10), for an all-in-one instrument's parts.
The chords are Am9, Fmaj7, Dm9 and E7 for two bars each cycle of four, played twice.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 112.0
BARS = 8
ROOTS = [45, 41, 38, 40]                       # A2, F2, D2, E2: the log drum's register
CHORDS = [[57, 60, 64, 67, 71],                # Am9
          [53, 57, 60, 64, 67],                # Fmaj7 (with the ninth)
          [50, 57, 60, 65, 69],                # Dm9
          [52, 56, 59, 62, 66]]                # E7 (with the ninth)
SWING = 0.06                                   # every second sixteenth lands this much (in beats) late


def _swung(i):
    return i * 0.25 + (SWING if i % 2 else 0.0)

CHANNELS = {'drums': 9, 'log': 1, 'bass': 0, 'keys': 2, 'rhodes': 3, 'bells': 4, 'guitar': 5, 'flute': 6, 'sax': 7, 'strings': 8}                  # band.mid: one MIDI channel per instrument (drums on channel 10), for an all-in-one's parts


def drums():
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        for beat, vel in ((0.0, 112), (1.5, 88), (2.0, 104), (3.5, 82)):          # soft, syncopated kick
            out.append((b + beat, 0.2, 36, vel))
        for beat, vel in ((1.0, 100), (3.0, 108)):                                  # clap and snare on 2 and 4
            out.append((b + beat, 0.2, 39, vel))
            out.append((b + beat, 0.2, 38, vel - 40))
        out.append((b + 2.75, 0.1, 37, 76))
        if bar % 2:
            out.append((b + 0.75, 0.1, 37, 62))
        for i in range(16):                                                         # shaker in swung sixteenths
            out.append((b + _swung(i), 0.1, 54, 84 if i % 4 == 0 else (66 if i % 2 == 0 else 48)))
        for i in range(4):                                                          # closed hat on the beat, open hat on the 'and'
            out.append((b + i, 0.1, 42, 78))
            out.append((b + i + 0.5, 0.3, 46, 82))
        if bar >= 2:                                                                # congas and bongos join
            for beat, key, vel in ((0.5, 62, 78), (1.25, 63, 70), (2.5, 62, 74), (3.25, 64, 66), (3.75, 63, 72)):
                out.append((b + beat, 0.2, key, vel))
        if bar >= 4:
            out.append((b + 1.0, 0.1, 55, 70)); out.append((b + 3.0, 0.1, 55, 70))
            out.append((b + 1.75, 0.1, 60, 82)); out.append((b + 3.5, 0.1, 61, 78))
        if bar == 7:                                                                # fill into the loop
            for j, key in enumerate((62, 63, 60, 61, 62, 63, 60, 61)):
                out.append((b + 3.0 + j * 0.125, 0.1, key, 70 + j * 4))
            out.append((b + 3.5, 0.1, 40, 100))
    return out


def log_drum():
    """Bouncy riff on the chord roots; the last note of each bar runs into the next root, so a sliding patch glides."""
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        r = ROOTS[bar % 4]
        nxt = ROOTS[(bar + 1) % 4]
        riff = [(0.0, 0.7, r, 112), (0.75, 0.6, r + 12, 96), (1.5, 0.45, r + 7, 92), (2.0, 0.7, r, 108),
                (2.75, 0.45, r + 12, 90), (3.25, 0.85 if bar % 4 != 3 else 0.7, r + (10 if bar % 4 in (0, 1) else 7), 100)]
        for beat, dur, key, vel in riff:
            out.append((b + beat, dur, key, vel))
        if bar % 2 == 1:
            out.append((b + 3.75, 0.5, nxt, 100))
    return out


def sub():
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        r = ROOTS[bar % 4] - 12
        out.append((b, 1.9, r, 100))
        out.append((b + 2.0, 1.4, r, 96))
        out.append((b + 3.5, 0.45, r + 7 if bar % 4 != 3 else r + 12, 84))
    return out


def keys():
    out = []
    for bar in range(BARS):
        b = bar * 4.0
        chord = CHORDS[bar % 4]
        for beat, dur, vel in ((0.0, 0.45, 84), (0.75, 0.3, 70), (1.5, 0.4, 78), (2.25, 0.3, 68), (3.0, 0.45, 80)):
            for n, key in enumerate(chord[1:]):                                    # the root belongs to the bass
                out.append((b + beat + n * 0.012, dur, key, max(40, vel - n * 3)))
        if bar % 4 == 3:                                                           # run up the A minor pentatonic into the next cycle
            for j, key in enumerate((69, 72, 74, 76, 79, 81)):
                out.append((b + 3.25 + j * 0.125, 0.2, key, 66 + j * 6))
    return out


def rhodes():
    out = []
    for bar in range(BARS):
        for key in CHORDS[bar % 4]:
            out.append((bar * 4.0, 3.9, key + 12 if key < 55 else key, 56))
    return out


def bells():
    line = [(0.0, 76), (0.75, 79), (1.5, 81), (2.5, 79), (3.0, 76)]            # per two bars, shifted with the chords
    out = []
    for bar in range(4, BARS):
        shift = (0, -4, -7, -5)[bar % 4]
        for beat, key in line:
            out.append((bar * 4.0 + beat, 0.5, key + shift, 76))
    return out


GUITAR_PICKS = ((0.0, 1, 0.9, 74), (0.75, 2, 0.5, 64), (1.5, 3, 0.9, 70), (2.5, 2, 0.5, 62), (3.0, 4, 0.9, 72))     # (beat, chord tone, length, velocity)


def guitar():
    """Picked chord tones in a syncopated pattern, in the second half, under the bells."""
    out = []
    for bar in range(4, BARS):
        chord = CHORDS[bar % 4]
        for beat, idx, dur, vel in GUITAR_PICKS:
            out.append((bar * 4.0 + beat, dur, chord[idx], vel))
    return out


FLUTE_LINES = (((0.5, 1.0, 76), (2.0, 1.5, 79), (3.5, 0.5, 76)),          # Am: E5 G5 E5
               ((0.5, 1.0, 77), (2.0, 1.5, 81), (3.5, 0.5, 77)),          # F: F5 A5 F5
               ((0.5, 1.0, 74), (2.0, 1.5, 77), (3.5, 0.5, 74)),          # Dm: D5 F5 D5
               ((0.5, 1.0, 76), (2.0, 1.5, 80), (3.5, 0.5, 78)))          # E7: E5 G#5 F#5


def flute():
    out = []
    for bar in range(4, BARS):
        for beat, dur, key in FLUTE_LINES[bar % 4]:
            out.append((bar * 4.0 + beat, dur, key, 78))
    return out


def sax():
    """A low answer under the flute in the last two bars."""
    out = []
    for bar, notes in ((6, ((1.0, 1.0, 65), (2.5, 1.5, 69))), (7, ((1.0, 1.0, 66), (2.5, 1.5, 68)))):         # Dm: F4 A4; E7: F#4 G#4
        for beat, dur, key in notes:
            out.append((bar * 4.0 + beat, dur, key, 74))
    return out


def strings():
    """Each chord held for the whole bar by the strings, from the third bar; a note below the pad's lowest key goes up an octave."""
    return [(bar * 4.0, 3.9, key + 12 if key < 52 else key, 56) for bar in range(2, BARS) for key in CHORDS[bar % 4]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    band = []
    for name, fn in (("drums", drums), ("log", log_drum), ("bass", sub), ("keys", keys), ("rhodes", rhodes), ("bells", bells), ("guitar", guitar), ("flute", flute), ("sax", sax), ("strings", strings)):
        notes = fn()
        path = os.path.join(args.out_dir, f"{name}.mid")
        write_midi(path, notes, bpm=BPM)
        band += [(*n, CHANNELS[name]) for n in notes]
        print(f"wrote {path} ({len(notes)} notes)")
    write_midi(os.path.join(args.out_dir, "band.mid"), band, bpm=BPM)
    print(f"wrote band.mid ({len(band)} notes on {len(CHANNELS)} channels)")


if __name__ == "__main__":
    main()
