"""The nylon guitar model (long sampled notes made by physical modelling) and the guitar tab for the playing video."""
import json
import random
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for sub in ("instrument-builder", "audio-engine"):
    sys.path.insert(0, str(ROOT / sub))

import guitar_model as gm  # noqa: E402
import guitar_video as gv  # noqa: E402


class GuitarModelTests(unittest.TestCase):
    def test_every_note_is_in_tune_within_five_cents(self):
        for key in (40, 52, 59, 71, 84):
            y = gm.pluck(key, 76)
            f = gm.measure_f0(y[: int(1.5 * gm.SR)], gm.hz(key))
            cents = 1200 * np.log2(f / gm.hz(key))
            self.assertLess(abs(cents), 5.0, (key, cents))

    def test_notes_are_the_same_every_time_and_do_not_clip(self):
        a, b = gm.pluck(55, 76, rr=1), gm.pluck(55, 76, rr=1)
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, gm.pluck(55, 76, rr=0)))
        self.assertLessEqual(float(np.abs(a).max()), 1.0)

    def test_low_strings_ring_longer_than_high_ones(self):
        def t20(key):
            y = np.abs(gm.pluck(key, 76))
            env = np.maximum.accumulate(y[::-1])[::-1]
            win = int(0.05 * gm.SR)
            peak = env[: win].max()
            idx = np.nonzero(env < peak * 0.1)[0]
            return idx[0] / gm.SR if len(idx) else len(y) / gm.SR
        self.assertGreater(t20(40), t20(64))
        self.assertGreater(t20(64), 0.3)

    def test_the_instrument_file_covers_the_whole_range_in_three_layers(self):
        path = ROOT / "generated-instruments" / "shared" / "guitar-model" / "instrument.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        patch = [p for p in data["patches"] if p["id"] == "nylon"][0]
        for key in range(gm.KEY_LO, gm.KEY_HI + 1):
            for vel in (20, 70, 120):
                hit = [z for z in patch["zones"] if z["lk"] <= key <= z["hk"] and z["lv"] <= vel <= z["hv"]]
                self.assertTrue(hit, (key, vel))


def tab_of(path_notes):
    return gv.add_ring(gv.assign_fingers(gv.assign_strings(path_notes)))


def pattern(bars=6):
    notes, t = [], 1.3
    for _ in range(bars):
        for key in (40, 71, 67, 64, 67, 71, 45, 69, 66, 62, 66, 69):
            notes.append({"t": round(t, 3), "dur": 0.3, "key": key, "vel": 64})
            t += 0.33
    return notes


class GuitarTabTests(unittest.TestCase):
    def test_every_note_is_played_where_the_string_and_fret_give_its_pitch(self):
        for n in tab_of(pattern()):
            self.assertEqual(gv.OPEN[n["string"]] + n["fret"], n["key"])
            self.assertTrue(0 <= n["fret"] <= gv.MAX_FRET)
            self.assertTrue(0 <= n["finger"] <= 4)
            self.assertEqual(n["finger"] == 0, n["fret"] == 0)

    def test_the_hand_can_reach_a_chord_and_stays_low_when_it_can(self):
        ns = tab_of(pattern())
        self.assertLessEqual(max(n["fret"] for n in ns), 9)
        for ev in gv.events(ns):
            fretted = [n["fret"] for n in ev if n["fret"] > 0]
            if fretted:
                self.assertLessEqual(max(fretted) - min(fretted), gv.SPAN)

    def test_no_two_notes_of_one_event_share_a_string(self):
        ns = [{"t": 1.0, "dur": 1.0, "key": k, "vel": 70} for k in (40, 47, 52, 56, 59, 64)]
        tab_of(ns)
        self.assertEqual(len({n["string"] for n in ns}), 6)

    def test_a_string_rings_until_it_is_played_again(self):
        ns = tab_of(pattern())
        by = {}
        for n in sorted(ns, key=lambda x: x["t"]):
            by.setdefault(n["string"], []).append(n)
        for lst in by.values():
            for a, b in zip(lst, lst[1:]):
                self.assertLessEqual(a["t"] + a["ring"], b["t"] + 1e-6)
            self.assertLessEqual(lst[-1]["ring"], gv.RING_MAX_S + 1e-6)

    def test_pitches_outside_the_guitar_move_by_octaves(self):
        self.assertEqual(gv.fit_range(28), 40)
        self.assertEqual(gv.fit_range(100), 76)   # 17th fret of the high string is 81, so two octaves down from 100 is too far and one gives 88
        for k in range(20, 110):
            self.assertTrue(gv.OPEN[0] <= gv.fit_range(k) <= gv.OPEN[5] + gv.MAX_FRET)

    def test_the_tab_is_the_same_every_time(self):
        a = [(n["string"], n["fret"], n["finger"]) for n in tab_of(pattern())]
        b = [(n["string"], n["fret"], n["finger"]) for n in tab_of(pattern())]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
