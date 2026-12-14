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


class PieceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.perf = pv.compose()

    def hand(self, h):
        return [n for n in self.perf["notes"] if n["hand"] == h]

    def test_the_piece_is_the_same_every_time(self):
        self.assertEqual(json.dumps(self.perf, sort_keys=True), json.dumps(pv.compose(), sort_keys=True))

    def test_every_note_is_on_the_keyboard_that_is_drawn(self):
        lo, hi = self.perf["range"]
        self.assertEqual((lo, hi), (pv.KEY_LO, pv.KEY_HI))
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
        self.assertEqual([c["name"] for c in ch], ["Fmaj7", "Em7", "Dm7", "Cmaj7", "Fmaj7", "Em7", "Dm7", "G7sus4", "Cadd9"])

    def test_the_last_chord_rings_out_before_the_end(self):
        last = max(n["t"] + n["dur"] for n in self.perf["notes"])
        self.assertGreaterEqual(self.perf["duration"] - last, 2.5)
        self.assertLess(self.perf["duration"], 45)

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
