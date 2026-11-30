"""Turn a groove from `*_grooves.py` (rhythm read from real loops with analysis/drum_patterns.py) into MIDI notes.

A groove is `{"bpm": N, "roles": {role: {"to": [(key, velocity_scale), ...] or "shaker", "rows": [str, ...], "spb": 4}}}`.
Each row is one bar: `spb` steps per beat (4 sixteenths by default, 12 for triplet rolls), a digit 1-9 for the loudness and `.`
for a rest. Rows repeat, so an eight-bar loop plays on from bar to bar.
"""

SHORT = {36: 0.2, 46: 0.3, 42: 0.08}        # note lengths in beats by key; others use `dur`


def groove_hits(rnd, groove, roles, bar0, bars, dur=0.12, jitter=0.006, shaker_keys=(54, 55), vel_floor=36, vel_step=10):
    """Notes `(start_beat, dur_beats, key, vel)` for some roles of a groove over `bars` bars starting at bar `bar0`."""
    out = []
    for bar in range(bar0, bar0 + bars):
        for role in roles:
            spec = groove["roles"][role]
            rows, spb = spec["rows"], spec.get("spb", 4)
            row = rows[(bar - bar0) % len(rows)]
            for step, ch in enumerate(row):
                if ch == ".":
                    continue
                vel = min(118, vel_floor + int(ch) * vel_step)
                t = bar * 4.0 + step * (1.0 / spb) + (next(rnd) - 0.5) * jitter
                keys = [(shaker_keys[step % 2], 1.0)] if spec["to"] == "shaker" else spec["to"]
                for key, scale in keys:
                    v = max(1, min(127, int(vel * scale + (next(rnd) - 0.5) * 6)))
                    out.append((max(t, 0.0), SHORT.get(key, dur), key, v))
    return out


def lcg(seed):
    state = seed
    while True:
        state = (1103515245 * state + 12345) % (2 ** 31)
        yield state / 2 ** 31
