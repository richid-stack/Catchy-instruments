"""The 3D hands of the playing video: the code is well formed, the flat hands remain the fallback, and (when a hand model is at hand) a rendered frame has hands in it.

The hand model itself is a Sketchfab download that lives in the private repo, not here, so the picture test only runs when
HANDS_GLB points at a rigged pair-of-hands .glb (and playwright, three and the test pack are installed).
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "player" / "stage"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Hands3DCodeTests(unittest.TestCase):
    def test_the_module_parses(self):
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d) / "hands3d.mjs"          # an ES module: the .mjs name makes node read it as one on every version
            copy.write_text((STAGE / "hands3d.js").read_text())
            r = subprocess.run(["node", "--check", str(copy)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_stage_and_capture_scripts_still_parse(self):
        for f in ("stage.js", "capture.js"):
            r = subprocess.run(["node", "--check", str(STAGE / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class Hands3DStructureTests(unittest.TestCase):
    def setUp(self):
        self.hands = (STAGE / "hands3d.js").read_text()
        self.stage = (STAGE / "stage.js").read_text()
        self.capture = (STAGE / "capture.js").read_text()

    def test_the_hand_spreads_and_reports_where_the_fingertips_are(self):
        self.assertIn("function spreadKnuckles", self.hands)          # a stretched hand: knuckles apart, thumb base out, lower
        self.assertIn("fs.tip = {", self.hands)                       # the real fingertip positions, for the per-note audit
        self.assertIn("S.skipDraw", self.hands)                       # the audit poses the hands without drawing them
        self.assertIn("azimuthThumb", self.hands)

    def test_the_module_offers_load_setup_and_render(self):
        self.assertIn("window.Hands3D = { load, setup, render", self.hands)
        self.assertIn("export { load, setup, render }", self.hands)

    def test_the_view_is_registered_with_the_flat_keyboard(self):
        # the shear is measured from the camera, so the keys (z = 0) must be put back where the flat keyboard is drawn
        self.assertIn("e[13] += shearY * 2 / H * 3000", self.hands)

    def test_a_left_hand_is_the_right_hand_in_a_mirror(self):
        # the detailed model is one right hand: the left is posed as a right hand at the mirrored x, and the picture is flipped
        self.assertIn("function mirrored(hs)", self.hands)
        self.assertIn("g.scale(-1, 1)", self.hands)

    def test_the_shadow_falls_on_the_keys_not_on_the_screen(self):
        self.assertIn("shadowCam", self.hands)
        self.assertIn("overrideMaterial = S.blackMat", self.hands)

    def test_the_arm_leaves_the_picture_in_a_sleeve(self):
        self.assertIn("function addForearm", self.hands)

    def test_the_hands_are_not_random(self):
        self.assertNotIn("Math.random", self.hands)

    def test_the_stage_falls_back_to_the_flat_hands(self):
        self.assertIn("if (H3) drawHands3D(t); else for (const h of hands) drawHand(h, t);", self.stage)
        self.assertIn("window.Hands3D && window.Hands3D.ready", self.stage)

    def test_the_stage_gives_the_3d_hands_the_same_numbers_as_the_flat_ones(self):
        # one function decides where every finger is and what it does; both kinds of hand are drawn from it
        self.assertEqual(self.stage.count("function handPose("), 1)
        self.assertIn("handPose(hand, t)", self.stage)

    def test_capture_can_draw_the_3d_hands(self):
        for flag in ("--hands", "--three", "--shots", "--view", "--only"):
            self.assertIn(flag, self.capture)
        self.assertIn("swiftshader", self.capture)     # headless Chromium has no GPU: three.js renders in software

    def test_the_hand_model_is_not_in_the_repo(self):
        # CC-BY Sketchfab models stay in the private repo (with their credits); nothing like them is committed here
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
        self.assertEqual([f for f in tracked if f.lower().endswith((".glb", ".gltf"))], [])


@unittest.skipUnless(os.environ.get("HANDS_GLB") and os.environ.get("HANDS_PACK") and os.environ.get("HANDS_PERF"),
                     "set HANDS_GLB, HANDS_PACK and HANDS_PERF to render a frame")
class Hands3DPictureTests(unittest.TestCase):
    def test_a_frame_has_skin_coloured_hands_on_the_keys(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "f.png"
            env = dict(os.environ, NODE_PATH=subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip())
            r = subprocess.run(["node", str(STAGE / "capture.js"), "--perf", os.environ["HANDS_PERF"], "--pack", os.environ["HANDS_PACK"],
                                "--hands", os.environ["HANDS_GLB"], "--png", str(out), "--first", "300"],
                               capture_output=True, text=True, env=env, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            im = Image.open(out).convert("RGB")
            w, h = im.size
            skin = 0
            for y in range(int(h * 0.70), int(h * 0.92), 2):
                for x in range(0, w, 2):
                    R, G, B = im.getpixel((x, y))
                    if R > 120 and R > G + 20 and G > B and R < 235 and not (R > 235 and G > 225):   # warm brown/pink skin, not the ivory keys or the pink glow
                        skin += 1
            self.assertGreater(skin, 2500, "no hands in the picture")


if __name__ == "__main__":
    unittest.main()
