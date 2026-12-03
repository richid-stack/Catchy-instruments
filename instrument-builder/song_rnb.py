#!/usr/bin/env python3
"""Write a full R&B song, "Velvet Hours" (working title), as MIDI: 68 bpm in F minor, 40 bars (2:21).

    python3 -I instrument-builder/song_rnb.py --out-dir generated-instruments/rnb/songs/velvet-hours

Writes one MIDI file per part, band.mid (all parts on their own MIDI channels, drums on 10) and song.json, the song sheet
(tempo, key, sections in bars, chords, parts and the patch each part plays).

Form:  intro 4 | verse A 8 | hook 8 | verse B 4 | breakdown 4 | hook 8 | outro 4

What makes it a song and not a loop:
- the verse and the hook have different chords (the hook swaps the i-VI-III-VII loop for VI-VII-i-iv, then a turnaround
  through a C7 on the last bar that leads back to the verse or the next hook), and the breakdown uses a third set;
- the hook has a two-bar motif that is answered a bar later with a small change, and long notes land on chord tones;
- parts come and go: the piano opens alone, the drums arrive in the second half of the intro, the strings open the hook,
  the flute doubles the melody an octave up in the second hook, and the parts leave one by one in the outro;
- the bass and the 808 follow the kick, and every section ends with a fill or a rising line into the next;
- velocities follow each section's level and a small deterministic wobble keeps repeats from sounding stamped.
"""
import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 68.0
KEY = "F minor"
SECTIONS = [("intro", 4), ("verse_a", 8), ("hook_1", 8), ("verse_b", 4), ("breakdown", 4), ("hook_2", 8), ("outro", 4)]

# name: (Rhodes / piano / strings voicing, root for the 808 and bass)
CHORD = {
    "Fm9": ([53, 56, 60, 63, 67], 29),
    "Dbmaj9": ([49, 53, 56, 60, 63], 25),
    "Abmaj7": ([56, 60, 63, 67, 70], 32),
    "Ebmaj9": ([51, 55, 58, 62, 65], 27),
    "Bbm9": ([56, 58, 61, 65, 72], 34),
    "C7alt": ([52, 58, 63, 67], 36),
}
VERSE = ["Fm9", "Dbmaj9", "Abmaj7", "Ebmaj9"]
HOOK_A = ["Dbmaj9", "Ebmaj9", "Fm9", "Bbm9"]
HOOK_B = ["Dbmaj9", "Ebmaj9", "Fm9", "C7alt"]
BREAK = ["Bbm9", "Ebmaj9", "Abmaj7", "C7alt"]
OUTRO = ["Fm9", "Dbmaj9", "Abmaj7", "Fm9"]
PROGRESSION = {"intro": VERSE, "verse_a": VERSE * 2, "hook_1": HOOK_A + HOOK_B, "verse_b": VERSE,
               "breakdown": BREAK, "hook_2": HOOK_A + HOOK_B, "outro": OUTRO}
# how loud each section plays, as a factor on the written velocities
LEVEL = {"intro": 0.82, "verse_a": 0.92, "hook_1": 1.0, "verse_b": 0.96, "breakdown": 0.84, "hook_2": 1.06, "outro": 0.8}

CHANNELS = {"808": 0, "bass": 1, "keys": 2, "lead": 3, "guitar": 4, "vibes": 5, "strings": 6, "flute": 7, "drums": 9, "piano": 10}
PARTS = {   # part: (all-in-one part name, patch)
    "drums": ("Drums", "drums.kit"), "808": ("808", "808.flawless"), "bass": ("Bass", "bass.finger_slide"),
    "keys": ("Rhodes", "rhodes.dream"), "lead": ("Lead", "keys.pianet_dream"), "guitar": ("Guitar", "guitar.silk_clean"),
    "vibes": ("Vibes", "studio.vibes"), "strings": ("Strings", "strings.pad_warm"),
    "flute": ("Flute", "softwinds.dream"), "piano": ("Piano", "softkeys.dream"),
}

# hook melody, per bar of the four-bar phrase: (beat, length, key). The second statement lifts bar 3 and turns round on the C7.
HOOK_MELODY_A = [[(0.5, 1.0, 72), (1.5, 0.5, 70), (2.0, 1.75, 68)],
                 [(0.5, 1.0, 70), (1.5, 0.5, 67), (2.0, 1.75, 70)],
                 [(0.5, 1.5, 72), (2.0, 0.5, 75), (2.5, 1.5, 72)],
                 [(0.5, 1.0, 73), (1.5, 0.5, 72), (2.0, 1.9, 68)]]
HOOK_MELODY_B = [HOOK_MELODY_A[0], HOOK_MELODY_A[1],
                 [(0.5, 1.5, 72), (2.0, 0.5, 75), (2.5, 0.5, 77), (3.0, 1.0, 75)],
                 [(0.5, 1.0, 75), (1.5, 0.5, 72), (2.0, 1.9, 70)]]
# verse line (the voice's place): a short phrase, a rest, an answer, a rest; verse B turns the last bar upward into the breakdown
VERSE_LINE = [[(1.0, 0.75, 72), (1.75, 0.25, 70), (2.0, 1.5, 68), (3.5, 0.5, 65)],
              [(1.0, 1.0, 68), (2.0, 2.0, 65)],
              [(1.0, 0.75, 75), (1.75, 0.25, 72), (2.0, 1.5, 70), (3.5, 0.5, 68)],
              [(1.0, 1.0, 67), (2.0, 2.0, 70)]]
VERSE_LINE_B = VERSE_LINE[:3] + [[(1.0, 1.0, 67), (2.0, 0.5, 70), (2.5, 0.5, 72), (3.0, 1.0, 74)]]
BREAK_LINE = [[(0.5, 3.0, 73)], [(0.5, 3.0, 70)], [(0.5, 2.0, 72), (2.5, 1.5, 68)],
              [(1.0, 0.5, 70), (1.5, 0.5, 72), (2.0, 0.5, 75), (2.5, 0.5, 76), (3.0, 1.0, 79)]]

# drum map: 36 kick, 38 snare, 39 clap, 40 rim, 41 low tom, 42 closed hat, 44 pedal hat, 46 open hat, 47 tom, 49 crash
HAT_ACCENT = (96, 58, 76, 58)


class Song:
    def __init__(self, seed=7):
        self.rng = random.Random(seed)
        self.bar = {}                      # section -> first bar
        pos = 0
        for name, n in SECTIONS:
            self.bar[name] = pos
            pos += n
        self.bars = pos
        self.parts = {name: [] for name in CHANNELS}

    def add(self, part, section, bar_in, beat, dur, key, vel, humanize=True):
        v = vel * LEVEL[section]
        if humanize:
            v += self.rng.randint(-3, 3)
        start = (self.bar[section] + bar_in) * 4.0 + beat
        if humanize and part != "drums":
            start = max(0.0, start + self.rng.uniform(-0.012, 0.012))
        self.parts[part].append((round(start, 4), dur, int(key), max(24, min(120, int(round(v))))))

    def chord(self, section, bar_in):
        return CHORD[PROGRESSION[section][bar_in]]

    def nbars(self, section):
        return dict(SECTIONS)[section]

    # ------------------------------------------------------------------ drums
    def drums(self):
        d = lambda *a, **k: self.add("drums", *a, **k)  # noqa: E731
        for section, n in SECTIONS:
            for b in range(n):
                last = b == n - 1
                hook = section.startswith("hook")
                if section == "intro":
                    if b >= 2:
                        for i in range(8):
                            d(section, b, i * 0.5, 0.1, 42, (44, 30, 38, 30)[i % 4] + (10 if b == 3 else 0))
                        if b == 3:
                            d(section, b, 0.0, 0.2, 36, 84)
                            d(section, b, 2.5, 0.2, 36, 70)
                            for j, v in enumerate((50, 62, 76)):
                                d(section, b, 3.5 + j * 0.1667, 0.1, 47, v)
                    continue
                if section == "breakdown":
                    if b in (0, 2):
                        d(section, b, 0.0, 0.2, 36, 78)
                    for i in range(8):
                        d(section, b, i * 0.5, 0.1, 44, (50, 30)[i % 2])
                    if last:                                                         # a snare roll that climbs into the hook
                        for k, v in enumerate((44, 52, 60, 70, 82, 96)):
                            d(section, b, 2.5 + k * 0.25, 0.1, 38, v)
                    continue
                if section == "outro":
                    if b <= 1:
                        for beat, v in ((0.0, 100), (2.5, 84)):
                            d(section, b, beat, 0.2, 36, v)
                        d(section, b, 1.0, 0.2, 38, 90)
                        d(section, b, 3.0, 0.2, 38, 84)
                        for i in range(8):
                            d(section, b, i * 0.5, 0.1, 42, (80, 46, 62, 46)[i % 4] - 10 * b)
                    continue
                kicks = [(0.0, 112), (1.75, 84), (2.5, 98)] + ([(3.5, 78)] if (hook and b % 2 == 1) else [])
                if hook:
                    kicks[0] = (0.0, 118)
                    kicks[2] = (2.5, 104)
                for beat, v in kicks:
                    d(section, b, beat, 0.2, 36, v)
                for beat in (1.0, 3.0):                                              # backbeat: snare, clap and snap together
                    d(section, b, beat, 0.2, 38, 112 if hook else 108)
                    d(section, b, beat, 0.2, 39, 82 if hook else 70)
                d(section, b, 3.0, 0.1, 41, 58)
                for beat, v in ((2.25, 52), (3.75, 44 if not hook else 56)):
                    if hook or b % 2 == 1 or beat == 2.25:
                        d(section, b, beat, 0.1, 40, v)
                if section == "verse_b":                                             # a little more going on than verse A
                    d(section, b, 1.5, 0.1, 40, 42)
                    d(section, b, 3.5, 0.1, 40, 46)
                for i in range(8):
                    d(section, b, i * 0.5, 0.1, 42, HAT_ACCENT[i % 4])
                if hook:
                    d(section, b, 0.25, 0.1, 42, 40)
                    d(section, b, 2.75, 0.1, 42, 44)
                for beat in (0.75, 1.75, 2.75):
                    d(section, b, beat, 0.1, 44, 44)
                if hook or b % 2 == 1:
                    d(section, b, 3.5, 0.35, 46, 80 if hook else 70)
                if hook and b == 0:
                    d(section, b, 0.0, 1.5, 49, 88)                                  # a crash where the hook lands
                if last and section != "outro":                                      # fill into the next section
                    for k, v in enumerate((50, 58, 68, 80, 94)):
                        d(section, b, 3.0 + k * 0.2, 0.1, 47 if k % 2 else 38, v)

    # ------------------------------------------------------------------ 808 and bass
    def low_end(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                chord = PROGRESSION[section][b]
                r = CHORD[chord][1]
                nxt = CHORD[PROGRESSION[section][b + 1]][1] if b + 1 < n else None
                if section == "intro":
                    if b == 3:
                        self.add("808", section, b, 0.0, 3.9, r, 96)
                    continue
                if section == "breakdown":
                    if b in (0, 2):
                        self.add("808", section, b, 0.0, 3.6, r, 92)
                    continue
                if section == "outro":
                    if b == 0:
                        self.add("808", section, b, 0.0, 1.65, r, 100)
                        self.add("808", section, b, 1.75, 0.65, r, 80)
                        self.add("808", section, b, 2.5, 1.4, r, 90)
                    if b == 3:
                        self.add("808", section, b, 0.0, 3.9, r, 96)
                    continue
                if hook:
                    self.add("808", section, b, 0.0, 1.4, r, 114)
                    self.add("808", section, b, 1.5, 0.4, r, 80)
                    self.add("808", section, b, 2.5, 0.65, r, 102)
                    self.add("808", section, b, 3.25, 0.4, r, 90)
                else:
                    self.add("808", section, b, 0.0, 1.65, r, 112)
                    self.add("808", section, b, 1.75, 0.65, r, 92)
                    self.add("808", section, b, 2.5, 0.75, r, 100)
                if nxt is not None:                                                  # the last note slides into the next root
                    self.add("808", section, b, 3.25 if not hook else 3.75, 1.0 if not hook else 0.75, r + (3 if b % 2 == 0 else 5), 94)
                if section in ("hook_1", "hook_2", "verse_b"):
                    r12 = r + 12
                    self.add("bass", section, b, 0.0, 1.6, r12, 90)
                    self.add("bass", section, b, 2.5, 0.9, r12, 84)
                    approach = (nxt + 12 - 1) if (nxt is not None and b % 4 == 3) else r12 + (7 if b % 2 == 0 else 5)
                    self.add("bass", section, b, 3.25, 0.7, approach, 78)
                    if hook and b % 2 == 1:
                        self.add("bass", section, b, 1.75, 0.5, r12 + 7, 70)

    # ------------------------------------------------------------------ Rhodes, piano, strings
    def harmony(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                voicing = self.chord(section, b)[0]
                last = b == n - 1
                if section == "intro":
                    for i, k in enumerate(voicing + voicing[-2::-1]):                # piano: an arpeggio up and back down
                        self.add("piano", section, b, i * 0.5 if i < 8 else 3.5, 1.0, k + (12 if i % 2 else 0) if k + 12 < 80 else k, 54 + (6 if i == 0 else 0))
                    if b >= 2:
                        for n_, k in enumerate(voicing):
                            self.add("keys", section, b, 0.0 + n_ * 0.04, 3.9, k, 52 - n_ * 2)
                    continue
                if section == "breakdown":
                    for n_, k in enumerate(voicing):
                        self.add("keys", section, b, n_ * 0.04, 3.9, k, 66 - n_ * 2)
                        self.add("strings", section, b, 0.0, 3.9, k, 50)
                    if not last:
                        self.add("piano", section, b, 1.0, 2.5, voicing[-1] + 12 if voicing[-1] + 12 < 80 else voicing[-1], 58)
                    continue
                if section == "outro":
                    if b == 3:
                        for n_, k in enumerate(voicing):
                            self.add("keys", section, b, n_ * 0.08, 8.0, k, 62 - n_ * 2)
                            self.add("piano", section, b, n_ * 0.08 + 0.04, 8.0, k + 12 if k + 12 < 80 else k, 52 - n_ * 2)
                            self.add("strings", section, b, 0.0, 8.0, k, 46)
                    else:
                        for n_, k in enumerate(voicing):
                            self.add("keys", section, b, n_ * 0.05, 3.9, k, 60 - n_ * 2)
                            if b <= 2:
                                self.add("strings", section, b, 0.0, 3.9, k, 50 - 4 * b)
                        self.add("piano", section, b, 0.0, 3.9, voicing[-1], 54)
                    continue
                pattern = ((0.0, 1.6, 82), (1.75, 0.5, 60), (2.5, 1.4, 76), (3.5, 0.4, 56)) if hook else \
                    ((0.0, 1.6, 76), (1.75, 0.5, 58), (2.5, 1.4, 70))
                for beat, dur, vel in pattern:
                    for n_, k in enumerate(voicing):
                        self.add("keys", section, b, beat + n_ * 0.03, dur, k, max(40, vel - n_ * 3))
                if hook or (section == "verse_b" and b >= 2):                        # the strings open up under the hook
                    for k in voicing:
                        self.add("strings", section, b, 0.0, 3.9, k, 58 if hook else 48)

    # ------------------------------------------------------------------ lead, flute, vibes, guitar
    def melody(self):
        for section, n in SECTIONS:
            hook = section.startswith("hook")
            for b in range(n):
                voicing = self.chord(section, b)[0]
                if hook:
                    line = (HOOK_MELODY_A if b < 4 else HOOK_MELODY_B)[b % 4]
                    for beat, dur, key in line:
                        self.add("lead", section, b, beat, dur * 0.97, key, 84)
                        if section == "hook_2" and b >= 0:                           # the flute doubles it an octave up
                            self.add("flute", section, b, beat, dur * 0.97, key + 12, 76)
                elif section in ("verse_a", "verse_b"):
                    lines = VERSE_LINE_B if section == "verse_b" else VERSE_LINE
                    for beat, dur, key in lines[b % 4]:
                        self.add("flute", section, b, beat, dur * 0.97, key, 70)
                elif section == "breakdown":
                    for beat, dur, key in BREAK_LINE[b]:
                        self.add("lead", section, b, beat, dur * 0.97, key, 72)
                elif section == "outro" and b == 0:
                    for beat, dur, key in ((0.5, 1.0, 72), (1.5, 0.5, 68), (2.0, 1.9, 65)):
                        self.add("lead", section, b, beat, dur, key, 66)

                top = voicing[-1] + (12 if voicing[-1] + 12 <= 80 else 0)
                if section == "intro" and b >= 2:                                    # sparkles on the chord tops
                    self.add("vibes", section, b, 1.0, 1.4, top, 60)
                    self.add("vibes", section, b, 3.0, 1.9, top - (2 if b % 2 == 0 else 3), 54)
                elif section in ("verse_a", "verse_b") and b % 2 == 1:
                    self.add("vibes", section, b, 1.0, 1.4, top, 62)
                    self.add("vibes", section, b, 3.0, 1.9, top - 2, 56)
                elif section == "hook_1":
                    self.add("vibes", section, b, 3.0 if b % 2 else 1.0, 1.5, top, 60)
                elif section == "hook_2" and b % 4 >= 2:                             # eighth-note arpeggios in the last half of each phrase
                    for i in range(8):
                        k = voicing[(0, 2, 4 % len(voicing), 3, 1, 3, 2, 0)[i]] + 12
                        self.add("vibes", section, b, i * 0.5, 0.9, k if k <= 80 else k - 12, 56 + (6 if i % 4 == 0 else 0))
                elif section == "breakdown" and b < 3:
                    self.add("vibes", section, b, 2.0, 1.9, top, 56)
                elif section == "outro" and b <= 1:
                    self.add("vibes", section, b, 1.0, 1.4, top, 52)

                if section in ("verse_a", "verse_b") or (hook and b % 2 == 0) or (section == "outro" and b <= 1):
                    order = (0, 2, 3, 1, 4, 3, 2, 1)
                    chord = [k + 12 if k < 52 else k for k in voicing]
                    soft = -8 if hook else 0
                    for i, idx in enumerate(order):
                        self.add("guitar", section, b, i * 0.5, 1.1 if i % 2 == 0 else 0.6, chord[idx % len(chord)],
                                 70 + (8 if i % 4 == 0 else 0) - (4 if i == 7 else 0) + soft)

    def build(self):
        self.drums()
        self.low_end()
        self.harmony()
        self.melody()
        for name in self.parts:
            self.parts[name].sort(key=lambda n: (n[0], n[2]))
        return self.parts


def sheet(song):
    bar = song.bar
    chart = {name: PROGRESSION[name] for name, _ in SECTIONS}
    return {
        "title": "Velvet Hours (working title)", "genre": "R&B", "bpm": BPM, "key": KEY, "bars": song.bars,
        "seconds": round(song.bars * 4 * 60.0 / BPM, 1),
        "sections": [{"name": name, "bars": n, "first_bar": bar[name] + 1, "start_s": round(bar[name] * 4 * 60.0 / BPM, 1),
                      "chords": chart[name]} for name, n in SECTIONS],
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
