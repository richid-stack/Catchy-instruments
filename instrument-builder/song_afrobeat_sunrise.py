#!/usr/bin/env python3
"""Write a second full Afrobeat song, "Highlife Sunrise" (working title), as MIDI: 104 bpm in E minor, 52 bars (2:00).

    python3 -I instrument-builder/song_afrobeat_sunrise.py --out-dir generated-instruments/afrobeat/songs/highlife-sunrise
    python3 -I instrument-builder/song_afrobeat_sunrise.py --check          # list notes that rub (minor seconds and ninths) and exit 1 if any

A new song, not a rework of Golden Hour Accra: a minor key, slow chords (two bars each in the verse), a different hook built on one
repeated rhythm, and a lighter band. The first song had twelve parts, many of them in the same register playing the same chords,
so this one has nine, each with a job:

- drums: the real DAME groove in the verses (a loose kick and one snare), YGANA in the hooks, EMPTY's hats, both from the Surge stems;
- bass: not written by hand but read off the kick of the groove under it, so every bass note lands on a kick;
- guitar: the palm-muted 3+3+2 riff, the one constant; Rhodes: long chords; strings: a pad that only the hooks, the second verse and the
  breakdown use; horns: only the last hook, on the kick's places;
- lead: the Sunny Pan carries the hook (with the flute in the later hooks), the Burna Boy guitar sings the first verse and the pan sings
  the second; the flute has the breakdown;
- every melody note is in E minor, long notes and phrase ends are chord tones, and find_clashes() checks that no two parts sound a
  minor second or ninth against each other.

Form:  intro 4 (the hook teased) | verse A 8 | hook 8 | verse B 8 | hook 8 | breakdown 4 | hook 8 | outro 4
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
KEY = "E minor"
SW = 0.03                                          # off-beat sixteenths land this much (beats) late
SECTIONS = [("intro", 4), ("verse_a", 8), ("hook_1", 8), ("verse_b", 8), ("hook_2", 8), ("breakdown", 4), ("hook_3", 8), ("outro", 4)]

# chord: voicing for Rhodes and strings, bass root, the guitar's six-note motif, a horn stab
CHORD = {
    "Em7": dict(v=[52, 55, 59, 62, 67], r=28, m=[59, 62, 67, 62, 59, 64], h=[67, 71, 76]),
    "Am7": dict(v=[57, 60, 64, 67], r=33, m=[57, 60, 64, 60, 57, 55], h=[69, 72, 76]),
    "C": dict(v=[55, 60, 64, 67], r=36, m=[60, 64, 67, 64, 60, 55], h=[67, 72, 76]),
    "D": dict(v=[57, 62, 66, 69], r=38, m=[62, 66, 69, 66, 62, 57], h=[69, 74, 78]),
    "G": dict(v=[55, 59, 62, 67], r=31, m=[62, 67, 71, 67, 62, 59], h=[67, 71, 74]),
    "Bm7": dict(v=[59, 62, 66, 69], r=35, m=[59, 62, 66, 62, 59, 57], h=[66, 69, 74]),
}
VERSE = ["Em7", "Em7", "Am7", "Am7", "C", "C", "D", "D"]
HOOK = ["C", "D", "Em7", "G", "C", "D", "Bm7", "Em7"]
PROGRESSION = {"intro": ["C", "D", "Em7", "Em7"], "verse_a": VERSE, "hook_1": HOOK, "verse_b": VERSE, "hook_2": HOOK,
               "breakdown": ["Am7", "Bm7", "C", "D"], "hook_3": HOOK, "outro": ["Em7", "Am7", "Em7", "Em7"]}
LEVEL = {"intro": 0.78, "verse_a": 0.9, "hook_1": 1.0, "verse_b": 0.92, "hook_2": 1.04, "breakdown": 0.82, "hook_3": 1.1, "outro": 0.78}
# which real groove's kick the bass follows in each section
KICK_FROM = {"verse_a": "dame", "verse_b": "dame", "hook_1": "ygana", "hook_2": "ygana", "hook_3": "ygana"}

CHANNELS = {"bass": 0, "guitar": 1, "keys": 2, "melody": 5, "strings": 6, "flute": 8, "drums": 9, "horns": 11, "pan": 12}
PARTS = {   # part: (all-in-one part name, patch)
    "drums": ("Drums", "drums.kit"), "bass": ("Bass", "bass.finger_sub"), "guitar": ("Guitar", "guitar-loops.afro_mutes"),
    "keys": ("Keys", "rhodes.dream"), "melody": ("Melody", "guitar-loops.burna_melody"), "strings": ("Strings", "strings.pad_warm"),
    "flute": ("Flute", "softwinds.dream"), "horns": ("Horns", "horns.section"), "pan": ("Pan", "mallets.sun_pan"),
}
LEADS = ("melody", "pan", "flute")

RHYTHM_A = [0, 3, 6, 8, 10, 14]                    # the palm-muted riff's 3+3+2 grid, and the second rhythm every other bar
RHYTHM_B = [0, 3, 6, 10, 11, 14]
ACCENT = [100, 70, 88, 72, 84, 66]

# the hook is a two-bar idea (E G E then a long note, a step up, then the answer), over C D Em7 G and C D Bm7 Em7: (beat, length, key)
HOOK_A = [[(0.5, 0.75, 76), (1.25, 0.75, 79), (2.0, 0.5, 76), (2.5, 1.5, 72)],
          [(0.5, 0.75, 74), (1.25, 0.75, 78), (2.0, 0.5, 74), (2.5, 1.5, 69)],
          [(0.5, 0.75, 71), (1.25, 0.75, 74), (2.0, 0.5, 76), (2.5, 1.0, 79), (3.5, 0.5, 76)],
          [(0.5, 0.75, 79), (1.25, 0.75, 74), (2.0, 2.0, 71)]]
HOOK_B = [[(0.5, 0.75, 79), (1.25, 0.75, 83), (2.0, 0.5, 79), (2.5, 1.5, 76)],
          [(0.5, 0.75, 78), (1.25, 0.75, 81), (2.0, 0.5, 78), (2.5, 1.5, 74)],
          [(0.5, 0.75, 74), (1.25, 0.75, 78), (2.0, 0.5, 81), (2.5, 1.5, 78)],
          [(0.5, 1.5, 76), (2.0, 2.0, 71)]]
# the verse line, one chord per two bars (Em7 Am7 C D): sparse and speech-like, the last bars climbing into the hook
VERSE_LINE = [[(1.0, 0.5, 71), (1.5, 0.5, 74), (2.0, 1.0, 76), (3.25, 0.5, 74)],
              [(0.5, 0.5, 71), (1.0, 1.5, 67), (3.0, 1.0, 64)],
              [(1.0, 0.5, 72), (1.5, 0.5, 76), (2.0, 1.0, 76), (3.0, 1.0, 72)],
              [(0.5, 0.5, 69), (1.0, 1.5, 72), (3.0, 1.0, 71)],
              [(1.0, 0.5, 67), (1.5, 0.5, 71), (2.0, 1.0, 74), (3.25, 0.5, 72)],
              [(0.5, 0.5, 72), (1.0, 1.5, 76), (3.0, 1.0, 74)],
              [(1.0, 0.5, 69), (1.5, 0.5, 74), (2.0, 1.0, 78), (3.0, 1.0, 76)],
              [(1.0, 0.5, 69), (1.5, 0.5, 71), (2.0, 0.5, 74), (2.5, 0.5, 76), (3.0, 1.0, 78)]]
# breakdown over Am7 Bm7 C D: long notes, then a rising run into the last hook
BREAK_LINE = [[(0.5, 3.0, 76)], [(0.5, 3.0, 78)], [(0.5, 2.0, 79), (2.5, 1.5, 76)],
              [(1.0, 0.5, 74), (1.5, 0.5, 78), (2.0, 0.5, 81), (2.5, 0.5, 83), (3.0, 1.0, 86)]]
HORN_HITS = [(0.0, 0.4, 100), (2.0, 0.4, 94), (2.5, 0.7, 98)]       # the places of YGANA's kick


class Song:
    def __init__(self, seed=11):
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

    def add(self, part, section, bar_in, beat, dur, key, vel, spread=8):
        v = int(round(vel * LEVEL[section] + self.wobble(spread)))
        start = (self.bar[section] + bar_in) * 4.0 + beat + self.wobble(0.014)
        self.parts[part].append((round(max(0.0, start), 4), dur, int(key), max(24, min(120, v))))

    def chord(self, section, bar_in):
        return CHORD[PROGRESSION[section][bar_in]]

    def groove(self, name, roles, section, bar_in, bars, dur=0.12):
        """Real groove hits for some roles, scaled to the section's level."""
        for t, d, key, vel in groove_hits(self.rnd, GROOVES[name], roles, self.bar[section] + bar_in, bars, dur=dur, jitter=0.006):
            self.parts["drums"].append((round(t, 4), d, key, max(1, min(118, int(vel * LEVEL[section])))))

    def fill(self, section, bar_in, kind):
        def hit(beat, key, vel, dur=0.2):
            self.parts["drums"].append((round((self.bar[section] + bar_in) * 4.0 + beat + self.wobble(0.008), 4), dur, key,
                                        max(1, min(118, int(vel * LEVEL[section])))))
        if kind == "snare":
            for j, vel in enumerate((56, 70, 86, 104)):
                hit(3.0 + j * 0.25, 38, vel)
        elif kind == "long":
            for j, vel in enumerate((44, 52, 60, 70, 80, 92, 104, 116)):
                hit(2.0 + j * 0.25, 38, vel)
        elif kind == "bongo":
            for j, key in enumerate((63, 64, 63)):
                hit(3.25 + j * 0.25, key, 66 + j * 6)

    # ------------------------------------------------------------------ drums
    def drums(self):
        g = self.groove
        g("dame", ("Shaker", "Perc 1"), "intro", 0, 4)
        g("dame", ("Kick", "Snare 1", "Snare 2", "Perc 1", "Perc 2", "Shaker"), "verse_a", 0, 8)
        self.fill("verse_a", 7, "snare")
        for section in ("hook_1", "hook_2", "hook_3"):
            g("ygana", ("Kick", "Snare", "Rim", "Perc 1", "Perc 2", "Perc 3"), section, 0, 8, 0.25)
            g("empty", ("Closed Hat",), section, 0, 8)
        g("dame", ("Shaker",), "hook_3", 0, 8)
        self.fill("hook_1", 7, "bongo")
        self.fill("hook_2", 7, "snare")
        g("dame", ("Kick", "Snare 1", "Snare 2", "Perc 1", "Perc 2", "Shaker"), "verse_b", 0, 8)
        g("empty", ("Closed Hat",), "verse_b", 0, 8)
        g("ygana", ("Perc 1", "Perc 3"), "verse_b", 0, 8, 0.25)
        self.fill("verse_b", 7, "snare")
        g("ygana", ("Perc 1", "Perc 2", "Perc 3", "Rim"), "breakdown", 0, 4, 0.25)
        g("dame", ("Shaker",), "breakdown", 0, 4)
        self.fill("breakdown", 3, "long")
        self.fill("hook_3", 7, "bongo")
        g("dame", ("Shaker", "Perc 1"), "outro", 0, 4)

    # ------------------------------------------------------------------ bass: read off the kick of the groove under it
    def kick_steps(self, section, bar_in):
        row = GROOVES[KICK_FROM[section]]["roles"]["Kick"]["rows"][bar_in % 4]
        return [(step, int(ch)) for step, ch in enumerate(row) if ch != "."]

    def bass(self):
        for section, n in SECTIONS:
            for b in range(n):
                c = self.chord(section, b)
                r = c["r"]
                if section == "outro":
                    if b == 3:
                        self.add("bass", section, b, 0.0, 7.0, r, 88)
                    continue
                if section == "breakdown":
                    if b == 3:                                                    # back for the last bar, on the next hook's first kick
                        self.add("bass", section, b, 0.0, 1.4, r, 94)
                        self.add("bass", section, b, 2.0, 1.4, r + 7, 90)
                    continue
                if section not in KICK_FROM:
                    continue
                kicks = self.kick_steps(section, b)
                for i, (step, ch) in enumerate(kicks):
                    beat = step / 4.0
                    nxt = kicks[i + 1][0] / 4.0 if i + 1 < len(kicks) else 4.0
                    key = r if (i == 0 or step % 4 == 0) else (r + 12 if i % 2 else r + 7)
                    self.add("bass", section, b, beat, max(0.2, min(nxt - beat, 1.5) - 0.1), key, 66 + ch * 3)

    # ------------------------------------------------------------------ guitar, keys, strings
    def guitar(self):
        for section, n in SECTIONS:
            for b in range(n):
                if section == "outro" and b == 3:
                    continue
                c = self.chord(section, b)
                grid = RHYTHM_A if b % 2 == 0 else RHYTHM_B
                for i, step in enumerate(grid):
                    beat = step * 0.25 + (SW if step % 2 else 0.0)
                    self.add("guitar", section, b, beat, 0.12, c["m"][i], ACCENT[i], spread=10)

    def harmony(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                v = self.chord(section, b)["v"]
                if section == "outro" and b == 3:
                    for i, k in enumerate(v):
                        self.add("keys", section, b, i * 0.06, 8.0, k, 60 - i * 2)
                        self.add("strings", section, b, 0.0, 8.0, k, 46)
                    self.add("pan", section, b, 0.5, 6.0, 76, 56)               # one soft note rings out
                    continue
                if not (section == "intro" and b < 2):                          # the Rhodes holds each chord from the third bar
                    for i, k in enumerate(v):
                        self.add("keys", section, b, i * 0.04, 3.9, k, 54 - i * 2, spread=6)
                    if hook and b % 2 == 1:
                        for i, k in enumerate(v[1:]):
                            self.add("keys", section, b, 2.5 + i * 0.04, 1.3, k, 44)
                if hook or section == "breakdown" or (section == "verse_b" and b >= 4):
                    for k in v:
                        self.add("strings", section, b, 0.0, 3.95, k, 56 if hook else 50, spread=5)

    # ------------------------------------------------------------------ the lead voices
    def melody(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                if hook:
                    line = (HOOK_A if b < 4 else HOOK_B)[b % 4]
                    for beat, dur, key in line:
                        self.add("pan", section, b, beat, dur * 0.95, key, 78)
                        if section != "hook_1":
                            self.add("flute", section, b, beat, dur * 0.97, key, 56 if section == "hook_2" else 62)
                            self.add("melody", section, b, beat, dur * 0.97, key - 12, 58 if section == "hook_2" else 64)
                elif section == "intro" and b >= 1:                              # the hook teased: its first three bars, the pan alone
                    line = HOOK_A[b - 1]
                    for beat, dur, key in line:
                        self.add("pan", section, b, beat, dur * 0.95, key, 72)
                elif section == "verse_a":
                    for beat, dur, key in VERSE_LINE[b]:
                        self.add("melody", section, b, beat, dur * 0.97, key, 92)
                elif section == "verse_b":
                    for beat, dur, key in VERSE_LINE[b]:
                        self.add("pan", section, b, beat, dur * 0.95, key, 74)
                elif section == "breakdown":
                    for beat, dur, key in BREAK_LINE[b]:
                        self.add("flute", section, b, beat, dur * 0.97, key, 74)
                elif section == "outro" and b == 0:
                    for beat, dur, key in ((0.5, 1.0, 76), (1.5, 0.5, 74), (2.0, 1.9, 67)):
                        self.add("flute", section, b, beat, dur, key, 62)

    def horns(self):
        for b in range(8):
            c = self.chord("hook_3", b)
            for beat, dur, vel in HORN_HITS:
                for k in c["h"]:
                    self.add("horns", "hook_3", b, beat, dur, k, vel, spread=6)

    def build(self):
        self.drums()
        self.bass()
        self.guitar()
        self.harmony()
        self.melody()
        self.horns()
        for name in self.parts:
            self.parts[name].sort(key=lambda n: (n[0], n[2]))
        return self.parts


def find_clashes(parts, min_overlap=0.25, guitar_overlap=0.1):
    """Notes of two different parts that sound together a minor second or a minor ninth apart: [(time, part a, key a, part b, key b)]."""
    pitched = [p for p in parts if p != "drums"]
    out = []
    for i, pa in enumerate(pitched):
        for pb in pitched[i + 1:]:
            need = guitar_overlap if "guitar" in (pa, pb) else min_overlap
            for ta, da, ka, _ in parts[pa]:
                for tb, db, kb, _ in parts[pb]:
                    if tb >= ta + da:
                        if tb > ta + 64:
                            break
                        continue
                    overlap = min(ta + da, tb + db) - max(ta, tb)
                    if overlap >= need and abs(ka - kb) in (1, 13):
                        out.append((round(max(ta, tb), 2), pa, ka, pb, kb))
    return sorted(out)


def sheet(song):
    bar = song.bar
    spb = 4 * 60.0 / BPM
    return {
        "title": "Highlife Sunrise (working title)", "genre": "Afrobeat", "bpm": BPM, "key": KEY, "bars": song.bars,
        "seconds": round(song.bars * spb, 1),
        "sections": [{"name": name, "bars": n, "first_bar": bar[name] + 1, "start_s": round(bar[name] * spb, 1),
                      "chords": PROGRESSION[name]} for name, n in SECTIONS],
        "parts": {name: {"midi_channel": CHANNELS[name] + 1, "part": PARTS[name][0], "patch": PARTS[name][1]} for name in CHANNELS},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir")
    ap.add_argument("--check", action="store_true", help="list notes that rub and exit 1 if there are any")
    args = ap.parse_args()
    song = Song()
    parts = song.build()
    if args.check:
        clashes = find_clashes(parts)
        for t, pa, ka, pb, kb in clashes:
            print(f"bar {t / 4.0 + 1:6.2f}: {pa} {ka} against {pb} {kb}")
        print(f"{len(clashes)} rubbing pairs")
        sys.exit(1 if clashes else 0)
    if not args.out_dir:
        ap.error("--out-dir is needed")
    os.makedirs(args.out_dir, exist_ok=True)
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
