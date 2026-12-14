#!/usr/bin/env python3
"""A playing video: a short piece played on one of our instruments, shown the way "falling keys" clips show it: coloured bars drop onto a
large keyboard and two hands play it, inside the Catchy Player's own interface.

    python3 -I instrument-builder/playing_video.py compose --out <folder> [--piece slow-summer|sunday-light]
    python3 -I instrument-builder/playing_video.py compose --out <folder> --midi <file.mid> --title "<name>" [--subtitle "<composer>"]
        -> perf.json (every note in seconds, the pedal, the chords) and slow-summer.mid (the same piece, straight in time, for a DAW)
    python3 -I instrument-builder/playing_video.py audio --perf <folder>/perf.json --instrument <instrument.private.json> --datasets datasets
        -> audio.wav (the piece played by the instrument, mastered to -14 LUFS) and the scope data of every video frame, added to perf.json
    node player/stage/capture.js --perf <folder>/perf.json --audio <folder>/audio.wav --pack <pack folder> --out <folder>/video.mp4
        -> the video (1080 x 1920, 30 fps): the real player in a headless browser, the stage drawn over it (player/stage/stage.js)

The piece, "Slow Summer", is original: 72 bpm, C major, eight bars. The left hand rocks root, fifth, third, fifth and turns to eighth notes
for the second half; the right hand plays one small shape (up in thirds to a held top note, then a step back down) over each chord, the
same shape a step lower on every chord and an octave of the shape higher in the second half. A slow-down in the last bar. Everything is
kept inside a hand's reach (five fingers, or six keys when the hand opens) so that the hands in the picture can really play it.
The piece is played with a little unevenness (a few milliseconds of timing, a few steps of velocity, a slow breathing of the tempo)
from a fixed seed, so it is the same every time. The pedal is in the file: the audio holds notes while it is down, and the picture
shows the keys let go of while the sound goes on.
"""
import argparse
import json
import math
import os
import random
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))

FPS = 30
LEAD_IN_S = 1.3                     # bars are already falling before the first sound
TAIL_S = 3.2                        # the last chord rings out while the hands rest
KEY_LO, KEY_HI = 45, 81             # the big keyboard of Slow Summer: A2 to A5 (22 white keys)
PATCH = "keys.felt_grand"


def rubato(total_beats, bpm, ritard=0.55):
    """Seconds at the start of every 1/96 beat: a slow breathing of the tempo and a slow-down in the last bar."""
    step = 1.0 / 96
    t, out = 0.0, [0.0]
    for i in range(int(total_beats * 96) + 96):
        b = i * step
        k = 1.0 + 0.025 * math.sin(2 * math.pi * b / 8.0)
        if b > total_beats - 4:
            k *= 1.0 + ritard * ((b - (total_beats - 4)) / 4.0) ** 2
        t += (60.0 / bpm) * k * step
        out.append(t)
    return out


class Player:
    """Plays a piece: turns beats into seconds (with the breathing of the tempo) and adds a little human unevenness from a fixed seed."""

    def __init__(self, bpm, total_beats, seed=7, ritard=0.55):
        self.rnd = random.Random(seed)
        self.table = rubato(total_beats, bpm, ritard)
        self.notes = []

    def sec(self, beat):
        x = beat * 96
        i = max(0, min(int(x), len(self.table) - 2))
        return LEAD_IN_S + self.table[i] + (self.table[i + 1] - self.table[i]) * (x - i)

    def add(self, beat, dur, key, vel, hand, spread):
        jitter = self.rnd.uniform(-spread, spread)
        t0 = max(0.05, self.sec(beat) + jitter)
        t1 = self.sec(beat + dur)
        self.notes.append({"t": round(t0, 4), "dur": round(max(0.12, t1 - t0 - 0.02), 4), "key": key,
                           "vel": int(max(30, min(120, vel + self.rnd.randint(-4, 4)))), "hand": hand, "beat": round(beat, 3), "beats": dur})

    def finish(self, slug, title, bpm, key_range, chords, pedal_beats, total_beats, tail=TAIL_S):
        """chords: [(beat, name)]; pedal_beats: the beats where the pedal is let go and pressed again (the first one only presses)."""
        notes = self.notes
        last_end = max(n["t"] + n["dur"] for n in notes)
        pedal = []
        for i, b in enumerate(pedal_beats):
            if i:
                pedal.append((round(self.sec(b) - 0.07, 4), 0))
            pedal.append((round(self.sec(b) + 0.03, 4), 127))
        pedal.append((round(last_end + 1.6, 4), 0))
        out = []
        for i, (b, name) in enumerate(chords):
            t1 = self.sec(chords[i + 1][0]) if i + 1 < len(chords) else last_end + 1.6
            out.append({"t0": round(self.sec(b), 3), "t1": round(t1, 3), "name": name})
        notes.sort(key=lambda n: (n["t"], n["key"]))
        return {"slug": slug, "title": title, "bpm": bpm, "fps": FPS, "patch": PATCH, "range": list(key_range), "lead_in": LEAD_IN_S,
                "duration": round(last_end + tail, 3), "tail": tail, "notes": notes, "pedal": pedal, "chords": out,
                "pedal_beats": list(pedal_beats), "total_beats": total_beats}


# ---------------------------------------------------------------------------------------------------------------- Slow Summer
SS_BPM = 72.0
# chord name, bass root, fifth, third (all within one hand's five fingers: root to fifth is five white keys)
CH = {"Fmaj7": (53, 60, 57), "Em7": (52, 59, 55), "Dm7": (50, 57, 53), "Cmaj7": (48, 55, 52), "Cadd9": (48, 55, 52), "G7sus4": (55, 62, 60)}
BARS = ["Fmaj7", "Em7", "Dm7", "Cmaj7", "Fmaj7", "Em7", "Dm7", "Cadd9"]

# the right hand: (beat in the bar, length in beats, key); bar by bar
MELODY = [
    [(0, 1, 69), (1, 1, 72), (2, 1.5, 76), (3.5, .5, 74)],      # A C E D      over Fmaj7
    [(0, 1, 67), (1, 1, 71), (2, 1.5, 74), (3.5, .5, 72)],      # G B D C      over Em7
    [(0, 1, 65), (1, 1, 69), (2, 1.5, 72), (3.5, .5, 71)],      # F A C B      over Dm7
    [(0, 1, 64), (1, 1, 67), (2, 1, 71), (3, 1, 72)],           # E G B C      over Cmaj7, home
    [(0, 1, 72), (1, 1, 76), (2, 1.5, 81), (3.5, .5, 79)],      # C E A G      the same shape higher
    [(0, 1, 71), (1, 1, 74), (2, 1.5, 79), (3.5, .5, 76)],      # B D G E
    [(0, 1, 69), (1, 1, 72), (2, 1, 77), (3, 1, 74)],           # A C F D      Dm7 into G7sus4
    [(0, 1.5, 76), (1.5, .5, 74), (2, 6, 72)],                  # E D C held
]


def compose_slow_summer():
    pl = Player(SS_BPM, 8 * 4)
    add = pl.add
    for bar, name in enumerate(BARS):
        b0 = bar * 4
        root, fifth, third = CH[name]
        grow = 0 if bar < 4 else 8 if bar < 7 else -6                 # the second half is a little stronger, the last bar softer
        if bar < 4:                                                  # quarter notes: root, fifth, third, fifth
            for i, k in enumerate((root, fifth, third, fifth)):
                add(b0 + i, 1.0, k, 58 + (6 if i == 0 else 0) + grow, "L", 0.006)
        elif bar < 7:                                                # eighth notes: root, third, fifth, third ...
            r, f, t = CH[name]
            if bar == 6:
                for half, (rr, ff, tt) in enumerate((CH["Dm7"], CH["G7sus4"])):
                    for i, k in enumerate((rr, tt, ff, tt)):
                        add(b0 + half * 2 + i * 0.5, 0.5, k, 60 + (6 if i == 0 else 0) + grow, "L", 0.006)
            else:
                for i, k in enumerate((r, t, f, t, r, t, f, t)):
                    add(b0 + i * 0.5, 0.5, k, 58 + (6 if i % 4 == 0 else 0) + grow, "L", 0.006)
        else:                                                        # the last bar: C, G, E, G rolled slowly under the held tune
            for i, k in enumerate((48, 55, 52, 55)):
                add(b0 + i, 1.0 if i < 3 else 3.0, k, 54, "L", 0.006)
        for i, (beat, dur, k) in enumerate(MELODY[bar]):
            vel = 74 + grow + (8 if beat in (2, 2.0) else 0) - (6 if beat == 3.5 else 0)
            add(b0 + beat, dur, k, vel, "R", 0.010)
    chords = [(b * 4, name) for b, name in enumerate(BARS)]
    chords[6:7] = [(24, "Dm7"), (26, "G7sus4")]
    return pl.finish("slow-summer", "Slow Summer", SS_BPM, (KEY_LO, KEY_HI), chords, [b * 4 for b in range(8)], 32)


compose = compose_slow_summer


# ---------------------------------------------------------------------------------------------------------------- Sunday Light
SL_BPM = 72.0
SL_RANGE = (45, 83)                 # A2 to B5 (23 white keys)
# the left hand's chords: root, third, fifth. All of them lie inside one hand's five fingers (root to fifth is five white keys), below middle C's neighbour D4.
SL = {"Cadd9": (48, 52, 55), "Em7": (52, 55, 59), "Am7": (45, 48, 52), "Fmaj7": (53, 57, 60), "G": (55, 59, 62), "Fm": (53, 56, 60), "G7sus4": (55, 60, 62)}
# bar by bar: the chords (a bar may change half way)
SL_BARS = ["Cadd9", "Em7", "Am7", "Fmaj7", "Cadd9", "Em7", "Am7", ("Fmaj7", "G"),
           "Fmaj7", "G", "Em7", "Am7", "Fmaj7", "Fm", ("Cadd9", "G7sus4"), "Cadd9"]
# The tune: (beat, length, key, key of a second note played with it, or None).
# One rhythm opens nearly every bar (long, short, then two more): that is what makes the hook easy to sing back. The first three bars
# are E D C D / E G E D / C D E C: close steps around the home note, with one little leap up to G. The second time it ends higher and
# turns towards the dominant. Bars 9 to 12 are the lift: the same shapes carried up, in thirds, with the left hand playing fuller.
# Bar 14 is the bittersweet one: the chord goes from F major to F minor under C, A flat, F. Then home.
SL_MELODY = [
    [(0, 1.5, 76, None), (1.5, .5, 74, None), (2, 1, 72, None), (3, 1, 74, None)],       # E D C D          Cadd9
    [(0, 1.5, 76, None), (1.5, .5, 79, None), (2, 1, 76, None), (3, 1, 74, None)],       # E G E D          Em7
    [(0, 1.5, 72, None), (1.5, .5, 74, None), (2, 1, 76, None), (3, 1, 72, None)],       # C D E C          Am7
    [(0, 1.5, 69, None), (1.5, .5, 72, None), (2, 2, 76, None)],                         # A C E held       Fmaj7 (the E is its seventh, left open)
    [(0, 1.5, 76, None), (1.5, .5, 74, None), (2, 1, 72, None), (3, 1, 76, None)],       # E D C E
    [(0, 1.5, 76, None), (1.5, .5, 79, None), (2, 1, 76, None), (3, 1, 74, None)],       # E G E D
    [(0, 1.5, 72, None), (1.5, .5, 74, None), (2, 1, 76, None), (3, 1, 79, None)],       # C D E G         up, towards the lift
    [(0, 1, 72, None), (1, 1, 69, None), (2, 1, 71, None), (3, 1, 74, None)],            # C A B D          F then G: an open question
    [(0, 1.5, 81, 77), (1.5, .5, 79, 76), (2, 1, 77, 74), (3, 1, 79, 76)],               # A G F G in thirds, over Fmaj7
    [(0, 1.5, 79, 76), (1.5, .5, 81, 77), (2, 1, 79, 76), (3, 1, 77, 74)],               # G A G F          over G
    [(0, 1.5, 79, 76), (1.5, .5, 76, 72), (2, 1, 74, 71), (3, 1, 76, 72)],               # G E D E          over Em7
    [(0, 2.5, 81, 76), (2.5, .5, 79, 76), (3, 1, 76, 72)],                               # A held (with the E under it), G, E: the top of the piece
    [(0, 1.5, 76, None), (1.5, .5, 74, None), (2, 2, 72, None)],                         # E D C held       the hook's own fall, now over F
    [(0, 1.5, 72, None), (1.5, .5, 68, None), (2, 2, 65, None)],                         # C A flat F held  over F minor: the bittersweet turn
    [(0, 1, 67, None), (1, 1, 72, None), (2, 2, 74, None)],                              # G C D            C then G7sus4: nearly home
    [(0, 1.5, 76, None), (1.5, .5, 74, None), (2, 6, 72, None)],                         # E D C, held to the end
]


def compose_sunday_light():
    pl = Player(SL_BPM, 16 * 4, seed=11, ritard=0.5)
    add = pl.add
    # how strongly each part plays in each stretch of the piece: (left hand, right hand)
    level = [(46, 70)] * 4 + [(52, 76)] * 4 + [(60, 84)] * 4 + [(50, 72), (48, 70), (56, 74), (48, 70)]
    for bar, spec in enumerate(SL_BARS):
        b0 = bar * 4
        lv, rv = level[bar]
        halves = spec if isinstance(spec, tuple) else None
        if bar < 8 or bar in (14,):                                  # soft rolling eighths: root, third, fifth, third
            for half in range(2 if halves else 1):
                r, t, f = SL[halves[half] if halves else spec]
                span, off = (2, half * 2) if halves else (4, 0)
                for i in range(span * 2):
                    k = (r, t, f, t)[i % 4]
                    add(b0 + off + i * 0.5, 0.5, k, lv + (6 if i % 4 == 0 else 0), "L", 0.006)
        elif bar < 12:                                               # fuller: the root and fifth together at the start of each half bar
            r, t, f = SL[spec]
            for i in range(8):
                if i % 4 == 0:
                    add(b0 + i * 0.5, 0.5, r, lv + 6, "L", 0.006)
                    add(b0 + i * 0.5, 0.5, f, lv + 2, "L", 0.006)
                else:
                    add(b0 + i * 0.5, 0.5, (r, t, f, t)[i % 4], lv, "L", 0.006)
        elif bar < 15:                                               # quarter notes again, tender: root, fifth, third, fifth
            r, t, f = SL[spec]
            for i, k in enumerate((r, f, t, f)):
                add(b0 + i, 1.0, k, lv + (4 if i == 0 else 0), "L", 0.006)
        else:                                                        # the last bar: C, G, E, G rolled slowly under the held tune
            for i, k in enumerate((48, 55, 52, 55)):
                add(b0 + i, 1.0 if i < 3 else 3.0, k, 50, "L", 0.006)
        for beat, dur, k, low in SL_MELODY[bar]:
            vel = rv + (6 if beat == 0 else 0) - (6 if dur == .5 else 0) + (6 if bar == 11 and beat == 0 else 0)
            add(b0 + beat, dur, k, vel, "R", 0.010)
            if low is not None:
                add(b0 + beat, dur, low, vel - 10, "R", 0.010)
    chords = []
    for b, spec in enumerate(SL_BARS):
        if isinstance(spec, tuple):
            chords += [(b * 4, spec[0]), (b * 4 + 2, spec[1])]
        else:
            chords.append((b * 4, spec))
    pedal_beats = [b for b, _ in chords]                         # the pedal changes with every chord
    return pl.finish("sunday-light", "Sunday Light", SL_BPM, SL_RANGE, chords, pedal_beats, 64)


PIECES = {"slow-summer": compose_slow_summer, "sunday-light": compose_sunday_light}


# ---------------------------------------------------------------------------------------------------------------- any piece, from a MIDI file
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
SHAPES = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10), "sus4": (0, 5, 7), "add9": (0, 2, 4, 7), "dim": (0, 3, 6)}


def name_chord(weights, bass_pc):
    """The chord that best explains the pitch classes sounding in a window (weights: 12 numbers), or "" when nothing explains them well."""
    total = sum(weights)
    if total <= 0:
        return ""
    best, best_score = "", 0.0
    for root in range(12):
        for suffix, shape in SHAPES.items():
            tones = {(root + i) % 12 for i in shape}
            covered = sum(weights[pc] for pc in tones)
            other = total - covered
            missing = sum(1 for pc in tones if weights[pc] < 0.05 * total)
            score = covered - 0.6 * other - 0.12 * total * missing + (0.25 * total if root == bass_pc else 0.0)
            if score > best_score and covered / total >= 0.72:
                best, best_score = NAMES[root] + suffix, score
    return best


def white_span(lo, hi, least=22):
    """A keyboard from a white key to a white key that holds lo..hi with a little room, at least `least` white keys wide."""
    black = (1, 3, 6, 8, 10)
    lo -= 1
    hi += 1
    while lo % 12 in black:
        lo -= 1
    while hi % 12 in black:
        hi += 1
    def whites(a, b):
        return sum(1 for k in range(a, b + 1) if k % 12 not in black)
    flip = 0
    while whites(lo, hi) < least:
        if flip % 2 == 0 and hi < 107:
            hi += 1
            while hi % 12 in black:
                hi += 1
        elif lo > 24:
            lo -= 1
            while lo % 12 in black:
                lo -= 1
        flip += 1
    return lo, hi


def assign_hands(notes, split=60):
    """Which hand plays each note. Clearly low notes are the left hand's and clearly high ones the right's; the notes around `split` go to the
    hand that was playing nearest to them a moment ago, so a left hand that reaches up past middle C is not handed to the right."""
    last = {"L": (None, -9.0), "R": (None, -9.0)}
    for n in sorted(notes, key=lambda x: (x["t"], x["key"])):
        if n["key"] >= split + 5:
            h = "R"
        elif n["key"] <= split - 6:
            h = "L"
        else:
            dist = {}
            for side, (key, t) in last.items():
                dist[side] = abs(n["key"] - key) if key is not None and n["t"] - t < 1.5 else None
            if dist["L"] is None and dist["R"] is None or dist["L"] == dist["R"]:
                h = "R" if n["key"] >= split else "L"
            elif dist["L"] is None:
                h = "R"
            elif dist["R"] is None:
                h = "L"
            else:
                h = "L" if dist["L"] < dist["R"] else "R"
        n["hand"] = h
        last[h] = (n["key"], n["t"])
    return notes


def rebalance_hands(notes, reach=12):
    """A hand cannot play keys more than an octave apart at once. Where the file asks the right hand for a wide chord (a high melody note with chord notes far below
    it) the low notes go to the left hand, and the other way round, as long as that hand can reach them."""
    ordered = sorted(notes, key=lambda x: (x["t"], x["key"]))
    clusters, current = [], []
    for n in ordered:
        if current and n["t"] - current[0]["t"] > 0.05:
            clusters.append(current)
            current = []
        current.append(n)
    if current:
        clusters.append(current)
    span = lambda g: (max(x["key"] for x in g) - min(x["key"] for x in g)) if g else 0
    for cluster in clusters:
        for hand, other in (("R", "L"), ("L", "R")):
            group = sorted((x for x in cluster if x["hand"] == hand), key=lambda x: x["key"])
            moved = []
            while len(group) > 1 and span(group) > reach:
                moved.append(group.pop(0) if hand == "R" else group.pop(-1))
            if moved and span([x for x in cluster if x["hand"] == other] + moved) <= reach:
                for x in moved:
                    x["hand"] = other
    return notes


def release_for_reach(notes, max_held=5, max_span=9):
    """With the pedal down a pianist does not keep every key down: the bass note is let go as soon as the chord above it is played. A MIDI file made from a
    score holds every note for its written length, which asks one hand to hold keys more than an octave and a half apart. Here the key that has been
    down the longest is let go when a new one would make the hand's grip too wide or hold too many; the pedal keeps the sound (so only call this with a pedal)."""
    for hand in "LR":
        held = []
        for n in sorted((x for x in notes if x["hand"] == hand), key=lambda x: (x["t"], x["key"])):
            held = [m for m in held if m["t"] + m["dur"] > n["t"] + 1e-6]
            mates = [m for m in held if abs(m["t"] - n["t"]) < 0.05]            # the rest of the same chord stays
            while True:
                keys = [m["key"] for m in held] + [n["key"]]
                if len(keys) <= max_held and max(keys) - min(keys) <= max_span:
                    break
                old = [m for m in held if m not in mates]
                if not old:
                    break
                m = min(old, key=lambda x: x["t"])
                m["dur"] = round(max(0.15, n["t"] - m["t"] - 0.02), 4)
                held.remove(m)
            held.append(n)
    return notes


def from_midi(path, title, slug, subtitle="", split=60, humanize=True, chords=True, start=0.0, end=None, speed=1.0, auto_pedal=False):
    """Turns a MIDI file into a performance for the video.

    Hands: if the file keeps the two hands on two channels, that is used; otherwise the right hand plays from `split` (middle C) up, the left hand the rest.
    Pedal: the file's own sustain pedal (CC 64); with auto_pedal and no pedal in the file, the pedal changes at the lowest note the left hand starts, at most once every 1.4 beats.
    start, end: the part of the file to play, in seconds of the file; speed: 1.1 plays a tenth faster.
    humanize: a file made from a score is exactly in time and has flat dynamics, which looks and sounds stiff: a fixed seed adds a few milliseconds of
    unevenness and a slow drift of the tempo; if every note has the same velocity the melody is made louder than the accompaniment."""
    from sampler.midi import read_midi, notes_from_midi, _tick_to_seconds
    midi = read_midi(path)
    to_s = _tick_to_seconds(midi["ppq"], midi["tempos"])
    raw = [n for n in notes_from_midi(midi, pedal=False) if n.time >= start - 1e-6 and (end is None or n.time < end)]
    if not raw:
        raise ValueError("the MIDI file has no notes" + (" in that part" if start or end else ""))
    first = raw[0].time
    shift = LEAD_IN_S - first / speed
    rnd = random.Random(7)
    bpm = 60e6 / midi["tempos"][0][1] * speed
    flat = len({n.vel for n in raw}) <= 2
    channels = sorted({n.channel for n in raw})
    by_channel = None
    if len(channels) == 2:
        means = {c: sum(n.key for n in raw if n.channel == c) / sum(1 for n in raw if n.channel == c) for c in channels}
        if abs(means[channels[0]] - means[channels[1]]) >= 6:
            by_channel = max(means, key=means.get)

    def warp(t):                                        # seconds in the video; the tempo drifts slowly (about 5 hundredths of a second, every 7 seconds)
        return t + (0.05 * math.sin(2 * math.pi * (t - LEAD_IN_S) / 7.0) if humanize else 0.0)

    notes = []
    for n in raw:
        t = n.time / speed + shift
        dur = (min(n.dur, (end - n.time) if end is not None else n.dur)) / speed
        jitter = rnd.uniform(-0.006, 0.006) if humanize else 0.0
        vel = 0 if (humanize and flat) else n.vel                     # flat dynamics are replaced below by melody over accompaniment
        hand = None if by_channel is None else ("R" if n.channel == by_channel else "L")
        if humanize:
            vel += rnd.randint(-3, 3)
        notes.append({"t": round(max(0.05, warp(t) + jitter), 4), "dur": round(max(0.12, dur - 0.02), 4), "key": n.key, "vel": vel,
                      "hand": hand, "beat": round(n.time * bpm / 60.0 / speed, 3), "beats": round(n.dur * bpm / 60.0 / speed, 3)})
    if by_channel is None:
        assign_hands(notes, split)
    rebalance_hands(notes)
    for n in notes:
        if humanize and flat:
            n["vel"] += (72 if n["hand"] == "R" else 54) + (4 if n["key"] < 52 else 0)
        n["vel"] = int(max(30, min(120, n["vel"])))
    pedal, state = [], 0
    for tick, kind, ch, a, b in midi["events"]:
        if kind == "cc" and a == 64:
            tt = to_s(tick)
            if tt < start - 1e-6 or (end is not None and tt >= end):
                continue
            v = 127 if b >= 64 else 0
            if v != state:
                pedal.append((round(max(0.03, warp(tt / speed + shift)), 4), v))
                state = v
    last_end = max(n["t"] + n["dur"] for n in notes)
    if not pedal and auto_pedal:
        gap, last_change = 1.4 * 60.0 / bpm, -9.0
        for n in sorted((x for x in notes if x["hand"] == "L"), key=lambda x: x["t"]):
            together = [m for m in notes if m["hand"] == "L" and abs(m["t"] - n["t"]) < 0.03]
            if n["key"] != min(m["key"] for m in together) or n["t"] - last_change < gap:
                continue
            if pedal:
                pedal.append((round(n["t"] - 0.07, 4), 0))
            pedal.append((round(n["t"] + 0.03, 4), 127))
            last_change = n["t"]
        state = 127 if pedal else 0
    if state:
        pedal.append((round(last_end + 1.0, 4), 0))
    out = []
    if chords:
        win = 2 * 60.0 / bpm
        t = notes[0]["t"]
        while t < last_end:
            w, bass = [0.0] * 12, None
            for n in notes:
                a, b = max(n["t"], t), min(n["t"] + n["dur"], t + win)
                if b > a:
                    w[n["key"] % 12] += (b - a) * (1.0 + n["vel"] / 127.0)
                    if n["t"] >= t - 0.001 and (bass is None or n["key"] < bass):
                        bass = n["key"]
            name = name_chord(w, (bass if bass is not None else 0) % 12)
            if name:
                if out and out[-1]["name"] == name and abs(out[-1]["t1"] - t) < 1e-3:
                    out[-1]["t1"] = round(t + win, 3)
                else:
                    out.append({"t0": round(t, 3), "t1": round(t + win, 3), "name": name})
            t += win
    if pedal:
        release_for_reach(notes)
    lo, hi = white_span(min(n["key"] for n in notes), max(n["key"] for n in notes))
    notes.sort(key=lambda n: (n["t"], n["key"]))
    return {"slug": slug, "title": title, "subtitle": subtitle, "bpm": round(bpm, 2), "fps": FPS, "patch": PATCH, "range": [lo, hi], "lead_in": LEAD_IN_S,
            "duration": round(last_end + TAIL_S, 3), "tail": TAIL_S, "notes": notes, "pedal": pedal, "chords": out}


def write_midi_file(perf, path):
    """The same notes straight in time (no breathing, no jitter), for a DAW."""
    from sampler.midi import write_midi
    out = [(n["beat"] + 0.0, n["beats"], n["key"], 80 if n["hand"] == "R" else 62) for n in perf["notes"]]
    pedal = []
    for i, b in enumerate(perf["pedal_beats"]):
        if i:
            pedal.append((b - 0.05, 0))
        pedal.append((b + 0.03, 127))
    pedal.append((perf["total_beats"] + 1.5, 0))
    write_midi(path, out, bpm=perf["bpm"], pedal_events=pedal)


def pedal_down_at(perf, t):
    state = 0
    for pt, v in perf["pedal"]:
        if pt <= t:
            state = v
    return state > 0


def played_notes(perf):
    """The notes as the engine hears them: a note that ends while the pedal is down is held until the pedal comes up."""
    from sampler.midi import Note
    ups = [pt for pt, v in perf["pedal"] if v == 0]
    out = []
    for n in perf["notes"]:
        end = n["t"] + n["dur"]
        if pedal_down_at(perf, end):
            nxt = [u for u in ups if u > end]
            end = nxt[0] if nxt else end
        out.append(Note(n["t"], end - n["t"], n["key"], n["vel"], 0))
    return out


def scope_frames(audio, sr, fps, count):
    """What the player's live scope would show at each frame: 72 spectrum bands (with the fall and the falling caps), 128 points of waveform, the level."""
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    n_fft = 2048
    win = np.hanning(n_fft)
    bins = n_fft // 2
    lo, hi = 38.0, min(14000.0, sr / 2 - 1)
    edges = [min(bins - 1, int(round(lo * (hi / lo) ** (i / 72) / (sr / 2) * bins))) for i in range(73)]
    bands, peaks = np.zeros(72), np.zeros(72)
    out = {"bands": [], "peaks": [], "wave": [], "level": []}
    for k in range(count):
        c = int(round(k / fps * sr))
        seg = np.zeros(n_fft)
        a, b = max(0, c - n_fft // 2), min(len(mono), c + n_fft // 2)
        if b > a:
            seg[(a - (c - n_fft // 2)):(a - (c - n_fft // 2)) + (b - a)] = mono[a:b]
        mag = np.abs(np.fft.rfft(seg * win)) / (n_fft / 4)
        byte = np.clip((20 * np.log10(mag + 1e-9) + 100.0) / 70.0, 0, 1) * 255
        for i in range(72):
            m = byte[edges[i]:max(edges[i], edges[i + 1] - 1) + 1].max()
            v = (m / 255.0) ** 1.6
            bands[i] = max(v, bands[i] * 0.74)                      # the app's 0.86 a frame at 60 fps, twice over at 30
            peaks[i] = max(bands[i], peaks[i] - 0.012)
        out["bands"].append([round(float(x), 3) for x in bands])
        out["peaks"].append([round(float(x), 3) for x in peaks])
        out["wave"].append([round(float(x), 3) for x in seg[::16]])
        out["level"].append(round(float(np.sqrt((seg ** 2).mean())), 4))
    return out


def cmd_compose(a):
    os.makedirs(a.out, exist_ok=True)
    if a.midi:
        if not a.title:
            raise SystemExit("--title is needed with --midi")
        slug = "".join(c if c.isalnum() else "-" for c in a.title.lower()).strip("-")
        perf = from_midi(a.midi, a.title, slug, subtitle=a.subtitle, split=a.split, humanize=not a.exact, chords=not a.no_chords,
                         start=a.start, end=a.end, speed=a.speed, auto_pedal=a.auto_pedal)
    else:
        perf = PIECES[a.piece]()
    with open(os.path.join(a.out, "perf.json"), "w", encoding="utf-8") as f:
        json.dump(perf, f)
    if "pedal_beats" in perf:                    # our own pieces also come as a MIDI file for a DAW; a piece that came from a MIDI file already has one
        write_midi_file(perf, os.path.join(a.out, perf["slug"] + ".mid"))
    print(f"{len(perf['notes'])} notes, {perf['duration']} s -> {a.out}")


def cmd_audio(a):
    from sampler.engine import Engine, write_wav
    from sampler.instrument import Instrument
    from sampler.master import master
    from sampler import loudness

    with open(a.perf, encoding="utf-8") as f:
        perf = json.load(f)
    sr = 44100
    inst = Instrument.load(a.instrument)
    engine = Engine(inst, a.datasets, sr=sr)
    audio, stats = engine.render(played_notes(perf), patch=perf["patch"], tail_s=perf.get("tail", TAIL_S) + 1.0)
    mastered, rep = master(audio, sr, preset="clean", target_lufs=a.lufs, ceiling_db=-1.0)
    want = int(perf["duration"] * sr)
    if mastered.shape[0] < want:
        mastered = np.vstack([mastered, np.zeros((want - mastered.shape[0], mastered.shape[1]), mastered.dtype)])
    mastered = mastered[:want]
    out = os.path.join(os.path.dirname(a.perf), "audio.wav")
    write_wav(out, mastered, sr)
    count = int(math.ceil(perf["duration"] * perf["fps"]))
    perf["frames"] = scope_frames(mastered, sr, perf["fps"], count)
    with open(a.perf, "w", encoding="utf-8") as f:
        json.dump(perf, f)
    m = loudness.measure(mastered, sr)
    print(json.dumps({"audio": out, "seconds": round(mastered.shape[0] / sr, 2), "frames": count, "lufs": round(float(m["lufs"]), 2), "master": rep}, default=float))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compose")
    c.add_argument("--out", required=True)
    c.add_argument("--piece", default="slow-summer", choices=sorted(PIECES))
    c.add_argument("--midi", help="play this MIDI file instead of one of our own pieces (needs --title)")
    c.add_argument("--title", default="")
    c.add_argument("--subtitle", default="", help="the line under the title, e.g. the composer; default: an original piece")
    c.add_argument("--split", type=int, default=60, help="the key from which up the right hand plays (60 = middle C)")
    c.add_argument("--exact", action="store_true", help="play exactly as written, without the little unevenness")
    c.add_argument("--no-chords", action="store_true", help="do not show chord names")
    c.add_argument("--start", type=float, default=0.0, help="play from this second of the file")
    c.add_argument("--end", type=float, default=None, help="stop at this second of the file")
    c.add_argument("--speed", type=float, default=1.0, help="1.1 plays a tenth faster")
    c.add_argument("--auto-pedal", action="store_true", help="the file has no pedal: change it at the lowest note the left hand starts, at most once every 1.4 beats")
    u = sub.add_parser("audio")
    u.add_argument("--perf", required=True)
    u.add_argument("--instrument", required=True)
    u.add_argument("--datasets", default="datasets")
    u.add_argument("--lufs", type=float, default=-14.0)
    a = ap.parse_args()
    {"compose": cmd_compose, "audio": cmd_audio}[a.cmd](a)


if __name__ == "__main__":
    main()
