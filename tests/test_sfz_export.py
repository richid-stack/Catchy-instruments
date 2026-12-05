"""The SFZ export against the reference engine's own choices.

No SFZ player is run here. A small reader of the written .sfz files (regions, group opcodes, the velocity curve points interpolated
linearly) answers, for every key and a set of velocities: which samples play, how far each is pitched, how loud each is, where it
starts and loops. That is compared with what the reference engine (audio-engine/sampler) chooses for the same note. So the files carry
the same mapping and levels; how a given SFZ player reads each opcode is still for a listening test in a real player.

    python3 -I tests/test_sfz_export.py [ClassName ...]
"""
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "audio-engine"))
sys.path.insert(0, str(ROOT / "exporters"))

from sampler.instrument import Instrument  # noqa: E402
import sfz_export  # noqa: E402

SR_A, SR_B = 44100, 22050


# ------------------------------------------------------------------------------------------------ a small SFZ reader
def parse_sfz(text):
    """-> (default_path, [region opcode dicts with the group's opcodes merged in])."""
    default_path, group, regions, section = "", {}, [], None
    for line in text.splitlines():
        line = line.split("//")[0].strip()
        if not line:
            continue
        m = re.match(r"<(\w+)>\s*(.*)$", line)
        if m:
            section, rest = m.group(1), m.group(2)
            if section == "group":
                group = {}
        else:
            rest = line
        # opcodes are name=value; a value may hold spaces when it is a sample path, which is why sample= goes last
        ops, pos = {}, 0
        pieces = list(re.finditer(r"(\w+)=", rest))
        for i, pm in enumerate(pieces):
            end = pieces[i + 1].start() if i + 1 < len(pieces) else len(rest)
            ops[pm.group(1)] = rest[pm.end():end].strip()
        if section == "control":
            default_path = ops.get("default_path", default_path)
        elif section == "group":
            group.update(ops)
        elif section == "region" and m:
            regions.append({**group, **ops})
    return default_path, regions


def vel_gain_db(region, vel):
    pts = sorted((int(k.split("_")[-1]), float(v)) for k, v in region.items() if k.startswith("amp_velcurve_"))
    xs = [0] + [p[0] for p in pts] + [127]
    ys = [0.0] + [p[1] for p in pts] + [pts[-1][1]]
    return 20.0 * math.log10(max(np.interp(vel, xs, ys), 1e-9))


def sfz_notes(regions, key, vel, sr_of):
    """What an SFZ player plays for (key, vel): { (sample, semitones, loop mode, loop start, loop end, offset): dB }."""
    out = {}
    for r in regions:
        if not (int(r["lokey"]) <= key <= int(r["hikey"]) and int(r["lovel"]) <= vel <= int(r["hivel"])):
            continue
        semis = key - int(r["pitch_keycenter"]) + float(r.get("tune", 0.0)) / 100.0
        sr = sr_of(r["sample"])
        loop = r.get("loop_mode", "no_loop")
        ident = (r["sample"], round(semis, 3), loop, int(r.get("loop_start", 0)), int(r.get("loop_end", 0)), int(r.get("offset", 0)))
        out[ident] = float(r.get("volume", 0.0)) + vel_gain_db(r, vel)
    return out


def engine_notes(inst, pid, key, vel, sr_of):
    """The same, from the reference engine: every zone any round robin could pick, for each layer of a stack."""
    p = inst.patches[pid]
    layers = [(p, 0, 0.0)] if not p.stack else [(inst.patches[l["patch"]], int(l.get("transpose", 0)), float(l.get("gain_db", 0.0))) for l in p.stack]
    head = (p.voice.get("gain_db", 0.0) if p.stack else 0.0) + p.output_db
    out = {}
    for lp, shift, g in layers:
        k = key + shift
        if not 0 <= k <= 127:
            continue
        lp.reset_round_robin()
        zones = []
        for _ in range(8):
            for z in lp.pick(k, vel):
                if z not in zones:
                    zones.append(z)
        v = lp.voice
        for z in zones:
            sr = sr_of(z["s"])
            curve = -v["dynamic_range_db"] * (1.0 - vel / 127.0) ** v["velocity_curve"]
            db = v["gain_db"] + z.get("g", 0.0) + curve - z.get("rl", 0.0) + g + head
            loop = "one_shot" if z.get("os") else ("loop_continuous" if z.get("loop") else "no_loop")
            ls = int(round(z["loop"][0] * sr)) if loop == "loop_continuous" else 0
            le = int(round(z["loop"][1] * sr)) if loop == "loop_continuous" else 0
            off = int(round(z.get("st", 0.0) * sr)) if z.get("st") else 0
            out[(z["s"], round(k - z["root"], 3), loop, ls, le, off)] = db
    return out


# ------------------------------------------------------------------------------------------------ the fixture
def tone(path, sr, seconds=1.2, hz=220.0):
    t = np.arange(int(sr * seconds)) / sr
    sf.write(path, (0.4 * np.sin(2 * np.pi * hz * t)).astype(np.float32), sr, subtype="PCM_16")


def zone(s, lk, hk, lv=1, hv=127, root=None, **kw):
    z = {"s": s, "lk": lk, "hk": hk, "lv": lv, "hv": hv, "root": root if root is not None else (lk + hk) / 2, "g": 0.0, "st": 0.0, "rl": 0.0}
    z.update(kw)
    return z


def voice(**kw):
    v = {"attack_s": 0.004, "release_s": 0.3, "gain_db": -3.0, "dynamic_range_db": 24.0, "velocity_curve": 1.6, "lowpass_hz": None,
         "highpass_hz": None, "loop_decay_s": None}
    v.update(kw)
    return v


def fixture(folder):
    os.makedirs(os.path.join(folder, "samples"))
    for n, sr in (("a", SR_A), ("b", SR_B), ("c", SR_A), ("d", SR_A), ("e", SR_A)):
        tone(os.path.join(folder, "samples", n + ".wav"), sr)
    S = lambda n: "samples/" + n + ".wav"
    patches = [
        {"id": "plain", "name": "Plain", "voice": voice(lowpass_hz=9000.0, highpass_hz=60.0), "zones": [
            zone(S("a"), 36, 47, 1, 63, 41.6, g=-1.5, rl=2.0, st=0.01), zone(S("b"), 36, 47, 64, 127, 41.4, g=0.5),
            zone(S("a"), 48, 59, 1, 127, 53.0)], "output_db": -1.0},
        {"id": "rr", "name": "Round robin", "voice": voice(), "zones": [
            zone(S("a"), 60, 60, 1, 127, 60, rr=[1, 3]), zone(S("b"), 60, 60, 1, 127, 60, rr=[2, 3]), zone(S("c"), 60, 60, 1, 127, 60, rr=[3, 3]),
            zone(S("d"), 62, 62, 1, 127, 62)]},
        {"id": "loop", "name": "Looped", "voice": voice(loop_decay_s=4.0), "zones": [
            zone(S("a"), 40, 52, 1, 127, 46.0, loop=[0.2, 0.8, 0.05]), zone(S("b"), 53, 64, 1, 127, 58.0, loop=[0.1, 0.5, 0.0])]},
        {"id": "shots", "name": "One shots", "voice": voice(), "zones": [
            zone(S("a"), 36, 36, 1, 127, 36, os=1, grp=1), zone(S("b"), 38, 38, 1, 127, 38, os=1, off_by=1),
            zone(S("c"), 42, 42, 1, 127, 42, os=1, grp=2, off_by=2)]},
        {"id": "mono", "name": "Mono", "voice": voice(mono=True, mono_release_s=0.05), "zones": [zone(S("a"), 24, 60, 1, 127, 42.0)]},
        {"id": "stack", "name": "Stack", "voice": voice(gain_db=1.5, mono=True, mono_release_s=0.06),
         "stack": [{"patch": "plain", "transpose": 0, "gain_db": -2.0}, {"patch": "loop", "transpose": -12, "gain_db": -5.5}], "zones": [],
         "output_db": -2.0},
    ]
    return {"format": "catchy-instrument/1", "name": "fixture", "default_patch": "plain", "patches": patches}


class SfzExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="sfz-test-")
        cls.man = fixture(cls.dir)
        # the reference engine takes a patch with a stack to have no zones; Instrument accepts that
        cls.inst = Instrument(cls.man)
        cls.out = os.path.join(cls.dir, "out")
        ex = sfz_export.Exporter(cls.man, cls.dir)
        os.makedirs(cls.out)
        ex.default_path = "../"
        cls.files = {}
        for p in cls.man["patches"]:
            text = ex.export(p["id"])
            with open(os.path.join(cls.out, p["id"] + ".sfz"), "w", encoding="utf-8") as fh:
                fh.write(text)
            cls.files[p["id"]] = text
        cls.sr = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def sr_of(self, path):
        return sf.info(os.path.join(self.dir, path)).samplerate

    def regions(self, pid):
        return parse_sfz(self.files[pid])[1]

    def test_every_key_and_velocity_plays_what_the_engine_plays(self):
        for pid in ("plain", "rr", "loop", "shots", "mono", "stack"):
            regions = self.regions(pid)
            zones = self.inst.patches[pid].zones
            kit = bool(zones) and all(z.get("os") for z in zones)       # a kit of one-shots is not stretched over unmapped keys
            for key in range(0, 128):
                if kit and key not in self.inst.patches[pid].by_key:
                    self.assertEqual(sfz_notes(regions, key, 64, self.sr_of), {}, f"{pid} key {key} should be silent")
                    continue
                for vel in (1, 12, 30, 48, 64, 80, 100, 127):
                    want = engine_notes(self.inst, pid, key, vel, self.sr_of)
                    got = sfz_notes(regions, key, vel, self.sr_of)
                    self.assertEqual(set(got), set(want), f"{pid} key {key} vel {vel}: different samples or pitch/loop/offset")
                    for ident in want:
                        self.assertAlmostEqual(got[ident], want[ident], delta=0.12, msg=f"{pid} key {key} vel {vel} {ident[0]} level")

    def test_the_velocity_curve_is_smooth_between_its_points(self):
        r = self.regions("plain")[0]
        v = self.man["patches"][0]["voice"]
        for vel in range(1, 128):
            want = -v["dynamic_range_db"] * (1.0 - vel / 127.0) ** v["velocity_curve"]
            self.assertAlmostEqual(vel_gain_db(r, vel), want, delta=0.12, msg=f"vel {vel}")

    def test_round_robins_take_turns_in_order(self):
        regs = [r for r in self.regions("rr") if r["lokey"] == "60" or int(r["lokey"]) <= 60 <= int(r["hikey"])]
        self.assertEqual([(r["seq_length"], r["seq_position"]) for r in regs if "seq_length" in r], [("3", "1"), ("3", "2"), ("3", "3")])
        self.assertEqual([r["sample"].split("/")[-1] for r in regs if "seq_length" in r], ["a.wav", "b.wav", "c.wav"])

    def test_loops_start_offsets_and_one_shots(self):
        looped = [r for r in self.regions("loop")]
        self.assertEqual(looped[0]["loop_mode"], "loop_continuous")
        self.assertEqual(int(looped[0]["loop_start"]), int(round(0.2 * SR_A)))
        self.assertEqual(int(looped[0]["loop_end"]), int(round(0.8 * SR_A)))
        self.assertEqual(looped[0]["loop_crossfade"], "0.05")
        self.assertEqual(int(looped[1]["loop_end"]), int(round(0.5 * SR_B)))          # the 22.05 kHz sample's own rate
        self.assertNotIn("loop_crossfade", looped[1])
        plain = self.regions("plain")
        self.assertEqual(int(plain[0]["offset"]), int(round(0.01 * SR_A)))
        self.assertTrue(all(r["loop_mode"] == "one_shot" for r in self.regions("shots")))

    def test_filters_envelope_and_fine_tuning(self):
        r = self.regions("plain")[0]
        self.assertEqual((r["fil_type"], r["cutoff"], r["fil2_type"], r["cutoff2"]), ("lpf_1p", "9000", "hpf_1p", "60"))
        self.assertEqual((r["ampeg_attack"], r["ampeg_release"]), ("0.004", "0.3"))
        self.assertEqual(r["pitch_keycenter"], "42")
        self.assertAlmostEqual(float(r["tune"]), (42 - 41.6) * 100, places=3)

    def test_choke_groups_and_mono_cuts(self):
        shots = self.regions("shots")
        self.assertEqual(shots[0]["group"], shots[1]["off_by"])                  # the first sound is cut by the second's group id
        self.assertEqual(shots[2]["group"], shots[2]["off_by"])
        self.assertIn("off_mode", shots[1])
        mono = self.regions("mono")[0]
        self.assertEqual(mono["group"], mono["off_by"])
        self.assertEqual(mono["off_time"], "0.05")
        stack = self.regions("stack")
        self.assertTrue(all(r["off_time"] == "0.06" and r["group"] == r["off_by"] for r in stack))
        self.assertEqual(len({r["group"] for r in stack}), 2)                    # one group per layer

    def test_a_sample_path_with_spaces_survives(self):
        text = "<control>\ndefault_path=../My Samples/\n<group>\n<region> lokey=0 hikey=127 lovel=1 hivel=127 pitch_keycenter=60 sample=Kick Drum/Big Kick 1.wav\n"
        path, regions = parse_sfz(text)
        self.assertEqual(path, "../My Samples/")
        self.assertEqual(regions[0]["sample"], "Kick Drum/Big Kick 1.wav")

    def test_the_command_line_writes_files_next_to_the_manifest(self):
        import json
        with open(os.path.join(self.dir, "instrument.json"), "w", encoding="utf-8") as fh:
            json.dump(self.man, fh)
        out = os.path.join(self.dir, "sfz")
        subprocess.run([sys.executable, "-I", str(ROOT / "exporters" / "sfz_export.py"), "--instrument", os.path.join(self.dir, "instrument.json"),
                        "--out", out, "--patches", "plain,stack"], check=True, capture_output=True)
        self.assertEqual(sorted(os.listdir(out)), ["plain.sfz", "stack.sfz"])
        with open(os.path.join(out, "plain.sfz"), encoding="utf-8") as fh:
            default_path = parse_sfz(fh.read())[0]
        self.assertEqual(os.path.normpath(os.path.join(out, default_path)), os.path.normpath(self.dir))


if __name__ == "__main__":
    unittest.main()
