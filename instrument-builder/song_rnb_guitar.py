#!/usr/bin/env python3
"""A guitar-led R&B / trap-soul beat: "Low Light" (working title), 95 bpm in D minor, 64 bars (2:42). The guitar is the song.

    python3 -I instrument-builder/song_rnb_guitar.py write  --out-dir generated-instruments/rnb/songs/low-light
    python3 -I instrument-builder/song_rnb_guitar.py render --song-dir generated-instruments/rnb/songs/low-light \
        --instrument generated-instruments/rnb/all-in-one/instrument.private.json --datasets datasets --work <folder>

`write` makes one MIDI file per part, band.mid (every part on its own channel, drums on 10) and song.json (tempo, key, sections in bars,
chords, the patch each part plays and the melodies). `render` plays band.mid through the R&B all-in-one for the drums, the 808 and the
bass and through a played guitar for everything else: one 24-bit stem per part, the mix and the mastered mix in <folder>. `audition`
renders the same eight bars of the drop with each guitar so the two can be heard side by side.

Why it is built this way: the owner sent a beat they like (a guitar-led "type beat" at 95 bpm) and asked for the same thing made with
the Catchy guitars: "the guitar as everything". What was measured on that beat (only measurements; no note of it is used here):
    - 95.0 bpm; a long guitar-only intro that thins out (16 bars), then the drums drop in around the guitar; a lighter section, a section
      where the 808 steps forward and the guitar thins, one bar of nothing, the full drop again and a guitar-only outro;
    - the guitar plays a chord a bar, picked (not strummed), in the low-middle of the range, with a melody on the top of the chords;
    - drums: kick on 1 and on the "and" of 3, snare and clap on 2 and 4 with ghost claps, hats on the sixteenths with rolls;
    - heavy low end (808), a loud master (about -13 LUFS).
What is here is original: the key (D minor), the chords (Dm9 | Bbmaj9 | Gm9 | A7sus4, Dm9 | Bbmaj9 | Fmaj9 | A7sus4), the hook, the bridge
melody, the picked pattern and the stabs are all written for this song.

The hook: one small cell (a pickup, a jump up to a long note, a step-wise fall) played over every chord of the loop. The same three notes
sit differently on each chord, so the ear hears the tune stay and the harmony move; it climbs at the third chord, turns over the A7
and is played again before it goes higher in the last drop.

The guitar is a played clean guitar (the Shinyguitar archtop, 4 velocity layers x 4 round robins, notes that ring for two seconds and
more), taken from the Afrobeat all-in-one so that the notes are real and long. The earlier version used the R&B all-in-one's guitars,
whose notes are cut from played parts and are silent after half a second. Two sets, same notes, different guitar:
    electric  the clean archtop through a warm, dark chain (tape colour, chorus, a long plate and a dotted-eighth echo on the lead)
    acoustic  the same archtop recorded with a microphone: airier, woodier
Parts:  Guitar (picked chord pattern), Lead (the hook, with a dotted-eighth echo at 95 bpm), Stabs (short chords on the off-beats in the
drops) and Harmony (a chord tone a third or so under the long hook notes in the last drop; always the acoustic guitar so that it is
another colour). With the 808, the bass and the drums that is all there is: no keys, no strings, no vocals.

Form:  intro 16 | drop 8 | verse 8 | bridge 8 (the last bar is empty) | drop 16 | outro 8
"""
import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))

from sampler.midi import write_midi  # noqa: E402

BPM = 95.0
BEAT_S = 60.0 / BPM
KEY = "D minor"
TITLE = "Low Light (working title)"
SECTIONS = [("intro", 16), ("drop_1", 8), ("verse", 8), ("bridge", 8), ("drop_2", 16), ("outro", 8)]
SWING = 0.04            # beats: the off-sixteenths come a little late
DOTTED_EIGHTH_MS = 60000.0 / BPM * 0.75

NOTE_NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def n(name):
    """MIDI number of a note name like 'D5', 'Bb4', 'C#5' (C4 = 60)."""
    pc = NOTE_NAMES[name[0]]
    i = 1
    while i < len(name) and name[i] in "#b":
        pc += 1 if name[i] == "#" else -1
        i += 1
    return pc + 12 * (int(name[i:]) + 1)


# per chord: the picked voicing low to high, the rootless voicing for the stabs, and the root for the 808
CHORD = {
    "Dm9": {"arp": [50, 57, 60, 65, 69], "stab": [57, 60, 65], "root": 26, "pcs": {2, 5, 9, 0, 4}},
    "Bbmaj9": {"arp": [46, 53, 57, 62, 65], "stab": [57, 62, 65], "root": 34, "pcs": {10, 2, 5, 9, 0}},
    "Gm9": {"arp": [43, 50, 53, 58, 62], "stab": [58, 62, 65], "root": 31, "pcs": {7, 10, 2, 5, 9, 4}},
    "A7sus4": {"arp": [45, 52, 55, 62, 67], "stab": [55, 62, 64], "root": 33, "pcs": {9, 2, 4, 7}},
    "A7": {"arp": [45, 52, 55, 61, 64], "stab": [55, 61, 64], "root": 33, "pcs": {9, 1, 4, 7}},
    "Fmaj9": {"arp": [41, 48, 52, 57, 60], "stab": [57, 60, 64], "root": 29, "pcs": {5, 9, 0, 4, 7}},
}
PROG = ["Dm9", "Bbmaj9", "Gm9", "A7sus4", "Dm9", "Bbmaj9", "Fmaj9", "A7sus4"]
BRIDGE = ["Gm9", "A7sus4", "Bbmaj9", "Fmaj9", "Gm9", "A7sus4", "Dm9", "A7sus4"]
SCALE = {2, 4, 5, 7, 9, 10, 0, 1}       # D natural minor and the C-sharp of the A7

# the melodies, (bar of the 8-bar loop from 0, sixteenth of the bar from 0, note, length in sixteenths, velocity)
# the hook is one rhythm: a note on the beat, a pickup a sixteenth before beat 2, a long note on beat 2, then a step-wise fall
LEAD_A = [
    (0, 0, "A4", 2, 90), (0, 3, "D5", 1, 78), (0, 4, "F5", 4, 100), (0, 8, "E5", 2, 88), (0, 10, "D5", 2, 84), (0, 12, "C5", 3, 80),
    (1, 0, "A4", 2, 90), (1, 3, "D5", 1, 78), (1, 4, "F5", 4, 100), (1, 8, "D5", 2, 88), (1, 10, "C5", 2, 84), (1, 12, "A4", 3, 80),
    (2, 0, "Bb4", 2, 92), (2, 3, "D5", 1, 78), (2, 4, "G5", 4, 102), (2, 8, "F5", 2, 90), (2, 10, "D5", 2, 84), (2, 12, "Bb4", 3, 80),
    (3, 0, "E5", 3, 94), (3, 3, "D5", 1, 76), (3, 4, "D5", 4, 90), (3, 8, "C#5", 2, 96), (3, 10, "E5", 2, 86), (3, 12, "C#5", 2, 82), (3, 14, "D5", 2, 90),
    (4, 0, "A4", 2, 90), (4, 3, "D5", 1, 78), (4, 4, "F5", 4, 100), (4, 8, "E5", 2, 88), (4, 10, "D5", 2, 84), (4, 12, "C5", 3, 80),
    (5, 0, "A4", 2, 90), (5, 3, "D5", 1, 78), (5, 4, "F5", 4, 100), (5, 8, "D5", 2, 88), (5, 10, "C5", 2, 84), (5, 12, "A4", 3, 80),
    (6, 0, "C5", 2, 92), (6, 3, "E5", 1, 80), (6, 4, "A5", 4, 104), (6, 8, "G5", 2, 92), (6, 10, "E5", 2, 86), (6, 12, "C5", 3, 82),
    (7, 0, "E5", 3, 94), (7, 4, "D5", 2, 90), (7, 6, "C#5", 2, 80), (7, 8, "C#5", 4, 98), (7, 12, "E5", 2, 86), (7, 14, "D5", 2, 90),
]
LEAD_B = [      # the last drop: the same hook, higher at the end of each half and with a run that climbs into the turn
    (0, 0, "A4", 2, 92), (0, 3, "D5", 1, 80), (0, 4, "F5", 4, 102), (0, 8, "E5", 2, 90), (0, 10, "D5", 2, 86), (0, 12, "C5", 3, 82),
    (1, 0, "A4", 2, 92), (1, 3, "D5", 1, 80), (1, 4, "F5", 4, 102), (1, 8, "D5", 2, 90), (1, 10, "C5", 2, 86), (1, 12, "A4", 3, 82),
    (2, 0, "Bb4", 2, 94), (2, 3, "D5", 1, 80), (2, 4, "G5", 4, 104), (2, 8, "A5", 2, 98), (2, 10, "G5", 2, 90), (2, 12, "F5", 3, 86),
    (3, 0, "E5", 2, 96), (3, 2, "A5", 2, 90), (3, 4, "G5", 4, 100), (3, 8, "E5", 2, 94), (3, 10, "C#5", 2, 88), (3, 12, "E5", 2, 86), (3, 14, "D5", 2, 92),
    (4, 0, "D5", 2, 94), (4, 3, "F5", 1, 82), (4, 4, "A5", 4, 106), (4, 8, "F5", 2, 94), (4, 10, "E5", 2, 90), (4, 12, "D5", 3, 86),
    (5, 0, "D5", 2, 94), (5, 3, "F5", 1, 82), (5, 4, "A5", 4, 106), (5, 8, "F5", 2, 92), (5, 10, "D5", 2, 88), (5, 12, "Bb4", 3, 84),
    (6, 0, "C5", 2, 96), (6, 3, "E5", 1, 84), (6, 4, "A5", 4, 108), (6, 8, "C6", 2, 100), (6, 10, "A5", 2, 94), (6, 12, "G5", 3, 88),
    (7, 0, "E5", 2, 98), (7, 2, "A5", 2, 92), (7, 4, "G5", 4, 102), (7, 8, "E5", 4, 98), (7, 12, "C#5", 2, 90), (7, 14, "D5", 2, 94),
]
LEAD_BRIDGE = [      # slow and singing: a long note, a small fall and a long note; the same shape on each chord
    (0, 0, "D5", 6, 90), (0, 6, "C5", 2, 80), (0, 8, "Bb4", 8, 92),
    (1, 0, "A4", 6, 90), (1, 6, "G4", 2, 78), (1, 8, "C#5", 8, 94),
    (2, 0, "D5", 6, 90), (2, 6, "C5", 2, 80), (2, 8, "A4", 8, 92),
    (3, 0, "C5", 6, 90), (3, 6, "Bb4", 2, 78), (3, 8, "A4", 4, 90), (3, 12, "C5", 4, 86),
    (4, 0, "D5", 6, 92), (4, 6, "C5", 2, 82), (4, 8, "Bb4", 8, 94),
    (5, 0, "E5", 6, 94), (5, 6, "D5", 2, 82), (5, 8, "C#5", 4, 96), (5, 12, "A4", 4, 88),
    (6, 0, "F5", 6, 96), (6, 6, "E5", 2, 84), (6, 8, "D5", 8, 96),
]

# the picked pattern: (sixteenth, which string-note of the voicing 0..4, length in sixteenths, velocity)
ARP_FULL = [(0, 0, 5, 90), (2, 2, 3, 64), (3, 3, 3, 70), (6, 1, 3, 62), (8, 0, 4, 84), (10, 2, 3, 64), (11, 4, 3, 72), (14, 3, 2, 66)]
ARP_RUN = [(0, 0, 5, 90), (2, 2, 3, 64), (3, 3, 3, 70), (6, 1, 3, 62), (8, 0, 4, 84), (10, 2, 3, 64), (12, 1, 1, 60), (13, 2, 1, 64), (14, 3, 1, 68), (15, 4, 1, 72)]
ARP_SPARSE = [(0, 0, 8, 80), (6, 2, 4, 58), (10, 3, 4, 62)]
STAB_DROP = [(6, 1, 64), (11, 1, 70), (14, 1, 58)]      # (sixteenth, length, velocity)
STAB_VERSE = [(11, 1, 66)]

# how loud each section plays: a factor on the guitar velocities
LEVEL = {"intro": 0.80, "drop_1": 0.95, "verse": 0.86, "bridge": 0.86, "drop_2": 1.0, "outro": 0.76}

CHANNELS = {"808": 0, "bass": 1, "guitar": 2, "lead": 3, "stabs": 4, "harmony": 5, "drums": 9}
PARTS = {      # part: (name shown, patch); the guitar patches are built by guitar_patches() from the Afrobeat all-in-one's played guitar
    "drums": ("Drums", "drums.kit"), "808": ("808", "808.flawless"), "bass": ("Bass", "bass.finger_slide"), "guitar": ("Guitar", "ll.guitar"),
    "lead": ("Lead", "ll.lead"), "stabs": ("Stabs", "ll.stabs"), "harmony": ("Harmony", "ll.harmony"),
}
# the band is balanced against the all-in-one's own levels (drums, 808, bass); these are the changes for this song, in dB.
# The guitars are not in the R&B all-in-one: their level is set here (dB on the part) from the loudness of each stem.
TRIM_DB = {"drums": 0.0, "808": 1.5, "bass": 3.0, "guitar": 0.0, "lead": 0.0, "stabs": 0.0, "harmony": 0.0}
GUITAR_BASE_DB = {"guitar": -7.0, "lead": -8.5, "stabs": -10.0, "harmony": -10.0}

# where the played guitar comes from: patch ids in the Afrobeat all-in-one (the Shinyguitar archtop, played notes with long sustains)
GUITAR_SOURCE = {"electric": "guitar.clean", "acoustic": "guitar.mic"}
HARMONY_SOURCE = "guitar.mic"


def _eq(*bands):
    return {"type": "eq", "bands": list(bands)}


def guitar_chains(echo_ms):
    """The effect chain for each guitar part: warm and a little dark (the guitar of the beat that was measured sits low and soft), wide, with a long tail."""
    warm = [{"type": "hp", "freq": 60}, {"type": "low_shelf", "freq": 230, "gain_db": 3.5, "slope": 0.9}, {"type": "peak", "freq": 330, "gain_db": 1.0, "q": 0.8},
            {"type": "high_shelf", "freq": 2200, "gain_db": -4.5, "slope": 0.8}, {"type": "lp", "freq": 7500, "q": 0.6}]
    tape = {"type": "saturation", "drive_db": 2.5, "ref_db": -14, "bias": 0.1, "mix": 0.3}
    glue = {"type": "compressor", "threshold_db": -26, "ratio": 2.2, "attack_ms": 18, "release_ms": 150, "knee_db": 6}
    return {
        "guitar": [_eq(*warm), tape, glue,
                   {"type": "chorus", "rate_hz": 0.3, "depth_ms": 2.5, "delay_ms": 15, "mix": 0.25, "voices": 2},
                   {"type": "delay", "time_ms": echo_ms, "feedback": 0.3, "mix": 0.1, "lowpass_hz": 2800, "highpass_hz": 300},
                   {"type": "reverb", "decay_s": 2.3, "predelay_ms": 25, "damping": 0.5, "mix": 0.32, "low_cut_hz": 200, "high_cut_hz": 8500, "width": 0.95}],
        "lead": [_eq(*warm, {"type": "peak", "freq": 2500, "gain_db": 1.5, "q": 0.9}), tape, glue,
                 {"type": "chorus", "rate_hz": 0.35, "depth_ms": 2.5, "delay_ms": 14, "mix": 0.2, "voices": 2},
                 {"type": "delay", "time_ms": echo_ms, "feedback": 0.36, "mix": 0.24, "lowpass_hz": 3000, "highpass_hz": 320},
                 {"type": "reverb", "decay_s": 2.8, "predelay_ms": 30, "damping": 0.5, "mix": 0.4, "low_cut_hz": 220, "high_cut_hz": 9000, "width": 1.0}],
        "stabs": [_eq({"type": "hp", "freq": 150}, {"type": "peak", "freq": 400, "gain_db": -2.0, "q": 0.9}, {"type": "high_shelf", "freq": 4000, "gain_db": -3.0, "slope": 0.8},
                      {"type": "lp", "freq": 8500, "q": 0.6}), tape, glue,
                  {"type": "reverb", "decay_s": 1.1, "predelay_ms": 12, "damping": 0.55, "mix": 0.2, "low_cut_hz": 200, "high_cut_hz": 8500, "width": 0.9}],
        "harmony": [_eq(*warm), tape, glue,
                    {"type": "chorus", "rate_hz": 0.4, "depth_ms": 3.0, "delay_ms": 16, "mix": 0.35, "voices": 2},
                    {"type": "delay", "time_ms": echo_ms, "feedback": 0.3, "mix": 0.18, "lowpass_hz": 2800, "highpass_hz": 300},
                    {"type": "reverb", "decay_s": 2.6, "predelay_ms": 28, "damping": 0.5, "mix": 0.4, "low_cut_hz": 220, "high_cut_hz": 8500, "width": 1.0}],
    }


def guitar_patches(guitar_manifest, kind):
    """The four guitar patches of the song, copied from the played guitar in `guitar_manifest` (the Afrobeat all-in-one), each with its own chain.
    The sample zones and the voice (attack, release) are the original's; the stabs get a short release so that they are cut."""
    by_id = {p["id"]: p for p in guitar_manifest["patches"]}
    chains = guitar_chains(round(DOTTED_EIGHTH_MS, 1))
    out = []
    for part, pid in (("guitar", "ll.guitar"), ("lead", "ll.lead"), ("stabs", "ll.stabs"), ("harmony", "ll.harmony")):
        src = by_id[HARMONY_SOURCE if part == "harmony" else GUITAR_SOURCE[kind]]
        voice = dict(src["voice"])
        if part == "stabs":
            voice["release_s"] = 0.08
        out.append({"id": pid, "name": f"Low Light {part} ({kind})", "voice": voice, "zones": src["zones"], "fx": chains[part], "output_db": 0.0})
    return out


GUITAR_RANGE = (40, 88)      # E2 to E6, the range of a guitar


def swung(slot):
    """Beat position of a sixteenth: the off-sixteenths (slots 1, 3 of each beat) come a little late."""
    return slot * 0.25 + (SWING if slot % 2 == 1 else 0.0)


def harmony_below(midi, pcs):
    """A chord tone a third (or a fourth, fifth or fifth plus a step) under `midi`, for the second guitar."""
    for d in (3, 4, 5, 7):
        if (midi - d) % 12 in pcs:
            return midi - d
    return midi - 12


class Song:
    def __init__(self, seed=95):
        self.rng = random.Random(seed)
        self.bar = {}
        pos = 0
        for name, bars in SECTIONS:
            self.bar[name] = pos
            pos += bars
        self.bars = pos
        self.parts = {name: [] for name in CHANNELS}
        self.melody = []           # every lead note: section, bar, slot, note, length, chord under it

    # ------------------------------------------------------------------ helpers
    def chords(self, section):
        return BRIDGE if section == "bridge" else PROG

    def chord_at(self, section, b, slot):
        """The chord name sounding at a sixteenth: the sus chord turns into the dominant on the third beat."""
        name = self.chords(section)[b % 8]
        return "A7" if name == "A7sus4" and slot >= 8 else name

    def add(self, part, section, b, beat, dur, key, vel, jitter=0.010):
        v = vel + self.rng.randint(-3, 3)
        start = (self.bar[section] + b) * 4.0 + beat
        if part not in ("drums", "808", "bass"):                                        # the low end is on the grid, with the kick
            start += self.rng.uniform(-jitter, jitter)
        self.parts[part].append((round(max(start, 0.0), 4), round(dur, 4), int(key), max(20, min(122, int(round(v))))))

    def plan(self, section, b):
        """What plays in a bar. -> dict of the arrangement for the bar."""
        last = b == SECTIONS[[s for s, _ in SECTIONS].index(section)][1] - 1
        if section == "intro":
            return {"arp": ARP_FULL if b < 8 else ARP_SPARSE, "lead": LEAD_A if b < 12 else None, "stabs": None, "drums": "build" if b >= 14 else None,
                    "808": "sustain" if b >= 14 else None, "harmony": False, "last": last}
        if section == "drop_1":
            return {"arp": ARP_RUN if b % 4 == 3 else ARP_FULL, "lead": LEAD_A, "stabs": None, "drums": "full", "808": "full", "harmony": False, "last": last}
        if section == "verse":
            return {"arp": ARP_FULL, "lead": None, "stabs": STAB_VERSE, "drums": "light", "808": "sustain", "harmony": False, "last": last}
        if section == "bridge":
            if last:
                return {"arp": None, "lead": None, "stabs": None, "drums": None, "808": None, "harmony": False, "pause": True, "last": last}
            return {"arp": ARP_SPARSE, "lead": LEAD_BRIDGE, "stabs": None, "drums": "spot", "808": "rolls", "harmony": False, "last": last}
        if section == "drop_2":
            return {"arp": ARP_RUN if b % 4 == 3 else ARP_FULL, "lead": LEAD_B, "stabs": STAB_DROP, "drums": "full", "808": "full", "harmony": b >= 8, "last": last}
        # outro
        return {"arp": ARP_SPARSE if b < 7 else None, "lead": LEAD_A if b < 4 else None, "stabs": None, "drums": None, "808": "sustain" if b < 2 else None,
                "harmony": False, "last": last, "ring": b == 7}

    # ------------------------------------------------------------------ the guitars
    def guitars(self):
        for section, bars in SECTIONS:
            lv = LEVEL[section]
            for b in range(bars):
                p = self.plan(section, b)
                if p.get("pause"):                                                      # the empty bar: one chord, then nothing
                    for i, k in enumerate(CHORD["A7sus4"]["arp"]):
                        self.add("guitar", section, b, i * 0.05, 2.5, k, 78 * lv)
                    continue
                if p.get("ring"):                                                       # the last bar: the tonic chord rings
                    for i, k in enumerate(CHORD["Dm9"]["arp"]):
                        self.add("guitar", section, b, i * 0.07, 5.5, k, (84 - 3 * i) * lv)
                    continue
                if p["arp"]:
                    for slot, idx, ln, vel in p["arp"]:
                        chord = CHORD[self.chord_at(section, b, slot)]
                        self.add("guitar", section, b, swung(slot), ln * 0.25 + 0.5, chord["arp"][idx], vel * lv)
                if p["lead"]:
                    loop = p["lead"]
                    bi = b % 8 if loop is not LEAD_BRIDGE else b % 8
                    for bar_i, slot, note, ln, vel in loop:
                        if bar_i != bi:
                            continue
                        key = n(note)
                        chord_name = self.chord_at(section, b, slot)
                        self.add("lead", section, b, swung(slot), ln * 0.25 + 0.2, key, vel * lv, jitter=0.006)
                        self.melody.append({"section": section, "bar": self.bar[section] + b + 1, "slot": slot, "note": note, "key": key, "len": ln,
                                            "chord": chord_name})
                        if p["harmony"] and ln >= 3:
                            self.add("harmony", section, b, swung(slot), ln * 0.25 + 0.2, harmony_below(key, CHORD[chord_name]["pcs"]), vel * lv * 0.66, jitter=0.006)
                if p["stabs"]:
                    for slot, ln, vel in p["stabs"]:
                        chord = CHORD[self.chord_at(section, b, slot)]
                        for i, k in enumerate(chord["stab"]):
                            self.add("stabs", section, b, swung(slot) + i * 0.02, ln * 0.25 + 0.1, k, vel * lv)

    # ------------------------------------------------------------------ 808
    def low_end(self):
        """The 808 on the roots, and the bass playing the same notes an octave up so the low end has body and not only sub."""
        def low(section, b, beat, dur, key, vel, bass=True, bass_key=None):
            self.add("808", section, b, beat, dur, key, vel)
            if bass:
                self.add("bass", section, b, beat, dur, (bass_key if bass_key is not None else key) + 12, vel - 8)

        for section, bars in SECTIONS:
            for b in range(bars):
                p = self.plan(section, b)
                mode = p["808"]
                if not mode:
                    continue
                name = self.chords(section)[b % 8]
                root = CHORD[name]["root"]
                nxt = CHORD[self.chords(section)[(b + 1) % 8]]["root"]
                slide = nxt if abs(nxt - root) <= 5 else root
                if mode == "sustain":
                    low(section, b, 0.0, 3.9, root, 92, bass=False)
                elif mode == "rolls":
                    low(section, b, 0.0, 1.4, root, 104)
                    low(section, b, swung(10), 0.7, root, 92)
                    for j in range(4):                                                    # a short roll into the next bar
                        low(section, b, swung(12) + j * 0.25, 0.22, root, 70 + 8 * j, bass=False)
                else:
                    if b % 2 == 0:
                        low(section, b, 0.0, 1.5, root, 108)
                        low(section, b, swung(10), 0.9, root, 98)
                    else:
                        low(section, b, 0.0, 1.5, root, 104)
                        low(section, b, swung(3), 0.45, root, 80)
                        low(section, b, swung(10), 0.9, root, 96)
                        low(section, b, swung(14), 0.4, slide, 84)

    # ------------------------------------------------------------------ drums
    def drums(self):
        d = lambda sec, b, beat, dur, key, vel: self.add("drums", sec, b, beat, dur, key, vel)  # noqa: E731
        for section, bars in SECTIONS:
            for b in range(bars):
                p = self.plan(section, b)
                mode = p["drums"]
                if not mode:
                    continue
                if mode == "build":                                                     # the last two bars of the intro lead into the drop
                    if b == 15:
                        for j in range(8):
                            d(section, b, 2.0 + j * 0.25, 0.1, 38, 40 + 9 * j)
                        d(section, b, 3.5, 0.1, 39, 90)
                        for j in range(4):
                            d(section, b, 3.5 + j * 0.125, 0.1, 42, 50 + 12 * j)
                    else:
                        for s in range(0, 16, 2):
                            d(section, b, swung(s), 0.1, 42, 26 + 3 * (s // 2))
                    continue
                loop = b % 8
                full = mode == "full"
                spot = mode == "spot"
                light = mode == "light"
                if full:
                    kicks = [0, 10] if b % 2 == 0 else [0, 3, 10]
                    if loop == 7:
                        kicks = [0, 6, 10, 14]
                elif spot:
                    kicks = [0, 10]
                else:
                    kicks = [0]
                for s in kicks:
                    d(section, b, swung(s), 0.2, 36, 108 if s == 0 else 92)
                if not light or b % 2 == 1:                                             # backbeat: snare under a clap
                    for s in (4, 12):
                        d(section, b, swung(s), 0.2, 38, 100)
                        d(section, b, swung(s), 0.2, 39, 74)
                else:
                    d(section, b, swung(12), 0.2, 38, 90)
                    d(section, b, swung(12), 0.2, 39, 64)
                if full or spot:
                    d(section, b, swung(3), 0.1, 39, 34)                                # ghost claps
                    if b % 2 == 1:
                        d(section, b, swung(9), 0.1, 39, 38)
                # hats: sixteenths with accents and gaps; eighths when light
                step = 2 if light else 1
                for s in range(0, 16, step):
                    if s >= 14 and loop in (3, 7) and not light:
                        continue                                                        # the roll takes the last half beat
                    if full and s in (7, 13) and self.rng.random() < 0.5:
                        continue                                                        # a gap
                    accent = (82, 40, 58, 44)[s % 4] if not light else (64, 44)[(s // 2) % 2]
                    d(section, b, swung(s), 0.08, 42, accent + self.rng.randint(-3, 3))
                if not light and loop in (3, 7):                                        # a roll into the next loop
                    for j in range(8):
                        d(section, b, 3.5 + j * 0.0625, 0.05, 42, 46 + 6 * j)
                if full and b % 4 == 2:
                    d(section, b, swung(14), 0.4, 46, 54)                               # an open hat
                if section == "drop_1" and b == 0:
                    d(section, b, 0.0, 1.5, 49, 78)                                     # a crash where the drop lands
                if section == "drop_2" and b == 0:
                    d(section, b, 0.0, 1.5, 49, 82)

    def build(self):
        self.guitars()
        self.low_end()
        self.drums()
        for name in self.parts:
            self.parts[name].sort(key=lambda x: (x[0], x[2]))
        return self.parts


def melody_fit(song):
    """Every lead note must be in the key (D minor plus the C-sharp of the A7); a note on a strong place (on the beat or long) must be a tone of the chord.
    -> the notes that are not."""
    bad = []
    for m in song.melody:
        pc = m["key"] % 12
        strong = m["slot"] % 4 == 0 or m["len"] >= 3
        if pc not in SCALE or (strong and pc not in CHORD[m["chord"]]["pcs"] and not (m["section"] in ("drop_1", "drop_2", "outro", "intro") and m["slot"] == 14)):
            bad.append(m)
    return bad


def sheet(song):
    bar = song.bar
    return {
        "title": TITLE, "genre": "R&B", "bpm": BPM, "key": KEY, "bars": song.bars,
        "seconds": round(song.bars * 4 * 60.0 / BPM, 1),
        "chords": {"loop": PROG, "bridge": BRIDGE},
        "sections": [{"name": name, "bars": bars, "first_bar": bar[name] + 1, "start_s": round(bar[name] * 4 * 60.0 / BPM, 1)} for name, bars in SECTIONS],
        "parts": {name: {"midi_channel": CHANNELS[name] + 1, "part": PARTS[name][0], "patch": PARTS[name][1]} for name in CHANNELS},
        "lead_notes": len(song.melody),
    }


def write(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    song = Song()
    parts = song.build()
    bad = melody_fit(song)
    if bad:
        raise SystemExit(f"{len(bad)} lead notes are out of the key or off the chord: {bad[:3]}")
    band = []
    sh = sheet(song)
    for name, notes in parts.items():
        write_midi(os.path.join(out_dir, f"{name}.mid"), notes, bpm=BPM)
        band += [(*x, CHANNELS[name]) for x in notes]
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
    print(f"wrote band.mid ({len(band)} notes) and song.json: {song.bars} bars, {song.bars * 4 * 60.0 / BPM:.0f} s, {len(song.melody)} lead notes")


def load_instrument(instrument, guitar_instrument, kind):
    """The R&B all-in-one (drums, 808, bass) with the song's four guitar patches added from the Afrobeat all-in-one's played guitar."""
    from sampler.instrument import Instrument

    with open(instrument, encoding="utf-8") as f:
        rnb = json.load(f)
    with open(guitar_instrument, encoding="utf-8") as f:
        played = json.load(f)
    rnb["patches"] = [p for p in rnb["patches"] if not p["id"].startswith("ll.")] + guitar_patches(played, kind)
    return Instrument(rnb)


def _parts(inst, sh):
    base = {p["patch"]: p["gain_db"] for p in inst.parts}
    parts, report = [], {}
    for name, info in sh["parts"].items():
        gain = round(base.get(info["patch"], GUITAR_BASE_DB.get(name, -3.0)) + TRIM_DB.get(name, 0.0), 1)
        info["gain_db"] = gain
        parts.append({"name": info["part"], "channel": info["midi_channel"] - 1, "patch": info["patch"], "gain_db": gain})
        report[info["part"]] = gain
    return parts, report


def render(song_dir, instrument, guitar_instrument, datasets, work, kind="electric", master_lufs=-13.0, preset="warm"):
    from sampler.engine import Engine, write_wav
    from sampler.master import master
    from sampler import loudness
    from sampler.midi import notes_from_midi, read_midi

    sr = 44100
    inst = load_instrument(instrument, guitar_instrument, kind)
    engine = Engine(inst, datasets, sr=sr)
    notes = notes_from_midi(read_midi(os.path.join(song_dir, "band.mid")), pedal=False)
    with open(os.path.join(song_dir, "song.json"), encoding="utf-8") as f:
        sh = json.load(f)
    parts, report = _parts(inst, sh)
    stems = {}
    audio, stats = engine.render_parts(notes, tail_s=3.0, parts=parts, stems=stems)
    os.makedirs(os.path.join(work, "stems"), exist_ok=True)
    levels = {}
    for name, stem in stems.items():
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.lower())
        write_wav(os.path.join(work, "stems", f"{safe}.wav"), stem, sr, subtype="PCM_24")
        levels[name] = {k: round(float(v), 2) for k, v in loudness.measure(stem, sr).items() if isinstance(v, (int, float))}
    write_wav(os.path.join(work, "mix.wav"), audio, sr)
    mix = loudness.measure(audio, sr)
    mastered, rep = master(audio, sr, preset=preset, target_lufs=master_lufs, ceiling_db=-1.0)
    write_wav(os.path.join(work, "master.wav"), mastered, sr)
    with open(os.path.join(song_dir, "song.json"), "w", encoding="utf-8") as f:
        json.dump(sh, f, indent=1)
        f.write("\n")
    print(json.dumps({"guitar": kind, "gains_db": report, "stems": levels, "mix": {k: round(float(v), 2) for k, v in mix.items() if isinstance(v, (int, float))},
                      "master": rep, "seconds": round(audio.shape[0] / sr, 1)}, indent=1, default=float))


def audition(song_dir, instrument, guitar_instrument, datasets, work, kind, section="drop_1", bars=8, master_lufs=-14.0, preset="warm"):
    """Eight bars of one section (the hook with the drums, the 808 and the bass) played with one guitar set, mastered: -> <work>/audition-<kind>.wav"""
    import dataclasses
    from sampler.engine import Engine, write_wav
    from sampler.master import master
    from sampler.midi import notes_from_midi, read_midi

    sr = 44100
    inst = load_instrument(instrument, guitar_instrument, kind)
    engine = Engine(inst, datasets, sr=sr)
    first = sum(b for name, b in SECTIONS[:[s for s, _ in SECTIONS].index(section)])
    t0 = first * 4 * BEAT_S
    t1 = t0 + bars * 4 * BEAT_S
    notes = [dataclasses.replace(x, time=max(x.time - t0, 0.0)) for x in notes_from_midi(read_midi(os.path.join(song_dir, "band.mid")), pedal=False)
             if t0 - 0.05 <= x.time < t1]
    with open(os.path.join(song_dir, "song.json"), encoding="utf-8") as f:
        sh = json.load(f)
    parts, _ = _parts(inst, sh)
    audio, _ = engine.render_parts(notes, tail_s=3.0, parts=parts)
    mastered, _ = master(audio, sr, preset=preset, target_lufs=master_lufs, ceiling_db=-1.0)
    os.makedirs(work, exist_ok=True)
    out = os.path.join(work, f"audition-{kind}.wav")
    write_wav(out, mastered, sr)
    print("wrote", out)


DEFAULT_GUITAR_INSTRUMENT = os.path.join(HERE, "..", "generated-instruments", "afrobeat", "all-in-one", "instrument.private.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--out-dir", required=True)
    for name in ("render", "audition"):
        r = sub.add_parser(name)
        r.add_argument("--song-dir", required=True)
        r.add_argument("--instrument", required=True)
        r.add_argument("--guitar-instrument", default=DEFAULT_GUITAR_INSTRUMENT, help="the instrument the played guitar is taken from (the Afrobeat all-in-one)")
        r.add_argument("--datasets", default="datasets")
        r.add_argument("--work", required=True)
        r.add_argument("--guitar", choices=sorted(GUITAR_SOURCE), default="electric")
        r.add_argument("--preset", default="warm")
        r.add_argument("--lufs", type=float, default=-13.0 if name == "render" else -14.0)
    a = ap.parse_args()
    if a.cmd == "write":
        write(a.out_dir)
    elif a.cmd == "render":
        render(a.song_dir, a.instrument, a.guitar_instrument, a.datasets, a.work, kind=a.guitar, master_lufs=a.lufs, preset=a.preset)
    else:
        audition(a.song_dir, a.instrument, a.guitar_instrument, a.datasets, a.work, a.guitar, master_lufs=a.lufs, preset=a.preset)


if __name__ == "__main__":
    main()
