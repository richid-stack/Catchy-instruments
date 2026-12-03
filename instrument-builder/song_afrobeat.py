#!/usr/bin/env python3
"""Write a full Afrobeat song, "Golden Hour Accra" (working title), as MIDI: 104 bpm in C major, 56 bars (2:09).

    python3 -I instrument-builder/song_afrobeat.py --out-dir generated-instruments/afrobeat/songs/golden-hour-accra

Writes one MIDI file per part, band.mid (every part on its own MIDI channel, drums on 10) and song.json, the song sheet.

Form:  intro 4 | verse A 8 | pre 4 | hook 8 | verse B 8 (the last four bars are its pre) | hook 8 | breakdown 4 | hook 8 | outro 4

The drums are real Afrobeats grooves (read from the Surge drum stems, as in demo_afrobeats.py): DELULU is the spine of the verses and
hooks, PAULA (104 bpm, the song's own tempo) takes over in verse B, EMPTY gives the hats, YGANA the congas and DAME a second snare line.
The bass follows that kick (beat 1, the "and" of 2, beat 3). The rest is what makes it a song and not a loop:

- the verses use I-V-vi-IV, the hook moves to vi-IV-I-V (and ends on I the second time round), and a ii-iii-IV-V climb leads into each hook;
- the hook melody is a two-bar idea answered with a small change, over long notes on chord tones, with rests on beat 1;
- parts come and go: guitar and shaker open it, the beat and bass arrive in verse A, the strings in the pre, the horns in the second
  hook, the flute and a doubled marimba in the last one, and the drums drop out for the breakdown;
- the marimba plays a 3+3+2 figure that sits between the notes of the guitar's own 3+3+2 riff, so the two interlock;
- every section ends with a fill or a rising line, and velocities follow each section's level with a small deterministic wobble.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))
sys.path.insert(0, HERE)

from sampler.midi import write_midi  # noqa: E402
from afrobeats_grooves import GROOVES  # noqa: E402
from grooves import groove_hits, lcg  # noqa: E402

BPM = 104.0
KEY = "C major"
SW = 0.03                                          # off-beat sixteenths land this much (beats) late
SECTIONS = [("intro", 4), ("verse_a", 8), ("pre", 4), ("hook_1", 8), ("verse_b", 8), ("hook_2", 8), ("breakdown", 4), ("hook_3", 8), ("outro", 4)]

# chord: voicing for Rhodes and strings, bass root, the six-note guitar motif, a horn stab, four marimba tones
CHORD = {
    "C": dict(v=[48, 55, 59, 62, 64], r=36, m=[64, 67, 72, 67, 64, 69], h=[67, 72, 76], mar=[67, 72, 76, 79], run=[72, 74, 76]),
    "G": dict(v=[43, 55, 59, 62, 69], r=31, m=[62, 67, 71, 67, 62, 64], h=[67, 71, 74], mar=[67, 71, 74, 79], run=[71, 74, 76]),
    "Am": dict(v=[45, 52, 55, 60, 64], r=33, m=[64, 69, 72, 69, 64, 67], h=[69, 72, 76], mar=[69, 72, 76, 81], run=[72, 76, 79]),
    "F": dict(v=[41, 53, 57, 60, 64], r=29, m=[60, 65, 69, 65, 60, 62], h=[69, 72, 77], mar=[69, 72, 77, 81], run=[72, 74, 77]),
    "Dm7": dict(v=[50, 53, 57, 60, 64], r=38, m=[62, 65, 69, 65, 62, 64], h=[65, 69, 72], mar=[69, 74, 77, 81], run=[72, 74, 77]),
    "Em7": dict(v=[52, 55, 59, 62, 67], r=40, m=[59, 64, 67, 64, 59, 62], h=[67, 71, 74], mar=[67, 71, 74, 79], run=[71, 74, 79]),
}
VERSE = ["C", "G", "Am", "F"]
PRE = ["Dm7", "Em7", "F", "G"]
HOOK = ["Am", "F", "C", "G", "Am", "F", "G", "C"]
PROGRESSION = {"intro": VERSE, "verse_a": VERSE * 2, "pre": PRE, "hook_1": HOOK, "verse_b": VERSE + PRE, "hook_2": HOOK,
               "breakdown": ["F", "Em7", "Dm7", "G"], "hook_3": HOOK, "outro": ["C", "G", "Am", "C"]}
LEVEL = {"intro": 0.8, "verse_a": 0.92, "pre": 0.97, "hook_1": 1.0, "verse_b": 0.94, "hook_2": 1.04, "breakdown": 0.84, "hook_3": 1.08, "outro": 0.8}

CHANNELS = {"bass": 0, "guitar": 1, "keys": 2, "hook": 3, "lick": 4, "melody": 5, "strings": 6, "marimba": 7, "flute": 8, "drums": 9,
            "piano": 10, "horns": 11}
PARTS = {   # part: (all-in-one part name, patch)
    "drums": ("Drums", "drums.kit"), "bass": ("Bass", "bass.finger_sub"), "guitar": ("Guitar", "guitar-loops.afro_mutes"),
    "keys": ("Keys", "rhodes.dream"), "hook": ("Hook", "piano.pianet"), "lick": ("Lick", "guitar-loops.afro_licks"),
    "melody": ("Melody", "guitar-loops.burna_melody"), "strings": ("Strings", "strings.pad_warm"),
    "marimba": ("Marimba", "mallets.highlife"), "flute": ("Flute", "softwinds.dream"), "piano": ("Piano", "softkeys.bounce"),
    "horns": ("Horns", "horns.section"),
}

# palm-muted riff: six notes on a 3+3+2 grid, a second rhythm every other bar (as in demo_afrobeats.py)
RHYTHM_A = [0, 3, 6, 8, 10, 14]
RHYTHM_B = [0, 3, 6, 10, 11, 14]
ACCENT = [100, 70, 88, 72, 84, 66]
MARIMBA_FIGURE = [(0.5, 0, 74), (1.0, 1, 66), (1.75, 2, 72), (2.5, 1, 66), (3.0, 3, 70), (3.75, 2, 64)]    # (beat, pool index, velocity)
HORN_HITS = [(0.0, 0.35, 100), (1.5, 0.35, 90), (2.0, 0.6, 96), (3.0, 0.35, 88)]

# hook melody over Am F C G (statement A) and Am F G C (statement B, lifted and resolving to C): (beat, length, key)
HOOK_A = [[(0.5, 0.5, 72), (1.0, 0.5, 76), (1.5, 1.0, 79), (2.5, 0.5, 76), (3.0, 1.0, 74)],
          [(0.5, 0.5, 72), (1.0, 0.5, 76), (1.5, 1.0, 77), (2.5, 0.5, 76), (3.0, 1.0, 72)],
          [(0.5, 0.5, 76), (1.0, 0.5, 79), (1.5, 1.0, 81), (2.5, 0.5, 79), (3.0, 0.5, 76), (3.5, 0.5, 79)],
          [(0.5, 0.5, 79), (1.0, 0.5, 76), (1.5, 1.5, 74), (3.0, 1.0, 71)]]
HOOK_B = [HOOK_A[0], HOOK_A[1],
          [(0.5, 0.5, 79), (1.0, 0.5, 81), (1.5, 1.0, 83), (2.5, 0.5, 81), (3.0, 1.0, 79)],
          [(0.5, 1.5, 79), (2.0, 2.0, 76)]]
# verse B line (the singing guitar, in the voice's place) over C G Am F Dm7 Em7 F G, the last bars climbing into the hook
VERSE_LINE = [[(0.5, 0.5, 67), (1.0, 1.0, 69), (2.0, 1.5, 72)],
              [(1.0, 1.0, 71), (2.0, 2.0, 67)],
              [(0.5, 0.5, 69), (1.0, 1.0, 72), (2.0, 0.5, 71), (2.5, 1.5, 69)],
              [(1.0, 1.5, 65), (2.5, 1.5, 67)],
              [(0.5, 1.5, 69), (2.0, 2.0, 72)],
              [(0.5, 1.5, 71), (2.0, 2.0, 74)],
              [(0.5, 1.0, 72), (1.5, 0.5, 74), (2.0, 2.0, 77)],
              [(1.0, 0.5, 71), (1.5, 0.5, 74), (2.0, 0.5, 76), (2.5, 0.5, 77), (3.0, 1.0, 74)]]
# the flute answers in the odd bars of verse A (G F G F)
FLUTE_ANSWER = {1: [(1.5, 0.5, 79), (2.0, 0.5, 81), (2.5, 1.5, 83)],
                3: [(1.5, 0.5, 77), (2.0, 0.5, 81), (2.5, 0.5, 79), (3.0, 1.0, 77)],
                5: [(1.5, 0.5, 81), (2.0, 0.5, 79), (2.5, 1.5, 74)],
                7: [(1.5, 0.5, 77), (2.0, 0.5, 79), (2.5, 0.5, 81), (3.0, 1.0, 84)]}
# breakdown over F Em7 Dm7 G: long notes, then a rising run into the last hook
BREAK_LINE = [[(0.5, 3.0, 81)], [(0.5, 3.0, 79)], [(0.5, 2.0, 77), (2.5, 1.5, 74)],
              [(1.0, 0.5, 76), (1.5, 0.5, 79), (2.0, 0.5, 83), (2.5, 0.5, 81), (3.0, 1.0, 86)]]
LICKS = [[(2.0, 0.5, 76), (2.5, 0.5, 74), (3.0, 1.0, 72)],
         [(1.5, 0.5, 74), (2.0, 0.5, 76), (2.5, 0.5, 79), (3.0, 1.0, 76)],
         [(2.0, 0.5, 72), (2.5, 0.5, 74), (3.0, 0.5, 76), (3.5, 0.5, 74)],
         [(1.5, 0.5, 79), (2.0, 1.0, 76), (3.0, 0.5, 74), (3.5, 0.5, 72)]]


class Song:
    def __init__(self, seed=7):
        self.rnd = lcg(seed)
        self.bar = {}                                  # section -> first bar
        pos = 0
        for name, n in SECTIONS:
            self.bar[name] = pos
            pos += n
        self.bars = pos
        self.parts = {name: [] for name in CHANNELS}

    # ------------------------------------------------------------------ helpers
    def wobble(self, spread):
        return (next(self.rnd) - 0.5) * spread

    def add(self, part, section, bar_in, beat, dur, key, vel, early=0.0, spread=8):
        v = int(round(vel * LEVEL[section] + self.wobble(spread)))
        start = (self.bar[section] + bar_in) * 4.0 + beat + self.wobble(0.014)
        self.parts[part].append((round(max(0.0, start + early), 4), dur, int(key), max(24, min(120, v))))

    def chord(self, section, bar_in):
        return CHORD[PROGRESSION[section][bar_in]]

    def groove(self, name, roles, section, bar_in, bars, dur=0.12):
        """Real groove hits for some roles, scaled to the section's level."""
        for t, d, key, vel in groove_hits(self.rnd, GROOVES[name], roles, self.bar[section] + bar_in, bars, dur=dur, jitter=0.006):
            self.parts["drums"].append((round(t, 4), d, key, max(1, min(118, int(vel * LEVEL[section])))))

    def fill(self, section, bar_in, kind):
        """A fill in the last beat (or last two beats) of a bar."""
        def hit(beat, key, vel, dur=0.2):
            self.parts["drums"].append((round((self.bar[section] + bar_in) * 4.0 + beat + self.wobble(0.008), 4), dur, key,
                                        max(1, min(118, int(vel * LEVEL[section])))))
        if kind == "snare":                            # sixteenths climbing
            for j, vel in enumerate((56, 70, 86, 104)):
                hit(3.0 + j * 0.25, 38, vel)
        elif kind == "long":                           # a two-beat roll that gets louder
            for j, vel in enumerate((44, 52, 60, 70, 80, 92, 104, 116)):
                hit(2.0 + j * 0.25, 38, vel)
        elif kind == "bongo":
            for j, key in enumerate((63, 64, 63)):
                hit(3.25 + j * 0.25, key, 66 + j * 6)

    # ------------------------------------------------------------------ drums
    def drums(self):
        g = self.groove
        spine = ("Kick", "Snare", "rim", "shaker", "Open hat", "tom")
        g("delulu", ("shaker", "rim", "tom"), "intro", 0, 4)
        g("delulu", spine, "verse_a", 0, 8)
        g("delulu", spine, "pre", 0, 4)
        g("empty", ("Closed Hat",), "pre", 0, 4)
        self.fill("pre", 3, "snare")
        for section in ("hook_1", "hook_2", "hook_3"):
            g("delulu", spine, section, 0, 8)
            g("empty", ("Closed Hat",), section, 0, 8)
            g("ygana", ("Perc 1", "Perc 2", "Perc 3"), section, 0, 8, 0.25)
        g("dame", ("Snare 2",), "hook_2", 4, 3)                              # a second snare line, the way DAME stacks them
        g("dame", ("Snare 2",), "hook_3", 4, 3)
        self.fill("hook_1", 7, "bongo")
        self.fill("hook_3", 7, "bongo")
        g("paula", ("Kick", "Snare", "Open Hat", "Perc 1", "Perc 2", "Perc 3"), "verse_b", 0, 8, 0.25)
        g("delulu", ("shaker",), "verse_b", 0, 8)
        g("empty", ("Closed Hat",), "verse_b", 0, 8)
        self.fill("verse_b", 7, "snare")
        self.fill("hook_2", 7, "bongo")
        g("ygana", ("Perc 1", "Perc 2", "Perc 3", "Rim"), "breakdown", 0, 4, 0.25)
        g("delulu", ("shaker", "tom"), "breakdown", 0, 4)
        self.fill("breakdown", 3, "long")
        g("delulu", ("shaker", "rim", "tom"), "outro", 0, 4)

    # ------------------------------------------------------------------ bass
    def bass(self):
        for section, n in SECTIONS:
            for b in range(n):
                if section in ("intro", "breakdown") and not (section == "breakdown" and b == 3):
                    continue
                c = self.chord(section, b)
                r = c["r"]
                if section == "outro":
                    if b == 3:
                        self.add("bass", section, b, 0.0, 7.0, r, 88)
                    continue
                nxt = CHORD[PROGRESSION[section][b + 1]]["r"] if b + 1 < n else None
                hook = section.startswith("hook")
                if section == "breakdown":                                   # the bass comes back for the last bar, on the kick's spots
                    self.add("bass", section, b, 0.0, 1.3, r, 96)
                    self.add("bass", section, b, 2.0, 0.9, r + 7, 90)
                    self.add("bass", section, b, 3.5, 0.4, CHORD["Am"]["r"] + 12, 84)
                    continue
                self.add("bass", section, b, 0.0, 1.3, r, 100)
                self.add("bass", section, b, 1.5, 0.4, r + 12, 80)
                self.add("bass", section, b, 2.0, 1.2, r + 7, 90)
                if hook and b % 2 == 0:
                    self.add("bass", section, b, 3.25, 0.4, r + 12, 72)
                if nxt is not None and b % 2 == 1:
                    self.add("bass", section, b, 3.5, 0.4, nxt + 12, 74)

    # ------------------------------------------------------------------ guitars
    def guitar(self):
        for section, n in SECTIONS:
            for b in range(n):
                c = self.chord(section, b)
                grid = RHYTHM_A if b % 2 == 0 else RHYTHM_B
                last = section == "outro" and b == 3
                if last:
                    continue
                for i, step in enumerate(grid):
                    beat = step * 0.25 + (SW if step % 2 else 0.0)
                    self.add("guitar", section, b, beat, 0.12, c["m"][i], ACCENT[i], spread=10)
                    if step == 10 and b % 2 == 1:                            # a dyad on the "and" of 3
                        self.add("guitar", section, b, beat + 0.01, 0.12, c["m"][i] + 5, 74)
                if b % 4 == 3 and section not in ("intro", "outro"):          # a little run into the next chord
                    for j, key in enumerate(c["run"]):
                        self.add("guitar", section, b, 3.5 + j * 0.125, 0.12, key, 74 + j * 6)

    def licks(self):
        """Pentatonic answers in the even bars of verse A, taking turns with the flute's answers in the odd bars."""
        for b in range(2, 8, 2):
            for beat, dur, key in LICKS[(b // 2) % 4]:
                self.add("lick", "verse_a", b, beat, dur, key, 78, spread=10)

    # ------------------------------------------------------------------ keys, strings, piano
    def harmony(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                c = self.chord(section, b)
                v = c["v"]
                if section == "outro" and b == 3:
                    for i, k in enumerate([k for k in v if k >= 45]):
                        self.add("keys", section, b, i * 0.06, 8.0, k, 60 - i * 2)
                        self.add("strings", section, b, 0.0, 8.0, k + (12 if k + 12 <= 84 else 0), 46)
                    self.add("marimba", section, b, 0.5, 5.0, 84, 52)             # one soft bell-like note rings out
                    continue
                kv = [k for k in v if k >= 45]                                  # the bass has the notes below
                if not (section == "intro" and b < 2):                          # the Rhodes holds each chord from the third bar
                    for i, k in enumerate(kv):
                        self.add("keys", section, b, i * 0.04, 3.9, k, 54 - i * 2, spread=6)
                    if hook and b % 2 == 1:
                        for i, k in enumerate(kv[1:]):
                            self.add("keys", section, b, 2.5 + i * 0.04, 1.3, k, 46)
                if section in ("pre", "breakdown") or hook or (section == "verse_b" and b >= 4):
                    for i, k in enumerate(v[1:] if v[0] < 45 else v):
                        self.add("strings", section, b, 0.0, 3.95, k + 0, 56 if hook else 50, spread=5)
                if section == "verse_a" and b >= 4 or section in ("verse_b", "pre") or hook:      # the offbeat chops
                    top = v[1:]
                    for beat, vel in ((0.5, 66), (1.5, 58), (2.5, 64), (3.5, 58 if b % 2 else 52)):
                        for k in top:
                            self.add("piano", section, b, beat, 0.35, k + (12 if k < 52 else 0), vel, spread=6)

    # ------------------------------------------------------------------ melodies
    def melody(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                if hook:
                    line = (HOOK_A if b < 4 else HOOK_B)[b % 4]
                    for beat, dur, key in line:
                        self.add("hook", section, b, beat, dur * 0.97, key, 74)
                        self.add("melody", section, b, beat, dur * 0.97, key - 12, 70)       # the singing guitar an octave below
                        if section == "hook_3":
                            self.add("flute", section, b, beat, dur * 0.97, key, 72)
                        if section == "hook_2" and b >= 4:
                            self.add("flute", section, b, beat, dur * 0.97, key, 66)
                elif section == "verse_a":
                    for beat, dur, key in FLUTE_ANSWER.get(b, []):
                        self.add("flute", section, b, beat, dur * 0.97, key, 70)
                elif section == "verse_b":
                    for beat, dur, key in VERSE_LINE[b]:
                        self.add("melody", section, b, beat, dur * 0.97, key, 80)
                    if b == 7:                                                    # the pianet leads the last bar into the hook
                        for j, key in enumerate((71, 74, 79, 83)):
                            self.add("hook", section, b, 2.0 + j * 0.5, 0.45, key, 66 + j * 4)
                elif section == "pre" and b == 3:
                    for j, key in enumerate((71, 74, 79, 83)):
                        self.add("hook", section, b, 2.0 + j * 0.5, 0.45, key, 66 + j * 4)
                elif section == "breakdown":
                    for beat, dur, key in BREAK_LINE[b]:
                        self.add("flute", section, b, beat, dur * 0.97, key, 72)
                elif section == "outro" and b == 0:
                    for beat, dur, key in ((0.5, 1.0, 76), (1.5, 0.5, 72), (2.0, 1.9, 67)):
                        self.add("flute", section, b, beat, dur, key, 62)

    def marimba_and_horns(self):
        for section in ("verse_b", "hook_2", "hook_3"):
            for b in range(dict(SECTIONS)[section]):
                c = self.chord(section, b)
                if section == "verse_b" and b < 2:
                    continue                                                      # the marimba waits two bars
                for beat, idx, vel in MARIMBA_FIGURE:
                    self.add("marimba", section, b, beat, 0.4, c["mar"][idx], vel)
                if section in ("hook_2", "hook_3"):
                    hits = HORN_HITS + ([(3.5, 0.25, 84)] if (section == "hook_3" and b % 2 == 1) else [])
                    for beat, dur, vel in hits:
                        for k in c["h"]:
                            self.add("horns", section, b, beat, dur, k, vel, spread=6)

    def build(self):
        self.drums()
        self.bass()
        self.guitar()
        self.licks()
        self.harmony()
        self.melody()
        self.marimba_and_horns()
        for name in self.parts:
            self.parts[name].sort(key=lambda n: (n[0], n[2]))
        return self.parts


def sheet(song):
    bar = song.bar
    spb = 4 * 60.0 / BPM
    return {
        "title": "Golden Hour Accra (working title)", "genre": "Afrobeat", "bpm": BPM, "key": KEY, "bars": song.bars,
        "seconds": round(song.bars * spb, 1),
        "sections": [{"name": name, "bars": n, "first_bar": bar[name] + 1, "start_s": round(bar[name] * spb, 1),
                      "chords": PROGRESSION[name]} for name, n in SECTIONS],
        "parts": {name: {"midi_channel": CHANNELS[name] + 1, "part": PARTS[name][0], "patch": PARTS[name][1]} for name in CHANNELS},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    song = Song()
    parts = song.build()
    band = []
    for name, notes in parts.items():
        write_midi(os.path.join(args.out_dir, f"{name}.mid"), notes, bpm=BPM)
        band += [(*n, CHANNELS[name]) for n in notes]
        print(f"wrote {name}.mid ({len(notes)} notes)")
    write_midi(os.path.join(args.out_dir, "band.mid"), band, bpm=BPM)
    with open(os.path.join(args.out_dir, "song.json"), "w", encoding="utf-8") as f:
        json.dump(sheet(song), f, indent=1)
        f.write("\n")
    print(f"wrote band.mid ({len(band)} notes on {len(CHANNELS)} channels) and song.json: {song.bars} bars, {song.bars * 4 * 60.0 / BPM:.0f} s")


if __name__ == "__main__":
    main()
