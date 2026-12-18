"""Fingering and hand movement for the playing video (player/stage/fingering.js): every note gets a finger that is over its key when it starts,
chords get their fingers in the order of their notes, and the hand is never asked to move faster than a hand can.

The planner is plain JavaScript, so the tests run it under node on made-up passages (a scale, an arpeggio over two octaves, octave chords,
a quick alternation of a high repeated note with a melody underneath) and look at what it decided.
"""
import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "player" / "stage"

HARNESS = textwrap.dedent(
    """
    const F = require(process.argv[2]);
    const isBlack = (k) => [1, 3, 6, 8, 10].includes(k % 12);
    const whites = [], wIndex = new Map();
    for (let k = 36; k <= 96; k++) if (!isBlack(k)) { wIndex.set(k, whites.length); whites.push(k); }
    const pos = (k) => (isBlack(k) ? wIndex.get(k - 1) + 1 : wIndex.get(k) + 0.5);
    const ORDER = { R: ["thumb", "index", "middle", "ring", "pinky"], L: ["pinky", "ring", "middle", "index", "thumb"] };
    const passages = JSON.parse(process.argv[3]);
    const out = {};
    for (const [name, spec] of Object.entries(passages)) {
      const side = spec.side;
      const notes = spec.notes.map(([t, key, dur]) => ({ t, key, dur }));
      const off = F.offOf(side), r = F.plan(notes, { pos, side, order: ORDER[side], isBlack });
      let worst = 0, bad = 0;
      for (const n of notes) {
        const a = r.at(n.t), d = Math.abs(pos(n.key) - (a.c + off(n.slot) * a.sp));
        worst = Math.max(worst, d); if (d > 0.7) bad++;
      }
      // chords: fingers in the order of the notes (left to right on the screen)
      let chordOk = true;
      const byT = {};
      for (const n of notes) (byT[n.t.toFixed(3)] = byT[n.t.toFixed(3)] || []).push(n);
      for (const g of Object.values(byT)) { g.sort((a, b) => a.key - b.key); for (let i = 1; i < g.length; i++) if (g[i].slot <= g[i - 1].slot) chordOk = false; }
      // the hand's speed over the whole passage, in keys per second
      let vmax = 0, prev = r.at(0).c;
      for (let t = 0.01; t < notes[notes.length - 1].t + 1; t += 0.01) { const c = r.at(t).c; vmax = Math.max(vmax, Math.abs(c - prev) / 0.01); prev = c; }
      out[name] = { worst, bad, chordOk, vmax, hard: r.hard.length, fingers: [...new Set(notes.map((n) => n.finger))].length, allAssigned: notes.every((n) => n.finger && n.slot !== undefined) };
    }
    console.log(JSON.stringify(out));
    """
)


def scale(side, start, steps, dt):
    keys = [0, 2, 4, 5, 7, 9, 11, 12]
    ks = [start + k for k in keys] + [start + 12 + k for k in keys[1:]]
    ks = ks + ks[::-1][1:]
    return [[1 + i * dt, k, dt * 0.9] for i, k in enumerate(ks)]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FingeringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        passages = {
            "scale_right": {"side": "R", "notes": scale("R", 60, 15, 0.125)},
            "scale_left": {"side": "L", "notes": scale("L", 40, 15, 0.125)},
            "arpeggio_left": {"side": "L", "notes": [[1 + i * 0.25, k, 0.24] for i, k in enumerate([45, 52, 57, 64, 57, 52] * 4)]},
            "octave_chords": {"side": "R", "notes": [[1 + i * 0.5, k, 0.45] for i, c in enumerate([60, 65, 67, 62, 64]) for k in (c, c + 7, c + 12)]},
            "high_repeat": {"side": "R", "notes": [[1 + i * 0.1, k, 0.09] for i, k in enumerate([72, 79, 67, 79, 69, 79, 71, 79])]},
        }
        # the chords above are written as flat notes; give the three notes of a chord the same start
        passages["octave_chords"]["notes"] = [[1 + (i // 3) * 0.5, k, 0.45] for i, (_, k, _) in enumerate(passages["octave_chords"]["notes"])]
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "harness.js"
            script.write_text(HARNESS)
            r = subprocess.run(["node", str(script), str(STAGE / "fingering.js"), json.dumps(passages)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        cls.res = json.loads(r.stdout)

    def test_the_file_parses(self):
        r = subprocess.run(["node", "--check", str(STAGE / "fingering.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_every_note_gets_a_finger(self):
        for name, r in self.res.items():
            self.assertTrue(r["allAssigned"], name)

    def test_every_finger_is_over_its_key_when_the_note_starts(self):
        for name, r in self.res.items():
            self.assertEqual(r["bad"], 0, f"{name}: {r}")
            self.assertLess(r["worst"], 0.7, name)

    def test_chords_use_fingers_in_the_order_of_their_notes(self):
        for name, r in self.res.items():
            self.assertTrue(r["chordOk"], name)

    def test_the_hand_is_never_asked_for_an_impossible_speed(self):
        for name, r in self.res.items():
            self.assertEqual(r["hard"], 0, f"{name}: {r}")
            self.assertLess(r["vmax"], 45, name)

    def test_a_scale_uses_more_than_one_finger(self):
        self.assertGreaterEqual(self.res["scale_right"]["fingers"], 4)
        self.assertGreaterEqual(self.res["scale_left"]["fingers"], 4)


class FingeringWiringTests(unittest.TestCase):
    def test_the_capture_script_loads_the_planner_before_the_stage(self):
        cap = (STAGE / "capture.js").read_text()
        self.assertLess(cap.index("fingering.js"), cap.index('"stage.js"'))

    def test_the_stage_uses_the_planner(self):
        stage = (STAGE / "stage.js").read_text()
        self.assertIn("Fingering.plan(", stage)
        self.assertIn("pose, keyInfo", stage)               # the hooks the per-note audit uses


if __name__ == "__main__":
    unittest.main()
