#!/usr/bin/env python3
"""A modern R&B beat: "Night Drive" (working title), 75 bpm in B-flat minor, 44 bars (2:21). The beat leads; the voice is texture.

    python3 -I instrument-builder/song_rnb_modern.py write  --out-dir generated-instruments/rnb/songs/night-drive
    python3 -I instrument-builder/song_rnb_modern.py render --song-dir generated-instruments/rnb/songs/night-drive \
        --instrument generated-instruments/rnb/all-in-one/instrument.private.json --datasets datasets --work <folder>

`write` makes one MIDI file per part, band.mid (every part on its own channel, drums on 10) and song.json (tempo, key, sections in
bars, chords, the patch each part plays, every chop and where it lands). `render` plays band.mid through the R&B all-in-one: one
24-bit stem per part, the mix and the mastered mix in <folder>.

Modern R&B does not put a singer on top. The beat is the song (soft kick, a crisp backbeat, swung hats with gaps, an 808 that slides,
a Rhodes with room around it) and the voice is cut into syllables and used as texture that fills the gaps:
- the Chops patches of the R&B all-in-one (dry, an octave down, an octave up, wet with echo, reverse swells): 46 short syllables of the
  Jaded vocals, each on one key, the same chop on the same key in every patch;
- a chop only lands where its note is a tone of the chord under it (see `chop_fit`), and it lands where its first attack is on the
  grid (the manifest says how long each chop takes to hit), pushed late on the off-sixteenths so that it swings with the hats;
- the chops are a two-bar motif that comes back with small changes, never a line; the low ones sit under, the high ones shimmer over
  the drop, the echo ones are left ringing into the next bar, and a reverse swell breathes in two beats before every new section.
There is no sung line and no instrument lead.

Form:  intro 4 | groove 8 | groove 8 | break 4 | drop 8 | drop 8 | outro 4
"""
import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 75.0
BEAT_S = 60.0 / BPM
KEY = "B-flat minor"
TITLE = "Night Drive (working title)"
SECTIONS = [("intro", 4), ("groove_1", 8), ("groove_2", 8), ("break", 4), ("drop_1", 8), ("drop_2", 8), ("outro", 4)]
MANIFEST = os.path.join(HERE, "..", "generated-instruments", "rnb", "chops", "manifest.json")
SWING = 0.06            # beats: the off-sixteenths come late
LAYBACK_S = 0.035       # seconds: chops sit a touch behind the beat (measured on the render: their attacks were 27 ms ahead of where the manifest puts them)

# name: (voicing for the keys, pads and strings, root for the 808 and the bass)
CHORD = {
    "Fm9": ([53, 56, 60, 63, 67], 29),
    "Ebm9": ([51, 54, 58, 61, 65], 27),
    "Bbm9": ([56, 58, 61, 65, 72], 34),
    "Gbmaj9": ([54, 58, 61, 65, 68], 30),
    "Dbmaj9": ([49, 53, 56, 60, 63], 25),
}
CHORD_PCS = {"Fm9": {5, 8, 0, 3, 7}, "Ebm9": {3, 6, 10, 1, 5}, "Bbm9": {10, 1, 5, 8, 0}, "Gbmaj9": {6, 10, 1, 5, 8}, "Dbmaj9": {1, 5, 8, 0, 3}}
NOTE_PC = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
INTRO = ["Fm9", "Bbm9", "Gbmaj9", "Ebm9"]
GROOVE = ["Fm9", "Bbm9", "Gbmaj9", "Ebm9"]
BREAK = ["Gbmaj9", "Ebm9", "Gbmaj9", "Ebm9"]
DROP = ["Dbmaj9", "Ebm9", "Fm9", "Bbm9"]
OUTRO = ["Fm9", "Ebm9", "Fm9", "Fm9"]
PROGRESSION = {"intro": INTRO, "groove_1": GROOVE * 2, "groove_2": GROOVE * 2, "break": BREAK, "drop_1": DROP * 2, "drop_2": DROP * 2, "outro": OUTRO}
# how loud each section plays, as a factor on the written velocities
LEVEL = {"intro": 0.78, "groove_1": 0.86, "groove_2": 0.92, "break": 0.78, "drop_1": 1.0, "drop_2": 1.0, "outro": 0.76}

# part: MIDI channel from 0
CHANNELS = {"808": 0, "bass": 1, "keys": 2, "guitar": 4, "vibes": 5, "strings": 6, "chops": 8, "drums": 9, "piano": 10,
            "low": 11, "high": 12, "echo": 13, "swells": 14}
PARTS = {   # part: (name shown, patch)
    "drums": ("Drums", "drums.kit"), "808": ("808", "808.flawless"), "bass": ("Bass", "bass.finger_slide"),
    "keys": ("Rhodes", "rhodes.dream"), "guitar": ("Guitar", "guitar.silk_clean"), "vibes": ("Vibes", "studio.vibes"),
    "strings": ("Strings", "strings.pad_warm"), "piano": ("Piano", "softkeys.dream"),
    "chops": ("Chops", "chops.dry"), "low": ("Low", "chops.low"), "high": ("High", "chops.high"),
    "echo": ("Echo", "chops.wet"), "swells": ("Swells", "chops.rev"),
}
CHOP_PARTS = ("chops", "low", "high", "echo", "swells")
# how loud a chop part is while it plays, alone, in LUFS: render sets its gain from this. The bed is balanced by the all-in-one.
CHOP_TARGET_LUFS = {"chops": -25.0, "low": -26.0, "high": -30.0, "echo": -27.0, "swells": -28.0}
# the band is trimmed against the all-in-one's levels: the beat is the song
TRIM_DB = {"drums": -1.0, "808": -1.0, "bass": -3.0, "keys": 2.0, "guitar": -3.0, "vibes": -3.0, "strings": 1.0, "piano": 1.0}

# the motif of a four-bar loop: per bar, (beat, part, what): "chop" is a chop on a tone of the chord; "breath" is an unpitched one
GROOVE_MOTIF = [
    [(0.75, "chops", "chop"), (2.5, "chops", "chop")],
    [(1.5, "chops", "chop"), (3.25, "low", "chop")],
    [(0.75, "chops", "chop"), (2.25, "chops", "chop"), (3.5, "echo", "chop")],
    [(1.25, "low", "chop"), (2.75, "chops", "chop")],
]
DROP_MOTIF = [
    [(0.5, "chops", "chop"), (1.75, "chops", "chop"), (2.5, "high", "chop"), (3.25, "chops", "chop")],
    [(0.75, "chops", "chop"), (1.5, "echo", "chop"), (2.25, "chops", "chop"), (3.5, "chops", "breath")],
    [(0.5, "chops", "chop"), (1.25, "chops", "chop"), (2.75, "high", "chop"), (3.5, "echo", "chop")],
    [(0.75, "chops", "chop"), (1.75, "low", "chop"), (2.5, "chops", "chop"), (3.25, "chops", "breath")],
]
INTRO_MOTIF = [[], [(2.5, "echo", "chop")], [], [(1.5, "echo", "chop")]]
BREAK_MOTIF = [[(1.5, "low", "chop")], [(2.75, "echo", "chop")], [(0.75, "low", "chop")], []]
OUTRO_MOTIF = [[(1.5, "echo", "chop")], [(2.5, "low", "chop")], [(1.5, "echo", "chop")], []]
MOTIF = {"intro": INTRO_MOTIF, "groove_1": GROOVE_MOTIF, "groove_2": GROOVE_MOTIF, "break": BREAK_MOTIF,
         "drop_1": DROP_MOTIF, "drop_2": DROP_MOTIF, "outro": OUTRO_MOTIF}
# bars (section, bar in section) where the voice stays out: the first groove opens on the beat alone, and the bar before a drop is only the swell
QUIET = {("groove_1", 0), ("groove_1", 2), ("groove_1", 7), ("groove_2", 7)}
MAX_DUR = {"chops": 0.45, "high": 0.45, "low": 0.8, "echo": 0.6}      # seconds: how long a chop on each part may be
LOW_VEL, HIGH_VEL = 88, 70       # velocity is loudness only: the chops are levelled by the part gain, these set the part's touch

# drum map: 36 kick, 38 snare, 39 clap, 40 rim, 41 low tom, 42 closed hat, 44 pedal hat, 46 open hat, 47 tom, 49 crash
HAT_ACCENT = (86, 46, 66, 44)


def load_chops(path=MANIFEST):
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    return m["chops"]


def swung(beat):
    """The off-sixteenths (x.25 and x.75) come late."""
    return beat + SWING if round(beat * 4) % 2 == 1 else beat


class Song:
    def __init__(self, seed=75, chops=None):
        self.rng = random.Random(seed)
        self.chops = chops if chops is not None else load_chops()
        self.bar = {}                      # section -> first bar
        pos = 0
        for name, n in SECTIONS:
            self.bar[name] = pos
            pos += n
        self.bars = pos
        self.parts = {name: [] for name in CHANNELS}
        self.placed = []                   # every chop: section, bar, beat, part, chop, the chord under it
        self.motif_made = {}               # (motif id, bar of the loop, event) -> chop: the motif comes back, with some changes
        self.recent = []

    def add(self, part, section, bar_in, beat, dur, key, vel, humanize=True):
        v = vel * LEVEL[section]
        if humanize:
            v += self.rng.randint(-3, 3)
        start = (self.bar[section] + bar_in) * 4.0 + beat
        if humanize and part != "drums":
            start = max(0.0, start + self.rng.uniform(-0.012, 0.012))
        self.parts[part].append((round(start, 4), dur, int(key), max(24, min(120, int(round(v))))))

    def chord(self, section, bar_in):
        return PROGRESSION[section][bar_in]

    # ------------------------------------------------------------------ the voice, as chops
    def pick(self, chord, kind, part="chops"):
        """A chop on a tone of the chord (or an unpitched one), not one of the last few, and from another take than the last.
        The stabs are short syllables; the low and echo parts may take longer ones."""
        if kind == "breath":
            cands = [c for c in self.chops if c["note"] is None]
        else:
            fits = [c for c in self.chops if c["note"] and NOTE_PC[c["note"]] in CHORD_PCS[chord]]
            cands = [c for c in fits if c["dur"] <= MAX_DUR[part]] or fits
        fresh = [c for c in cands if c["id"] not in self.recent[-5:]] or cands
        other = [c for c in fresh if not self.recent or c["source"] != self.recent_source()] or fresh
        c = self.rng.choice(other)
        self.recent.append(c["id"])
        return c

    def recent_source(self):
        last = self.recent[-1]
        return next(c["source"] for c in self.chops if c["id"] == last)

    def voice(self):
        for section, n in SECTIONS:
            motif = MOTIF[section]
            family = section.split("_")[0] if section.startswith(("groove", "drop")) else section
            for b in range(n):
                loop_bar = b % 4
                chord = self.chord(section, b)
                if (section, b) in QUIET:
                    continue
                for e, (beat, part, kind) in enumerate(motif[loop_bar]):
                    memo = (family, loop_bar, e)
                    c = self.motif_made.get(memo)
                    if c is None or (kind == "chop" and b >= 4 and self.rng.random() < 0.30):       # the second time round a few change
                        c = self.pick(chord, kind, part)
                        self.motif_made[memo] = c
                    elif kind == "chop" and NOTE_PC.get(c["note"], -1) not in CHORD_PCS[chord]:     # the same chop over another chord: take one that fits
                        c = self.pick(chord, kind, part)
                        self.motif_made[memo] = c
                    self.place(part, section, b, beat, c, chord)
            # a reverse swell breathes in two beats before every new section, and before the second half of a drop
            if section != "intro":
                self.swell(section, 0)
            if section.startswith("drop"):
                self.swell(section, 4)

    def place(self, part, section, bar_in, beat, c, chord):
        """One chop: its first attack lands on `beat` (swung)."""
        start = (self.bar[section] + bar_in) * 4.0 + swung(beat) - (c["hit"] - LAYBACK_S) / BEAT_S
        vel = {"low": LOW_VEL, "high": HIGH_VEL}.get(part, 100 if c["note"] else 72)
        vel = max(24, min(120, int(round(vel * LEVEL[section])) + self.rng.randint(-3, 3)))
        self.parts[part].append((round(max(0.0, start), 4), 0.5, c["key"], vel))
        self.placed.append({"section": section, "bar": self.bar[section] + bar_in + 1, "beat": beat, "part": PARTS[part][0], "chop": c["name"],
                            "key": c["key"], "note": c["note"], "chord": chord, "hit_beat": round(swung(beat), 3)})

    def swell(self, section, bar_in):
        """A reverse swell that ends on the first beat of the bar: 2 beats long, so it starts at beat 3 of the bar before."""
        chord = PROGRESSION[section][bar_in % len(PROGRESSION[section])]
        cands = [c for c in self.chops if c["note"] and NOTE_PC[c["note"]] in CHORD_PCS[chord]]
        c = self.rng.choice(cands)
        start = (self.bar[section] + bar_in) * 4.0 - 2.0
        self.parts["swells"].append((round(start, 4), 1.6, c["key"], max(24, min(120, int(round(96 * LEVEL[section]))))))
        self.placed.append({"section": section, "bar": self.bar[section] + bar_in + 1, "beat": 0.0, "part": "Swells", "chop": c["name"], "key": c["key"],
                            "note": c["note"], "chord": chord, "hit_beat": 0.0, "swell": True})

    # ------------------------------------------------------------------ drums: soft kick, crisp backbeat, swung hats with gaps
    def drums(self):
        d = lambda sec, b, beat, dur, key, vel: self.add("drums", sec, b, swung(beat), dur, key, vel)  # noqa: E731
        for section, n in SECTIONS:
            drop = section.startswith("drop")
            groove = section.startswith("groove")
            for b in range(n):
                last = b == n - 1
                if section == "intro":
                    if b == 3:
                        for i in range(4, 8):
                            d(section, b, i * 0.5, 0.1, 42, 26 + 6 * (i - 4))
                    continue
                if section == "break":
                    for i in range(4):
                        d(section, b, i, 0.1, 44, 30)
                    if b == 3:                                                          # a ghost roll into the drop
                        for k, v in enumerate((34, 42, 52, 64, 78)):
                            d(section, b, 2.5 + k * 0.3, 0.1, 38, v)
                    continue
                if section == "outro":
                    if b <= 1:
                        d(section, b, 0.0, 0.2, 36, 90 - 14 * b)
                        d(section, b, 1.0, 0.2, 38, 80 - 14 * b)
                        d(section, b, 3.0, 0.2, 38, 70 - 14 * b)
                        for i in range(8):
                            d(section, b, i * 0.5, 0.1, 42, (62, 36, 48, 36)[i % 4] - 12 * b)
                    continue
                if b % 2 == 0:
                    kicks = [(0.0, 108 if drop else 100), (2.75, 80)]
                else:
                    kicks = [(0.0, 104 if drop else 96), (1.75, 74), (2.5, 92)] + ([(3.5, 70)] if drop else [])
                if section == "groove_1" and b == 0:
                    kicks = [(0.0, 104), (2.5, 84)]
                for beat, v in kicks:
                    d(section, b, beat, 0.2, 36, v)
                for beat in (1.0, 3.0):                                                 # backbeat: snare under a clap
                    d(section, b, beat, 0.2, 38, 104 if drop else 94)
                    d(section, b, beat, 0.2, 39, 72 if drop else 56)
                if b % 2 == 1:
                    d(section, b, 2.25, 0.1, 40, 40)                                    # a rim ghost
                gap = (b % 4 == 3)                                                      # the last bar of a loop leaves room
                for i in range(8):
                    if gap and i >= 6:
                        continue                                                        # the hats drop out for the last beat of the loop
                    if groove and b % 2 == 0 and i == 5:
                        continue
                    d(section, b, i * 0.5, 0.1, 42, HAT_ACCENT[i % 4] - (6 if groove else 0))
                if section == "groove_2" or drop:                                       # ghost sixteenths between the eighths
                    for beat, v in ((0.75, 32), (2.75, 34)) + (((1.75, 30),) if drop else ()):
                        d(section, b, beat, 0.1, 42, v)
                if drop and b % 4 == 3:                                                 # triplet hats roll into the next loop
                    for j in range(5):
                        d(section, b, 3.0 + j * 0.1667, 0.1, 42, 44 + 6 * j)
                if section == "drop_1" and b == 0:
                    d(section, b, 0.0, 1.5, 49, 76)                                     # a crash where the drop lands
                if last and groove:                                                     # a short fill out of the groove
                    for k, v in enumerate((50, 60, 72)):
                        d(section, b, 3.25 + k * 0.25, 0.1, 47 if k % 2 else 38, v)

    # ------------------------------------------------------------------ 808 and bass
    def low_end(self):
        for section, n in SECTIONS:
            drop = section.startswith("drop")
            for b in range(n):
                r = CHORD[PROGRESSION[section][b]][1]
                nxt = CHORD[PROGRESSION[section][b + 1]][1] if b + 1 < n else None
                if section == "intro":
                    if b >= 2:
                        self.add("808", section, b, 0.0, 3.9 if b == 3 else 3.2, r, 88)
                    continue
                if section == "break":
                    if b in (0, 2):
                        self.add("808", section, b, 0.0, 3.8, r, 86)
                    continue
                if section == "outro":
                    if b == 0:
                        self.add("808", section, b, 0.0, 1.6, r, 94)
                        self.add("808", section, b, 2.5, 1.3, r, 82)
                    if b == 3:
                        self.add("808", section, b, 0.0, 3.9, r, 88)
                    continue
                if b % 2 == 0:
                    self.add("808", section, b, 0.0, 1.9 if not drop else 1.5, r, 108 if drop else 100)
                    self.add("808", section, b, 2.75, 0.9, r, 84)
                else:
                    self.add("808", section, b, 0.0, 1.5, r, 104 if drop else 96)
                    self.add("808", section, b, 1.75, 0.6, r, 74)
                    self.add("808", section, b, 2.5, 0.8, r, 90)
                if nxt is not None and b % 2 == 1:                                      # the last note slides into the next root
                    self.add("808", section, b, 3.5, 0.5, r + (nxt - r if abs(nxt - r) <= 5 else 0), 78)
                if section == "drop_2":                                                 # the bass joins the 808 in the last drop
                    r12 = r + 12
                    self.add("bass", section, b, 0.0, 1.5, r12, 82)
                    self.add("bass", section, b, 2.5, 0.9, r12, 76)
                    self.add("bass", section, b, 3.25, 0.6, r12 + (7 if b % 2 == 0 else 5), 70)

    # ------------------------------------------------------------------ Rhodes, piano, strings
    def harmony(self):
        for section, n in SECTIONS:
            drop = section.startswith("drop")
            for b in range(n):
                voicing = CHORD[self.chord(section, b)][0]
                if section == "intro":
                    for n_, k in enumerate(voicing):
                        self.add("keys", section, b, n_ * 0.05, 3.95, k, 52 - n_ * 2 + (6 if b >= 2 else 0))
                    if b < 2:                                                           # the piano opens with an arpeggio up and back
                        for i, k in enumerate(voicing + voicing[-2::-1]):
                            self.add("piano", section, b, i * 0.5 if i < 8 else 3.5, 1.0, k + (12 if i % 2 else 0) if k + 12 < 80 else k, 48 + (6 if i == 0 else 0))
                    continue
                if section == "break":
                    for n_, k in enumerate(voicing):
                        self.add("keys", section, b, n_ * 0.05, 3.95, k, 58 - n_ * 2)
                        self.add("strings", section, b, 0.0, 3.95, k, 44)
                    self.add("piano", section, b, 1.0, 2.5, voicing[-1] + 12 if voicing[-1] + 12 < 80 else voicing[-1], 52)
                    continue
                if section == "outro":
                    for n_, k in enumerate(voicing):
                        self.add("keys", section, b, n_ * 0.06, 7.9 if b == 3 else 3.95, k, 56 - n_ * 2)
                        if b <= 2:
                            self.add("strings", section, b, 0.0, 3.95, k, 42 - 4 * b)
                    continue
                pattern = ((0.0, 1.6, 76), (1.75, 0.5, 56), (2.5, 1.4, 70), (3.5, 0.4, 50)) if drop else ((0.0, 2.3, 66), (2.75, 1.0, 54))
                for beat, dur, vel in pattern:
                    for n_, k in enumerate(voicing):
                        self.add("keys", section, b, beat + n_ * 0.03, dur, k, max(40, vel - n_ * 3))
                if drop or (section == "groove_2" and b >= 4):                          # the strings open up under the drop
                    for k in voicing:
                        self.add("strings", section, b, 0.0, 3.95, k, 54 if drop else 42)

    # ------------------------------------------------------------------ guitar and vibes: colour in the gaps
    def colour(self):
        for section, n in SECTIONS:
            drop = section.startswith("drop")
            for b in range(n):
                voicing = CHORD[self.chord(section, b)][0]
                top = voicing[-1] + (12 if voicing[-1] + 12 <= 80 else 0)
                if section == "intro" and b >= 2:
                    self.add("vibes", section, b, 1.0, 1.4, top, 54)
                elif section.startswith("groove") and b % 2 == 1:
                    self.add("vibes", section, b, 3.0, 1.9, top - 2, 50)
                elif section == "drop_1" and b % 4 >= 2:
                    self.add("vibes", section, b, 3.0, 1.5, top, 54)
                elif section == "drop_2" and b % 4 >= 2:                                # eighth-note arpeggios in the last half of each loop
                    for i in range(8):
                        k = voicing[(0, 2, 4 % len(voicing), 3, 1, 3, 2, 0)[i]] + 12
                        self.add("vibes", section, b, i * 0.5, 0.9, k if k <= 80 else k - 12, 46 + (6 if i % 4 == 0 else 0))
                elif section == "break" and b < 3:
                    self.add("vibes", section, b, 2.0, 1.9, top, 50)
                if (section == "groove_2" and b % 2 == 0) or (section == "drop_2" and b % 2 == 0) or (section == "outro" and b <= 1):
                    order = (0, 2, 3, 1, 4, 3, 2, 1)
                    chord = [k + 12 if k < 52 else k for k in voicing]
                    soft = -10 if drop else 0
                    for i, idx in enumerate(order):
                        self.add("guitar", section, b, i * 0.5, 1.1 if i % 2 == 0 else 0.6, chord[idx % len(chord)],
                                 62 + (8 if i % 4 == 0 else 0) - (4 if i == 7 else 0) + soft)

    def build(self):
        self.voice()
        self.drums()
        self.low_end()
        self.harmony()
        self.colour()
        for name in self.parts:
            self.parts[name].sort(key=lambda n: (n[0], n[2]))
        return self.parts


def chop_fit(song):
    """Every chop that is not a breath or a swell must be a tone of the chord under it. -> the ones that are not."""
    return [p for p in song.placed if p["note"] and NOTE_PC[p["note"]] not in CHORD_PCS[p["chord"]]]


def sheet(song):
    bar = song.bar
    return {
        "title": TITLE, "genre": "R&B", "bpm": BPM, "key": KEY, "bars": song.bars,
        "seconds": round(song.bars * 4 * 60.0 / BPM, 1),
        "sections": [{"name": name, "bars": n, "first_bar": bar[name] + 1, "start_s": round(bar[name] * 4 * 60.0 / BPM, 1),
                      "chords": PROGRESSION[name]} for name, n in SECTIONS],
        "parts": {name: {"midi_channel": CHANNELS[name] + 1, "part": PARTS[name][0], "patch": PARTS[name][1]} for name in CHANNELS},
        "chops": song.placed,
    }


def write(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    song = Song()
    parts = song.build()
    bad = chop_fit(song)
    if bad:
        raise SystemExit(f"{len(bad)} chops are not on a tone of their chord: {bad[:3]}")
    band = []
    sh = sheet(song)
    for name, notes in parts.items():
        write_midi(os.path.join(out_dir, f"{name}.mid"), notes, bpm=BPM)
        band += [(*n, CHANNELS[name]) for n in notes]
        print(f"wrote {name}.mid ({len(notes)} notes)")
    write_midi(os.path.join(out_dir, "band.mid"), band, bpm=BPM)
    path = os.path.join(out_dir, "song.json")
    if os.path.exists(path):                                                            # keep the part levels the render stored
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        for name, part in old.get("parts", {}).items():
            if "gain_db" in part and name in sh["parts"]:
                sh["parts"][name]["gain_db"] = part["gain_db"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sh, f, indent=1)
        f.write("\n")
    print(f"wrote band.mid ({len(band)} notes on {len(CHANNELS)} channels) and song.json: {song.bars} bars, {song.bars * 4 * 60.0 / BPM:.0f} s, {len(song.placed)} chops")


def render(song_dir, instrument, datasets, work, master_lufs=-14.0, preset="warm"):
    from sampler import loudness
    from sampler.engine import Engine, write_wav
    from sampler.instrument import Instrument
    from sampler.master import master
    from sampler.midi import notes_from_midi, read_midi

    sr = 44100
    inst = Instrument.load(instrument)
    engine = Engine(inst, datasets, sr=sr)
    notes = notes_from_midi(read_midi(os.path.join(song_dir, "band.mid")), pedal=False)
    with open(os.path.join(song_dir, "song.json"), encoding="utf-8") as f:
        sh = json.load(f)
    base = {p["patch"]: p["gain_db"] for p in inst.parts}
    # the chop parts are not in the all-in-one's balanced parts: level each by playing it at 0 dB and measuring what comes out
    chop_gain = {}
    trial = [{"name": sh["parts"][n]["part"], "channel": sh["parts"][n]["midi_channel"] - 1, "patch": sh["parts"][n]["patch"], "gain_db": 0.0} for n in CHOP_PARTS]
    trial_stems = {}
    engine.render_parts(notes, tail_s=2.0, parts=trial, stems=trial_stems)
    for n in CHOP_PARTS:
        lufs = loudness.measure(trial_stems[sh["parts"][n]["part"]], sr)["lufs"]
        chop_gain[n] = round(max(-30.0, min(12.0, CHOP_TARGET_LUFS[n] - lufs)), 1)
    del trial_stems
    parts, report = [], {}
    for name, info in sh["parts"].items():
        gain = chop_gain[name] if name in CHOP_PARTS else round(base[info["patch"]] + TRIM_DB.get(name, 0.0), 1)
        info["gain_db"] = gain
        parts.append({"name": info["part"], "channel": info["midi_channel"] - 1, "patch": info["patch"], "gain_db": gain})
        report[info["part"]] = gain
    stems = {}
    audio, stats = engine.render_parts(notes, tail_s=3.0, parts=parts, stems=stems)
    os.makedirs(os.path.join(work, "stems"), exist_ok=True)
    for name, stem in stems.items():
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.lower())
        write_wav(os.path.join(work, "stems", f"{safe}.wav"), stem, sr, subtype="PCM_24")
    write_wav(os.path.join(work, "mix.wav"), audio, sr)
    mix = loudness.measure(audio, sr)
    mastered, rep = master(audio, sr, preset=preset, target_lufs=master_lufs, ceiling_db=-1.0)
    write_wav(os.path.join(work, "master.wav"), mastered, sr)
    with open(os.path.join(song_dir, "song.json"), "w", encoding="utf-8") as f:        # the chop part levels are stored with the song
        json.dump(sh, f, indent=1)
        f.write("\n")
    print(json.dumps({"gains_db": report, "mix": {k: round(float(v), 2) for k, v in mix.items() if isinstance(v, (int, float))},
                      "master": rep, "seconds": round(audio.shape[0] / sr, 1)}, indent=1, default=float))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--out-dir", required=True)
    r = sub.add_parser("render")
    r.add_argument("--song-dir", required=True)
    r.add_argument("--instrument", required=True)
    r.add_argument("--datasets", default="datasets")
    r.add_argument("--work", required=True)
    r.add_argument("--preset", default="warm")
    a = ap.parse_args()
    if a.cmd == "write":
        write(a.out_dir)
    else:
        render(a.song_dir, a.instrument, a.datasets, a.work, preset=a.preset)


if __name__ == "__main__":
    main()
