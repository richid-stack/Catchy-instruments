"""The guitar version of the playing video: from the notes of a MIDI file to a tab (which string and fret, which finger) and the data the
fretboard stage draws.

    python3 -I instrument-builder/playing_video.py compose --guitar --midi <file.mid> --title "<name>" --out <folder> [--patch nylon]

A MIDI file knows only pitches. A guitar can play most pitches in several places, so every note is given a string and a fret by looking
at the whole piece: the left hand should move little, stay within four frets, take open strings when it can, and not cut off a string that
is still ringing. Then every fretted note gets a finger (1 index to 4 little finger) so that the hand shifts as seldom as the notes ahead allow.

A guitar string rings on after the written length of the note (a classical player lets the notes run into each other), so every note also
gets `ring`: how long the engine lets it sound, until the same string is played again.
"""
import itertools
import random

OPEN = (40, 45, 50, 55, 59, 64)          # E2 A2 D3 G3 B3 E4, low string first (string 0 is the thickest)
MAX_FRET = 17
SPAN = 3                                  # one hand position holds frets hp .. hp+3, a finger on each
RING_MAX_S = 3.2
BEAM = 30                                 # assignments kept per chord while searching


def candidates(key):
    return [(s, key - OPEN[s]) for s in range(6) if 0 <= key - OPEN[s] <= MAX_FRET]


def fit_range(key):
    """A pitch the guitar cannot play moves by octaves into its range (E2 up to the 17th fret of the high string)."""
    while key < OPEN[0]:
        key += 12
    while key > OPEN[5] + MAX_FRET:
        key -= 12
    return key


def events(notes, gap=0.045):
    """Notes that start together (a chord, or a bass note with the melody) are one event; returns lists of notes in time order."""
    out, cur = [], []
    for n in sorted(notes, key=lambda x: (x["t"], x["key"])):
        if cur and n["t"] - cur[0]["t"] > gap:
            out.append(cur)
            cur = []
        cur.append(n)
    if cur:
        out.append(cur)
    return out


def _intra(assign):
    """Cost of one chord's way of being played: low positions, few fretted notes, a hand that can reach."""
    fretted = [f for _, f in assign if f > 0]
    cost = sum(0.4 + 0.12 * f for f in fretted)
    if fretted:
        span = max(fretted) - min(fretted)
        if span > SPAN:
            cost += 12.0 * (span - SPAN)
    return cost


def _pos(assign):
    fretted = [f for _, f in assign if f > 0]
    return min(fretted) if fretted else None


def assign_strings(notes):
    """Sets note["string"] (0 = low E) and note["fret"] on every note: the cheapest path through the whole piece (Viterbi over chords)."""
    evs = events(notes)
    layers = []
    for ev in evs:
        opts = []
        for combo in itertools.product(*[candidates(n["key"]) for n in ev]):
            if len({s for s, _ in combo}) < len(combo):
                continue
            opts.append((combo, _intra(combo)))
        if not opts:                                   # more notes than strings can take: drop the highest ones to the next chord's strings
            raise ValueError(f"cannot play {[n['key'] for n in ev]} on six strings")
        opts.sort(key=lambda o: o[1])
        layers.append(opts[:BEAM])
    best = [[c for _, c in layer] for layer in layers]
    back = [[-1] * len(layer) for layer in layers]
    for i in range(1, len(layers)):
        prev_ev, ev = evs[i - 1], evs[i]
        for b, (combo, intra) in enumerate(layers[i]):
            top_b = max(range(len(combo)), key=lambda k: ev[k]["key"])
            lows = []
            for a, (pcombo, _) in enumerate(layers[i - 1]):
                cost = best[i - 1][a] + intra
                pa, pb = _pos(pcombo), _pos(combo)
                if pa is not None and pb is not None:
                    move = abs(pb - pa)
                    cost += 0.45 * move + (1.0 if move > 5 else 0.0)
                for k, (s, _) in enumerate(combo):          # a string that is still ringing is cut off by the new note
                    for m, (ps, _) in enumerate(pcombo):
                        if ps == s and prev_ev[m]["t"] + prev_ev[m]["dur"] > ev[k]["t"] + 0.02:
                            cost += 4.0
                top_a = max(range(len(pcombo)), key=lambda k: prev_ev[k]["key"])
                cost += 0.25 * abs(combo[top_b][0] - pcombo[top_a][0])
                lows.append((cost, a))
            c, a = min(lows)
            best[i][b] = c
            back[i][b] = a
    idx = min(range(len(layers[-1])), key=lambda b: best[-1][b])
    for i in range(len(layers) - 1, -1, -1):
        for n, (s, f) in zip(evs[i], layers[i][idx][0]):
            n["string"], n["fret"] = s, f
        idx = back[i][idx]
    return notes


def assign_fingers(notes, look_s=2.5, look_n=10):
    """Sets note["finger"] (0 open string, 1 to 4) and note["hp"] (the fret under the index finger, the hand's position) on every note."""
    evs = events(notes)
    hp = None
    for i, ev in enumerate(evs):
        fretted = [n for n in ev if n["fret"] > 0]
        if fretted:
            lo, hi = min(n["fret"] for n in fretted), max(n["fret"] for n in fretted)
            if hp is None or lo < hp or hi > hp + SPAN:
                ahead = [m["fret"] for e in evs[i + 1:i + 1 + look_n] for m in e if m["fret"] > 0 and m["t"] - ev[0]["t"] <= look_s]
                options = list(range(max(1, hi - SPAN), lo + 1)) or [lo]
                def score(h):
                    return sum(1 for f in ahead if h <= f <= h + SPAN) - 0.15 * abs(h - (hp if hp is not None else h)) - 0.02 * h
                hp = max(options, key=score)
        for n in ev:
            n["finger"] = 0 if n["fret"] == 0 else max(1, min(4, n["fret"] - hp + 1))
            n["hp"] = hp if hp is not None else 1
    return notes


def add_ring(notes, ring_max=RING_MAX_S):
    """How long each note sounds: it rings until the same string is played again (or ring_max), never shorter than its written length."""
    by_string = {}
    for n in sorted(notes, key=lambda x: x["t"]):
        by_string.setdefault(n["string"], []).append(n)
    for lst in by_string.values():
        for i, n in enumerate(lst):
            end = lst[i + 1]["t"] - 0.015 if i + 1 < len(lst) else n["t"] + ring_max
            n["ring"] = round(max(0.12, min(max(n["dur"], ring_max), end - n["t"])), 4)
    return notes


def shape_dynamics(notes):
    """A file made from a score has one loudness for every note: the melody (the highest note of a chord or beat) comes forward, the bass sits a little lower."""
    for ev in events(notes):
        top = max(n["key"] for n in ev)
        for n in ev:
            v = 58
            if len(ev) > 1 and n["key"] == top:
                v += 24
            elif len(ev) == 1 and n["key"] >= 60:
                v += 22
            elif n["key"] < 52:
                v += 6
            n["vel"] = v
    return notes


def from_midi_guitar(path, title, slug, subtitle="", patch="nylon", sound="Nylon guitar", humanize=True, chords=True, start=0.0, end=None, speed=1.0):
    from playing_video import FPS, LEAD_IN_S, TAIL_S, name_chord
    from sampler.midi import read_midi, notes_from_midi, _tick_to_seconds
    import math
    midi = read_midi(path)
    raw = [n for n in notes_from_midi(midi, pedal=False) if n.time >= start - 1e-6 and (end is None or n.time < end)]
    if not raw:
        raise ValueError("the MIDI file has no notes" + (" in that part" if start or end else ""))
    rnd = random.Random(11)
    first = raw[0].time
    shift = LEAD_IN_S - first / speed
    bpm = 60e6 / midi["tempos"][0][1] * speed
    flat = len({n.vel for n in raw}) <= 2

    def warp(t):
        return t + (0.04 * math.sin(2 * math.pi * (t - LEAD_IN_S) / 7.0) if humanize else 0.0)

    notes, moved = [], 0
    for n in raw:
        key = fit_range(n.key)
        moved += key != n.key
        dur = (min(n.dur, (end - n.time) if end is not None else n.dur)) / speed
        t = warp(n.time / speed + shift) + (rnd.uniform(-0.006, 0.006) if humanize else 0.0)
        notes.append({"t": round(max(0.05, t), 4), "dur": round(max(0.12, dur - 0.02), 4), "key": key, "vel": n.vel,
                      "beat": round(n.time * bpm / 60.0 / speed, 3)})
    assign_strings(notes)
    assign_fingers(notes)
    add_ring(notes)
    if flat:
        shape_dynamics(notes)
    if humanize:
        for n in notes:
            n["vel"] = int(max(30, min(120, n["vel"] + rnd.randint(-3, 3))))
    last_end = max(n["t"] + n["ring"] for n in notes)
    out = []
    if chords:
        win = 2 * 60.0 / bpm
        t = notes[0]["t"]
        while t < last_end:
            w, bass = [0.0] * 12, None
            for n in notes:
                a, b = max(n["t"], t), min(n["t"] + n["ring"], t + win)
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
    notes.sort(key=lambda n: (n["t"], n["key"]))
    return {"slug": slug, "title": title, "subtitle": subtitle, "instrument": "guitar", "tuning": list(OPEN), "bpm": round(bpm, 2), "fps": FPS,
            "patch": patch, "sound": sound, "range": [min(n["key"] for n in notes), max(n["key"] for n in notes)], "lead_in": LEAD_IN_S,
            "duration": round(last_end + TAIL_S, 3), "tail": TAIL_S, "notes": notes, "pedal": [], "chords": out, "transposed": moved}
