"""The hand-model fetch workflow takes models from Sketchfab, so it must keep them private and never put a secret in a command line."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PATH = ROOT / ".github" / "workflows" / "fetch-sketchfab-hands.yml"


class SketchfabHandsWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import yaml
        except ImportError:
            raise unittest.SkipTest("PyYAML is not installed")
        cls.text = PATH.read_text(encoding="utf-8")
        cls.wf = yaml.safe_load(cls.text)
        cls.steps = cls.wf["jobs"]["hands"]["steps"]

    def test_only_started_by_hand_and_the_default_token_only_reads(self):
        triggers = self.wf.get("on", self.wf.get(True))
        self.assertEqual(set(triggers), {"workflow_dispatch"})
        self.assertEqual(self.wf["permissions"], {"contents": "read"})

    def test_results_go_to_the_private_repo_and_not_to_this_one(self):
        self.assertEqual(self.wf["env"]["PRIVATE_REPO"], "richid-stack/Game-Asset")
        put = [s for s in self.steps if "private repo" in s.get("name", "") and "hand-models" in s.get("name", "")][0]
        self.assertIn('git remote add origin "https://github.com/$PRIVATE_REPO.git"', put["run"])
        self.assertNotIn("upload-artifact", self.text)
        self.assertNotIn("git push origin HEAD:${{", self.text)

    def test_no_expression_is_written_inside_a_run_command(self):
        for s in self.steps:
            self.assertNotIn("${{", s.get("run", ""), s.get("name"))

    def test_both_private_repo_token_names_are_accepted(self):
        env = self.wf["jobs"]["hands"]["env"]
        self.assertIn("secrets.PRIVATE_REPO_TOKEN", env["PRIVATE_REPO_TOKEN"])
        self.assertIn("secrets.GAME_ASSET_TOKEN", env["PRIVATE_REPO_TOKEN"])
        self.assertIn("secrets.SKETCHFAB_TOKEN", env["SKETCHFAB_TOKEN"])

    def test_the_script_it_runs_exists_and_only_takes_open_licences(self):
        self.assertIn("scripts/sketchfab_hands.py", self.text)
        script = (ROOT / "scripts" / "sketchfab_hands.py").read_text(encoding="utf-8")
        self.assertRegex(script, r'ALLOWED = \{"cc0": "CC0", "by": "CC-BY", "by-sa": "CC-BY-SA"\}')


if __name__ == "__main__":
    unittest.main()
