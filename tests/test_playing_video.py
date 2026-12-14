"""The playing video: the piece is the same every time, two hands can really play it, and the stage code is well formed."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for sub in ("instrument-builder", "audio-engine"):
    sys.path.insert(0, str(ROOT / sub))

import playing_video as pv  # noqa: E402


class PieceTests:
    """Everything that must hold for every piece; the classes below say which piece."""
    piece = "slow-summer"
    chord_names = []

    @classmethod
    def setUpClass(cls):
        cls.perf = pv.PIECES[cls.piece]()

    def hand(self, h):
        return [n for n in self.perf["notes"] if n["hand"] == h]

    def test_the_piece_is_the_same_every_time(self):
        self.assertEqual(json.dumps(self.perf, sort_keys=True), json.dumps(pv.PIECES[self.piece](), sort_keys=True))

    def test_every_note_is_on_the_keyboard_that_is_drawn(self):
        lo, hi = self.perf["range"]
        self.assertEqual(self.perf["slug"], self.piece)
        for n in self.perf["notes"]:
            self.assertTrue(lo <= n["key"] <= hi, n)
            self.assertTrue(30 <= n["vel"] <= 120, n)
            self.assertGreater(n["dur"], 0.1)

    def test_the_hands_keep_to_their_own_side(self):
        left, right = self.hand("L"), self.hand("R")
        self.assertTrue(left and right)
        self.assertLess(max(n["key"] for n in left), min(n["key"] for n in right))

    def test_a_hand_never_holds_more_keys_than_it_has_room_for(self):
        for h in "LR":
            ns = self.hand(h)
            for n in ns:
                held = [m for m in ns if m["t"] <= n["t"] + 1e-6 < m["t"] + m["dur"]]
                self.assertLessEqual(len(held), 3, (h, n))
                self.assertLessEqual(max(m["key"] for m in held) - min(m["key"] for m in held), 9, (h, n))

    def test_a_hand_can_get_from_one_note_to_the_next_in_time(self):
        # no jump of more than an octave in less than a third of a second (the hand has to travel too)
        for h in "LR":
            ns = sorted(self.hand(h), key=lambda n: n["t"])
            for a, b in zip(ns, ns[1:]):
                self.assertFalse(abs(b["key"] - a["key"]) > 12 and b["t"] - a["t"] < 0.33, (h, a, b))

    def test_the_pedal_goes_down_then_up_in_turn_and_ends_up(self):
        pedal = self.perf["pedal"]
        self.assertEqual([v for _, v in pedal][:2], [127, 0])
        self.assertEqual(pedal[-1][1], 0)
        self.assertEqual(sorted(pedal), pedal)
        for (_, a), (_, b) in zip(pedal, pedal[1:]):
            self.assertNotEqual(a > 0, b > 0)

    def test_the_chords_follow_each_other_without_gaps(self):
        ch = self.perf["chords"]
        for a, b in zip(ch, ch[1:]):
            self.assertAlmostEqual(a["t1"], b["t0"], places=2)
        self.assertEqual([c["name"] for c in ch], self.chord_names)

    def test_the_last_chord_rings_out_before_the_end(self):
        last = max(n["t"] + n["dur"] for n in self.perf["notes"])
        self.assertGreaterEqual(self.perf["duration"] - last, 2.5)
        self.assertLess(self.perf["duration"], 70)

    def test_the_pedal_holds_a_note_that_ends_while_it_is_down(self):
        notes = pv.played_notes(self.perf)
        self.assertEqual(len(notes), len(self.perf["notes"]))
        longer = sum(1 for n, p in zip(self.perf["notes"], notes) if p.dur > n["dur"] + 1e-6)
        self.assertGreater(longer, 10)
        for n, p in zip(self.perf["notes"], notes):
            self.assertGreaterEqual(p.dur, n["dur"] - 1e-6)

    def test_the_midi_file_is_written(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "slow-summer.mid"
            pv.write_midi_file(self.perf, str(out))
            self.assertEqual(out.read_bytes()[:4], b"MThd")


class SlowSummerTests(PieceTests, unittest.TestCase):
    piece = "slow-summer"
    chord_names = ["Fmaj7", "Em7", "Dm7", "Cmaj7", "Fmaj7", "Em7", "Dm7", "G7sus4", "Cadd9"]


class SundayLightTests(PieceTests, unittest.TestCase):
    piece = "sunday-light"
    chord_names = ["Cadd9", "Em7", "Am7", "Fmaj7", "Cadd9", "Em7", "Am7", "Fmaj7", "G", "Fmaj7", "G", "Em7", "Am7", "Fmaj7", "Fm", "Cadd9", "G7sus4", "Cadd9"]

    def test_the_hook_opens_the_bars_with_the_same_long_short_rhythm(self):
        # the first notes of bars 1, 2, 3, 5, 6 and 7 are a long one then a short one: that is what makes the tune easy to sing back
        for bar in (0, 1, 2, 4, 5, 6, 12):
            right = sorted((n for n in self.perf["notes"] if n["hand"] == "R" and bar * 4 <= n["beat"] < bar * 4 + 4), key=lambda n: (n["beat"], n["key"]))
            self.assertEqual((right[0]["beats"], right[1]["beats"]), (1.5, 0.5), bar)

    def test_the_lift_is_played_in_pairs_of_notes(self):
        lift = [n for n in self.perf["notes"] if n["hand"] == "R" and 32 <= n["beat"] < 48]
        starts = sorted(n["beat"] for n in lift)
        self.assertGreaterEqual(sum(starts.count(b) == 2 for b in set(starts)), 10)

    def test_the_tune_has_its_bittersweet_chord(self):
        # bar 14: F minor, with the A flat (key 68) in the tune
        bar14 = [n for n in self.perf["notes"] if n["hand"] == "R" and 52 <= n["beat"] < 56]
        self.assertIn(68, [n["key"] for n in bar14])
        self.assertIn("Fm", [c["name"] for c in self.perf["chords"]])

    def test_the_tune_stays_inside_the_keyboard_with_room_for_the_hand(self):
        top = max(n["key"] for n in self.perf["notes"])
        self.assertLessEqual(top, self.perf["range"][1] - 2)


class ImportTests(unittest.TestCase):
    """Any piece can be played from a MIDI file; our own pieces make a fair test, because we know which hand plays what."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.truth = pv.compose_sunday_light()
        path = Path(cls.dir.name) / "x.mid"
        pv.write_midi_file(cls.truth, str(path))
        cls.imp = pv.from_midi(str(path), "Round trip", "round-trip", subtitle="a test")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_every_note_and_the_pedal_come_through(self):
        self.assertEqual(len(self.imp["notes"]), len(self.truth["notes"]))
        self.assertEqual(len(self.imp["pedal"]), len(self.truth["pedal"]))
        self.assertAlmostEqual(self.imp["bpm"], 72.0, places=1)
        self.assertEqual((self.imp["title"], self.imp["subtitle"]), ("Round trip", "a test"))

    def test_the_hands_are_told_apart_even_where_the_left_reaches_past_middle_c(self):
        truth = {(round(n["beat"], 2), n["key"]): n["hand"] for n in self.truth["notes"]}
        same = sum(1 for n in self.imp["notes"] if truth.get((round(n["beat"], 2), n["key"])) == n["hand"])
        self.assertGreaterEqual(same / len(self.imp["notes"]), 0.98)

    def test_the_first_note_comes_after_the_lead_in(self):
        self.assertAlmostEqual(min(n["t"] for n in self.imp["notes"]), pv.LEAD_IN_S, delta=0.02)

    def test_the_keyboard_holds_every_note_and_starts_and_ends_on_white_keys(self):
        lo, hi = self.imp["range"]
        self.assertTrue(all(lo < n["key"] < hi for n in self.imp["notes"]))
        self.assertNotIn(lo % 12, (1, 3, 6, 8, 10))
        self.assertNotIn(hi % 12, (1, 3, 6, 8, 10))
        self.assertGreaterEqual(sum(1 for k in range(lo, hi + 1) if k % 12 not in (1, 3, 6, 8, 10)), 22)

    def test_it_is_the_same_every_time_and_exact_when_asked(self):
        again = pv.from_midi(str(Path(self.dir.name) / "x.mid"), "Round trip", "round-trip", subtitle="a test")
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps(self.imp, sort_keys=True))
        exact = pv.from_midi(str(Path(self.dir.name) / "x.mid"), "Round trip", "round-trip", humanize=False)
        beats = {round(n["beat"], 2) for n in exact["notes"]}
        self.assertTrue(all(abs(n["t"] - pv.LEAD_IN_S - n["beat"] * 60 / 72) < 0.02 for n in exact["notes"] if n["beat"] in beats and n["beat"] < 1))

    def test_the_chords_are_named_from_what_is_sounding(self):
        w = [0.0] * 12
        for pc in (0, 4, 7):
            w[pc] = 1.0
        self.assertEqual(pv.name_chord(w, 0), "C")
        w = [0.0] * 12
        for pc in (9, 0, 4, 7):
            w[pc] = 1.0
        self.assertEqual(pv.name_chord(w, 9), "Am7")
        self.assertEqual(pv.name_chord([0.0] * 12, 0), "")
        self.assertEqual(pv.name_chord([1.0] * 12, 0), "")           # everything at once says nothing
        names = [c["name"] for c in self.imp["chords"]]
        self.assertGreaterEqual(sum(1 for n in names if n[0] in "CEAFG"), len(names) - 1)


    def test_a_part_of_a_file_can_be_played_faster_and_with_the_pedal_made_for_it(self):
        from sampler.midi import write_midi
        notes = [(0.0, 1.0, 48, 90, 0), (1.0, 1.0, 72, 90, 1), (2.0, 1.0, 52, 90, 0), (3.0, 1.0, 74, 90, 1), (4.0, 1.0, 48, 90, 0), (6.0, 1.0, 50, 90, 0)]
        path = Path(self.dir.name) / "nopedal.mid"
        write_midi(str(path), notes, bpm=60.0)                         # one second a beat, two channels, flat dynamics, no pedal
        whole = pv.from_midi(str(path), "t", "t", humanize=False)
        self.assertEqual(whole["pedal"], [])
        self.assertEqual([n["hand"] for n in whole["notes"]], ["L", "R", "L", "R", "L", "L"])   # the channel with the higher notes is the right hand
        part = pv.from_midi(str(path), "t", "t", humanize=False, start=0.0, end=5.0, speed=2.0, auto_pedal=True)
        self.assertEqual(len(part["notes"]), 5)
        self.assertAlmostEqual(part["bpm"], 120.0, places=1)
        self.assertAlmostEqual(part["notes"][-1]["t"] - pv.LEAD_IN_S, 2.0, delta=0.02)
        downs = [t for t, v in part["pedal"] if v]
        self.assertEqual(len(downs), 3)                                # at the bass notes at 0 s, 1 s (the 52) and 2 s (the 48); the 74 and 72 belong to the right hand
        self.assertEqual(part["pedal"][-1][1], 0)
        louder = shaped = pv.from_midi(str(path), "t", "t")
        right = [n["vel"] for n in shaped["notes"] if n["hand"] == "R"]
        left = [n["vel"] for n in shaped["notes"] if n["hand"] == "L"]
        self.assertGreater(min(right), max(left))                      # flat dynamics become melody over accompaniment
        self.assertIsNotNone(louder)

    def test_with_the_pedal_a_hand_lets_go_of_the_bass_note_when_the_chord_comes(self):
        from sampler.midi import write_midi
        # a bass note written as three beats long, with a three-note chord over it: no hand holds keys three octaves apart
        notes = [(0.0, 3.0, 36, 90, 0), (1.0, 2.0, 60, 90, 0), (1.0, 2.0, 64, 90, 0), (1.0, 2.0, 67, 90, 0), (1.0, 2.0, 79, 90, 1),
                 (3.0, 3.0, 38, 90, 0), (4.0, 2.0, 62, 90, 0), (4.0, 2.0, 66, 90, 0), (4.0, 2.0, 69, 90, 0), (4.0, 2.0, 81, 90, 1)]
        path = Path(self.dir.name) / "bass.mid"
        write_midi(str(path), notes, bpm=60.0, pedal_events=[(0.0, 127), (2.9, 0), (3.0, 127), (5.9, 0)])
        perf = pv.from_midi(str(path), "t", "t", humanize=False)
        left = [n for n in perf["notes"] if n["hand"] == "L"]
        for n in left:
            held = [m for m in left if m["t"] <= n["t"] + 1e-6 < m["t"] + m["dur"]]
            self.assertLessEqual(max(m["key"] for m in held) - min(m["key"] for m in held), 9)
        bass = [n for n in left if n["key"] == 36][0]
        self.assertLess(bass["dur"], 1.2)                              # let go when the chord comes, not held for three beats
        self.assertGreater([n for n in left if n["key"] == 60][0]["dur"], 1.5)   # the chord itself keeps its length
        sounding = pv.played_notes(perf)
        self.assertGreater([p for p, n in zip(sounding, perf["notes"]) if n["key"] == 36][0].dur, 2.5)   # the pedal still lets it ring

    def test_a_wide_chord_in_one_hand_is_shared_with_the_other(self):
        notes = [{"t": 1.0, "dur": 1.0, "key": k, "vel": 80, "hand": "R"} for k in (57, 61, 78)] + [{"t": 3.0, "dur": 1.0, "key": k, "vel": 80, "hand": "R"} for k in (60, 64, 67)]
        pv.rebalance_hands(notes)
        self.assertEqual({n["key"]: n["hand"] for n in notes[:3]}, {57: "L", 61: "L", 78: "R"})
        self.assertTrue(all(n["hand"] == "R" for n in notes[3:]))      # a chord that fits one hand stays where it is

    def test_a_file_with_no_notes_is_refused(self):
        from sampler.midi import write_midi
        empty = Path(self.dir.name) / "empty.mid"
        write_midi(str(empty), [], bpm=100.0)
        with self.assertRaises(ValueError):
            pv.from_midi(str(empty), "x", "x")


class ScopeTests(unittest.TestCase):
    def test_the_scope_follows_a_tone_and_falls_after_it(self):
        sr = 44100
        t = np.arange(sr * 2) / sr
        tone = np.sin(2 * np.pi * 440 * t) * np.where(t < 1.0, 0.5, 0.0)
        s = pv.scope_frames(tone, sr, 30, 60)
        self.assertEqual(len(s["bands"]), 60)
        self.assertTrue(all(len(b) == 72 for b in s["bands"]))
        self.assertTrue(all(len(w) == 128 for w in s["wave"]))
        loud, quiet = int(np.argmax(s["bands"][10])), int(np.argmax(s["bands"][59]))
        self.assertGreater(s["bands"][10][loud], 0.3)
        self.assertLess(max(s["bands"][59]), 0.05)
        self.assertGreater(s["level"][10], 0.3)
        self.assertLess(s["level"][59], 0.01)
        self.assertIsNotNone(quiet)
        self.assertTrue(all(0 <= v <= 1 for b in s["bands"] for v in b))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class StageCodeTests(unittest.TestCase):
    def test_the_stage_and_the_capture_scripts_parse(self):
        for f in ("stage.js", "capture.js"):
            r = subprocess.run(["node", "--check", str(ROOT / "player" / "stage" / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_stage_never_strokes_the_canvas_edge(self):
        # the first version stroked the clip rectangle by mistake and drew a thin line around the picture
        src = (ROOT / "player" / "stage" / "stage.js").read_text()
        self.assertNotIn("g.clip(); g.stroke()", src)


if __name__ == "__main__":
    unittest.main()
