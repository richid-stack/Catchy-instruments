#!/usr/bin/env python3
"""A playing video: a short piece played on one of our instruments, shown the way "falling keys" clips show it: coloured bars drop onto a
large keyboard and two hands play it, inside the Catchy Player's own interface.

    python3 -I instrument-builder/playing_video.py compose --out <folder>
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

BPM = 72.0
FPS = 30
LEAD_IN_S = 1.3                     # bars are already falling before the first sound
TAIL_S = 3.2                        # the last chord rings out while the hands rest
KEY_LO, KEY_HI = 45, 81             # the big keyboard: A2 to A5 (22 white keys)
TITLE = "Slow Summer"
PATCH = "keys.felt_grand"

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


def rubato(total_beats):
    """Seconds at the start of every 1/96 beat: a slow breathing of the tempo and a slow-down in the last bar."""
    step = 1.0 / 96
    t, out = 0.0, [0.0]
    for i in range(int(total_beats * 96) + 96):
        b = i * step
        k = 1.0 + 0.025 * math.sin(2 * math.pi * b / 8.0)
        if b > total_beats - 4:
            k *= 1.0 + 0.55 * ((b - (total_beats - 4)) / 4.0) ** 2
        t += (60.0 / BPM) * k * step
        out.append(t)
    return out


def compose():
    rnd = random.Random(7)
    total_beats = 8 * 4
    table = rubato(total_beats)

    def sec(beat):
        x = beat * 96
        i = int(x)
        i = max(0, min(i, len(table) - 2))
        return LEAD_IN_S + table[i] + (table[i + 1] - table[i]) * (x - i)

    notes = []

    def add(beat, dur, key, vel, hand, spread):
        jitter = rnd.uniform(-spread, spread)
        t0 = max(0.05, sec(beat) + jitter)
        t1 = sec(beat + dur)
        notes.append({"t": round(t0, 4), "dur": round(max(0.12, t1 - t0 - 0.02), 4), "key": key, "vel": int(max(30, min(120, vel + rnd.randint(-4, 4)))), "hand": hand,
                      "beat": round(beat, 3), "beats": dur})

    for bar, name in enumerate(BARS):
        b0 = bar * 4
        root, fifth, third = CH[name]
        grow = 0 if bar < 4 else 8 if bar < 7 else -6                 # the second half is a little stronger, the last bar softer
        if bar < 4:                                                  # quarter notes: root, fifth, third, fifth
            for i, k in enumerate((root, fifth, third, fifth)):
                add(b0 + i, 1.0, k, 58 + (6 if i == 0 else 0) + grow, "L", 0.006)
        elif bar < 7:                                                # eighth notes: root, third, fifth, third ...
            tones = {"Fmaj7": CH["Fmaj7"], "Em7": CH["Em7"], "Dm7": CH["Dm7"]}[name]
            r, f, t = tones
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

    # the pedal: let go and press again just after every chord change, down to the end
    pedal = []
    for bar in range(8):
        b0 = bar * 4
        if bar:
            pedal.append((round(sec(b0) - 0.07, 4), 0))
        pedal.append((round(sec(b0) + 0.03, 4), 127))
    last_end = max(n["t"] + n["dur"] for n in notes)
    pedal.append((round(last_end + 1.6, 4), 0))

    chords = []
    for bar, name in enumerate(BARS):
        b0 = bar * 4
        if bar == 6:
            chords += [{"t0": round(sec(b0), 3), "t1": round(sec(b0 + 2), 3), "name": "Dm7"}, {"t0": round(sec(b0 + 2), 3), "t1": round(sec(b0 + 4), 3), "name": "G7sus4"}]
        else:
            chords.append({"t0": round(sec(b0), 3), "t1": round(sec(b0 + 4) if bar < 7 else last_end + 1.6, 3), "name": name})
    notes.sort(key=lambda n: (n["t"], n["key"]))
    duration = round(last_end + TAIL_S, 3)
    return {"title": TITLE, "bpm": BPM, "fps": FPS, "patch": PATCH, "range": [KEY_LO, KEY_HI], "lead_in": LEAD_IN_S, "duration": duration,
            "notes": notes, "pedal": pedal, "chords": chords}


def write_midi_file(perf, path):
    """The same notes straight in time (no breathing, no jitter), for a DAW."""
    from sampler.midi import write_midi
    out = [(n["beat"] + 0.0, n["beats"], n["key"], 80 if n["hand"] == "R" else 62) for n in perf["notes"]]
    pedal = []
    for bar in range(8):
        if bar:
            pedal.append((bar * 4 - 0.05, 0))
        pedal.append((bar * 4 + 0.03, 127))
    pedal.append((8 * 4 + 1.5, 0))
    write_midi(path, out, bpm=BPM, pedal_events=pedal)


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
    perf = compose()
    with open(os.path.join(a.out, "perf.json"), "w", encoding="utf-8") as f:
        json.dump(perf, f)
    write_midi_file(perf, os.path.join(a.out, "slow-summer.mid"))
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
    audio, stats = engine.render(played_notes(perf), patch=perf["patch"], tail_s=TAIL_S + 1.0)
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
    u = sub.add_parser("audio")
    u.add_argument("--perf", required=True)
    u.add_argument("--instrument", required=True)
    u.add_argument("--datasets", default="datasets")
    u.add_argument("--lufs", type=float, default=-14.0)
    a = ap.parse_args()
    {"compose": cmd_compose, "audio": cmd_audio}[a.cmd](a)


if __name__ == "__main__":
    main()
