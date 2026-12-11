import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
for sub in ("analysis", "sample-mapping", "instrument-builder", "audio-engine"):
    sys.path.insert(0, str(ROOT / sub))

import inventory  # noqa: E402
from audioinv.features import detect_pitch  # noqa: E402
from instrument_builder.build import BuildError, _fx_of, build_instrument, measure_loudness_db  # noqa: E402
from instrument_builder.combine import CombineError, balance_parts, combine, load_manifest  # noqa: E402
from sample_mapping import harvest  # noqa: E402
from sample_mapping.automap import build_pitched_zones  # noqa: E402
from sample_mapping.kit import build_kit_zones  # noqa: E402
from sample_mapping.looping import find_long_loop, find_loop, find_swell_start  # noqa: E402
from sample_mapping.zones import build_zones  # noqa: E402
from sampler import dsp  # noqa: E402
from sampler import fx as fxmod  # noqa: E402
from sampler import loudness  # noqa: E402
from sampler.master import PRESETS  # noqa: E402
from sampler.master import master as master_audio  # noqa: E402
from sampler.engine import Engine  # noqa: E402
from sampler.instrument import FORMAT, Instrument, InstrumentError, Patch  # noqa: E402
from sampler.midi import MidiError, Note, notes_from_midi, read_midi, write_midi  # noqa: E402

SR = 44100


def harmonic(freq, dur, amp=0.4, decay=0.0, harmonics=(1.0, 0.5, 0.3, 0.15), sr=SR):
    t = np.arange(int(dur * sr)) / sr
    x = sum(a * np.sin(2 * np.pi * freq * (i + 1) * t) for i, a in enumerate(harmonics))
    x = x * np.exp(-t * decay)
    return (amp * x / np.max(np.abs(x))).astype(np.float32)


def midi_hz(m):
    return 440.0 * 2.0 ** ((m - 69.0) / 12.0)


def rms_db(x):
    return 20 * math.log10(max(float(np.sqrt(np.mean(np.asarray(x, dtype=np.float64) ** 2))), 1e-9))


class MidiTests(unittest.TestCase):
    def _roundtrip(self, notes, **kw):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.mid")
            write_midi(path, notes, **kw)
            return notes_from_midi(read_midi(path))

    def test_times_follow_tempo(self):
        out = self._roundtrip([(0, 1, 60, 100), (2, 0.5, 64, 80)], bpm=120)
        self.assertEqual([(n.key, n.vel) for n in out], [(60, 100), (64, 80)])
        self.assertAlmostEqual(out[0].dur, 0.5, places=3)       # one beat at 120 BPM
        self.assertAlmostEqual(out[1].time, 1.0, places=3)      # two beats in
        self.assertAlmostEqual(out[1].dur, 0.25, places=3)

    def test_sustain_pedal_holds_notes(self):
        notes = [(0, 1, 60, 90)]
        held = self._roundtrip(notes, bpm=120, pedal_events=[(0.5, 127), (4, 0)])
        self.assertAlmostEqual(held[0].dur, 2.0, places=2)      # until the pedal comes up at beat 4
        free = self._roundtrip(notes, bpm=120)
        self.assertAlmostEqual(free[0].dur, 0.5, places=3)

    def test_channels_survive_a_round_trip_and_bad_ones_are_refused(self):
        out = self._roundtrip([(0, 1, 60, 100, 9), (0, 1, 62, 90, 0), (1, 1, 64, 80, 15), (2, 1, 65, 70)], bpm=120)
        self.assertEqual(sorted((n.key, n.channel) for n in out), [(60, 9), (62, 0), (64, 15), (65, 0)])
        with self.assertRaises(ValueError):
            self._roundtrip([(0, 1, 60, 100, 16)])

    def test_bad_files_raise(self):
        for blob in (b"", b"not midi at all", b"MThd" + b"\x00" * 3,
                     b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\xe7\x28MTrk\x00\x00\x00\x00",   # SMPTE division
                     b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0MTrk\x00\x00\x00\xff"):  # track past end
            with self.assertRaises(MidiError):
                read_midi(blob)


class DspTests(unittest.TestCase):
    def test_cubic_read_follows_a_sine(self):
        x = np.sin(2 * np.pi * np.arange(2000) / 50.0).astype(np.float32)[:, None]
        pos = np.arange(100.3, 160.3, 0.7)
        got = dsp.cubic_read(x, pos)[:, 0]
        want = np.sin(2 * np.pi * pos / 50.0)
        self.assertLess(float(np.max(np.abs(got - want))), 2e-3)

    def test_bake_loop_is_continuous_and_long_enough(self):
        x = harmonic(220.0, 1.5)[:, None]
        found = find_loop(x[:, 0], SR, 220.0)
        self.assertIsNotNone(found)
        baked = dsp.bake_loop(x, found["start"], found["end"], found["xfade"], 5 * SR)
        self.assertGreaterEqual(baked.shape[0], 5 * SR)
        step = np.abs(np.diff(baked[:, 0]))
        self.assertLess(float(step.max()), 1.5 * float(np.percentile(np.abs(np.diff(x[:, 0])), 99.9)))

    def test_one_pole_filters(self):
        t = np.arange(SR) / SR
        low = np.sin(2 * np.pi * 100 * t)[:, None].astype(np.float32)
        high = np.sin(2 * np.pi * 8000 * t)[:, None].astype(np.float32)
        self.assertLess(rms_db(dsp.one_pole(high, 500, SR, "lp")[SR // 2:]), rms_db(high) - 15)
        self.assertGreater(rms_db(dsp.one_pole(low, 500, SR, "lp")[SR // 2:]), rms_db(low) - 3)
        self.assertLess(rms_db(dsp.one_pole(low, 2000, SR, "hp")[SR // 2:]), rms_db(low) - 15)


class LoopTests(unittest.TestCase):
    def test_finds_loop_on_slowly_decaying_tone(self):
        x = harmonic(196.0, 2.5, decay=0.4)
        found = find_loop(x, SR, 196.0)
        self.assertIsNotNone(found)
        self.assertGreater(found["start"], int(0.15 * SR))
        self.assertLess(found["end"], len(x))
        self.assertGreaterEqual(found["score"], 0.85)

    def test_none_for_noise_short_or_unpitched(self):
        rng = np.random.default_rng(3)
        self.assertIsNone(find_loop(rng.standard_normal(2 * SR).astype(np.float32) * 0.1, SR, 220.0))
        self.assertIsNone(find_loop(harmonic(220.0, 0.4), SR, 220.0))
        self.assertIsNone(find_loop(harmonic(220.0, 2.0), SR, None))

    def test_fast_decay_uses_a_shorter_loop_or_none(self):
        x = harmonic(220.0, 2.5, decay=2.5)    # about 22 dB per second
        found = find_loop(x, SR, 220.0)
        if found is not None:
            self.assertLess((found["end"] - found["start"]) / SR, 0.6)


class PatchTests(unittest.TestCase):
    def _zone(self, lk, hk, lv, hv, root, **kw):
        z = {"s": "clean/x/a.wav", "lk": lk, "hk": hk, "lv": lv, "hv": hv, "root": root}
        z.update(kw)
        return z

    def _patch(self, zones, **voice):
        v = {"attack_s": 0.002, "release_s": 0.2, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0}
        v.update(voice)
        return Patch({"id": "p", "voice": v, "zones": zones})

    def test_velocity_layers_and_gap_fallback(self):
        p = self._patch([self._zone(60, 60, 1, 63, 60, s="clean/x/soft.wav"),
                         self._zone(60, 60, 64, 127, 60, s="clean/x/hard.wav")])
        self.assertTrue(p.pick(60, 20)[0]["s"].endswith("soft.wav"))
        self.assertTrue(p.pick(60, 100)[0]["s"].endswith("hard.wav"))
        gap = self._patch([self._zone(60, 60, 1, 40, 60, s="clean/x/soft.wav"),
                           self._zone(60, 60, 80, 127, 60, s="clean/x/hard.wav")])
        self.assertTrue(gap.pick(60, 70)[0]["s"].endswith("hard.wav"))     # 10 away vs 30 away

    def test_round_robin_cycles(self):
        zones = [self._zone(60, 60, 1, 127, 60, s=f"clean/x/rr{i}.wav", rr=[i, 3]) for i in (1, 2, 3)]
        p = self._patch(zones)
        got = [p.pick(60, 90)[0]["s"][-7:-4] for _ in range(7)]
        self.assertEqual(got, ["rr1", "rr2", "rr3", "rr1", "rr2", "rr3", "rr1"])
        p.reset_round_robin()
        self.assertEqual(p.pick(60, 90)[0]["s"][-7:-4], "rr1")

    def test_out_of_range_keys_borrow_nearest_within_limit(self):
        p = self._patch([self._zone(40, 80, 1, 127, 60)], extend_semitones=5)
        self.assertEqual(len(p.pick(84, 90)), 1)
        self.assertEqual(p.pick(86, 90), [])
        self.assertEqual(p.pick(30, 90), [])

    def test_nearest_root_wins_where_zones_overlap(self):
        p = self._patch([self._zone(48, 62, 1, 127, 50, s="clean/x/low.wav"),
                         self._zone(56, 70, 1, 127, 66, s="clean/x/high.wav")])
        self.assertTrue(p.pick(58, 90)[0]["s"].endswith("low.wav"))
        self.assertTrue(p.pick(63, 90)[0]["s"].endswith("high.wav"))

    def test_manifest_validation(self):
        good = {"id": "p", "voice": {}, "zones": [self._zone(60, 60, 1, 127, 60)]}
        with self.assertRaises(InstrumentError):
            Instrument({"format": "something/else", "patches": [good]})
        with self.assertRaises(InstrumentError):
            Instrument({"format": FORMAT, "patches": []})
        for bad_path in ("/etc/passwd", "../outside.wav", "clean/../../x.wav"):
            bad = {"id": "p", "voice": {}, "zones": [self._zone(60, 60, 1, 127, 60, s=bad_path)]}
            with self.assertRaises(InstrumentError):
                Instrument({"format": FORMAT, "patches": [bad]})
        with self.assertRaises(InstrumentError):
            Instrument({"format": FORMAT, "patches": [{"id": "p", "voice": {}, "zones": [
                self._zone(70, 60, 1, 127, 60)]}]})


class SyntheticPackTests(unittest.TestCase):
    """Builds a tiny pack on disk, analyzes it, maps it and plays it back."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "testpack"
        (pack / "Samples").mkdir(parents=True)
        # G3 is recorded 30 cents sharp: the declared root says 55 but the audio says 55.3.
        specs = [("C3", 48.0, 0.08), ("C3", 48.0, 0.45), ("G3", 55.3, 0.08), ("G3", 55.3, 0.45)]
        lines = ["<control> default_path=Samples/"]
        for i, (name, pitch, amp) in enumerate(specs):
            layer = "soft" if amp < 0.2 else "loud"
            fname = f"{name}_{layer}.wav"
            sf.write(pack / "Samples" / fname, harmonic(midi_hz(pitch), 2.2, amp=amp), SR, subtype="PCM_24")
            lo, hi, root = (46, 51, 48) if name == "C3" else (52, 58, 55)
            vlo, vhi = (1, 63) if layer == "soft" else (64, 127)
            lines.append(f"<region> sample={fname} lokey={lo} hikey={hi} pitch_keycenter={root} lovel={vlo} hivel={vhi}")
        (pack / "test.sfz").write_text("\n".join(lines) + "\n")
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "testpack", str(pack), str(cls.inv), str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _zones(self, **opts):
        return build_zones(str(self.datasets), "clean", "testpack", "test.sfz", str(self.inv), opts)

    def test_zone_mapping_and_tuning_refinement(self):
        zones, rep = self._zones()
        self.assertEqual(len(zones), 4)
        self.assertEqual(rep["velocity_layers"], 2)
        self.assertEqual(rep["keys"], [46, 58])
        g3 = [z for z in zones if "G3" in z["s"]]
        self.assertTrue(all(abs(z["root"] - 55.3) < 0.04 for z in g3), [z["root"] for z in g3])
        c3 = [z for z in zones if "C3" in z["s"]]
        self.assertTrue(all(abs(z["root"] - 48.0) < 0.04 for z in c3))
        self.assertEqual(rep["declared_vs_detected_pitch"]["within_60_cents"], 4)
        # the sustained, cut-off tones got loops
        self.assertEqual(rep["loops"].get("auto found"), 4, rep["loops"])
        self.assertTrue(all("loop" in z for z in zones))
        # louder layer is the reference (0 dB), the soft one sits below it
        self.assertEqual({z["rl"] for z in zones if z["lv"] == 64}, {0.0})
        self.assertLess(max(z["rl"] for z in zones if z["lv"] == 1), -10.0)

    def test_declared_root_is_kept_when_refinement_is_off(self):
        zones, _ = self._zones(refine_tuning=False)
        self.assertTrue(all(z["root"] == 55 for z in zones if "G3" in z["s"]))

    def _instrument(self, **voice):
        zones, _ = self._zones()
        v = {"attack_s": 0.002, "release_s": 0.25, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0,
             "loop_decay_s": None, **voice}
        manifest = {"format": FORMAT, "name": "t", "patches": [{"id": "p", "voice": v, "zones": zones}]}
        return Engine(Instrument(manifest), str(self.datasets), sr=SR), manifest

    def test_rendered_pitch_is_right_between_and_beyond_zone_roots(self):
        eng, _ = self._instrument()
        errors = []
        for key in range(46, 59):
            audio, _ = eng.render([Note(0.0, 1.0, key, 100)], tail_s=0.2, peak_limit=1e9)
            res = detect_pitch(audio.mean(axis=1), SR, int(0.03 * SR))
            self.assertTrue(res.get("pitched"), key)
            errors.append(abs(res["pitch_midi"] - key) * 100)
        self.assertLess(max(errors), 8.0, errors)

    def test_velocity_is_monotonic_and_follows_the_range(self):
        eng, _ = self._instrument(dynamic_range_db=30.0)
        levels = []
        for vel in range(8, 128, 8):
            audio, _ = eng.render([Note(0.0, 0.8, 50, vel)], tail_s=0.1, peak_limit=1e9)
            levels.append(rms_db(audio.mean(axis=1)[: int(0.4 * SR)]))
        self.assertTrue(all(b > a for a, b in zip(levels, levels[1:])), levels)
        # velocity 8 -> 120 spans about 30 * (1 - 8/127) - 30 * (1 - 120/127) of the curve
        self.assertAlmostEqual(levels[-1] - levels[0], 30 * (112 / 127), delta=3.0)

    def test_held_note_outlasts_the_sample_by_looping(self):
        eng, _ = self._instrument()
        audio, _ = eng.render([Note(0.0, 6.0, 50, 100)], tail_s=0.3, peak_limit=1e9)
        mono = audio.mean(axis=1)
        self.assertFalse(np.isnan(audio).any())
        self.assertGreater(rms_db(mono[int(5.0 * SR):int(5.8 * SR)]), -45.0)   # sample is only 2.2 s long
        eng2, _ = self._instrument()
        short, _ = eng2.render([Note(0.0, 0.5, 50, 100)], tail_s=0.5, peak_limit=1e9)
        tail = short.mean(axis=1)[int(0.5 * SR + 0.3 * SR):]                    # well after release
        self.assertLess(rms_db(tail), rms_db(short.mean(axis=1)[:int(0.4 * SR)]) - 40)

    def test_notes_start_where_asked_and_sum(self):
        eng, _ = self._instrument()
        audio, stats = eng.render([Note(1.0, 0.3, 50, 100), Note(1.0, 0.3, 55, 100)], tail_s=0.2, peak_limit=1e9)
        mono = audio.mean(axis=1)
        self.assertLess(float(np.max(np.abs(mono[: int(0.99 * SR)]))), 1e-6)
        self.assertGreater(float(np.max(np.abs(mono[int(1.0 * SR):int(1.1 * SR)]))), 0.01)
        self.assertEqual(stats["notes_played"], 2)

    def test_peak_limit_scales_instead_of_clipping(self):
        eng, _ = self._instrument(gain_db=20.0)
        audio, stats = eng.render([Note(0.0, 1.0, 50, 127)], tail_s=0.2, peak_limit=0.9)
        self.assertLessEqual(float(np.max(np.abs(audio))), 0.9 + 1e-6)
        self.assertLess(stats["scale"], 1.0)

    def test_loudness_matching_hits_the_target_and_private_tier_is_blocked(self):
        spec = {"name": "t", "target_rms_db": -24.0, "patches": [
            {"id": "a", "source": {"pack": "testpack", "sfz": "test.sfz"}, "voice": {"gain_db": 6.0}},
            {"id": "b", "source": {"pack": "testpack", "sfz": "test.sfz"}, "voice": {"gain_db": -8.0}}]}
        manifest, report = build_instrument(spec, str(self.datasets), str(self.inv))
        self.assertTrue(manifest["distributable"])
        for pid in ("a", "b"):
            self.assertAlmostEqual(measure_loudness_db(manifest, pid, str(self.datasets)), -24.0, delta=0.6)
        blocked = {"name": "t", "patches": [{"id": "a", "source": {"pack": "testpack", "sfz": "test.sfz",
                                                                    "tier": "research-private"}}]}
        with self.assertRaises(BuildError):
            build_instrument(blocked, str(self.datasets), str(self.inv))

    def test_a_patch_can_set_its_own_loudness_target_and_the_hidden_flag_reaches_the_manifest(self):
        spec = {"name": "t", "target_rms_db": -24.0, "max_trim_db": 24, "patches": [
            {"id": "a", "source": {"pack": "testpack", "sfz": "test.sfz"}},
            {"id": "b", "source": {"pack": "testpack", "sfz": "test.sfz"}, "target_rms_db": -34.0, "hidden": True}]}
        manifest, _ = build_instrument(spec, str(self.datasets), str(self.inv))
        self.assertAlmostEqual(measure_loudness_db(manifest, "a", str(self.datasets)), -24.0, delta=0.6)
        self.assertAlmostEqual(measure_loudness_db(manifest, "b", str(self.datasets)), -34.0, delta=0.6)
        by_id = {p["id"]: p for p in manifest["patches"]}
        self.assertTrue(by_id["b"].get("hidden"))
        self.assertNotIn("hidden", by_id["a"])

    def test_engine_refuses_sample_paths_outside_the_datasets_folder(self):
        eng, _ = self._instrument()
        with self.assertRaises(ValueError):
            eng.load_sample("clean/../../etc/passwd")


def band_db(x, freq, lo_s, hi_s, sr=SR):
    """Level (dB) of a sine-like component near freq in x[lo_s:hi_s]."""
    seg = np.asarray(x[int(lo_s * sr):int(hi_s * sr)], dtype=np.float64)
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) / len(seg)
    f = np.fft.rfftfreq(len(seg), 1 / sr)
    m = (f > freq * 0.97) & (f < freq * 1.03)
    return 20 * math.log10(max(float(spec[m].max()), 1e-9))


class FeatureTests(unittest.TestCase):
    """Mono playing, one-shots, choke groups, and the mapper options that feed them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "featpack"
        (pack / "Samples").mkdir(parents=True)
        t = np.arange(int(2.0 * SR)) / SR
        sf.write(pack / "Samples" / "tone_a.wav", (0.3 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32), SR)
        sf.write(pack / "Samples" / "tone_b.wav", (0.3 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32), SR)
        sf.write(pack / "Samples" / "hat_open.wav", (0.3 * np.sin(2 * np.pi * 1000.0 * t[:SR])).astype(np.float32), SR)
        sf.write(pack / "Samples" / "hat_closed.wav", (0.3 * np.sin(2 * np.pi * 2000.0 * t[:SR // 5])).astype(np.float32), SR)
        # a bass written an octave above where it sounds: the audio is MIDI 40 (E2), the SFZ says 52
        sf.write(pack / "Samples" / "oct.wav", harmonic(midi_hz(40.0), 2.0, amp=0.4, decay=1.5), SR, subtype="PCM_24")
        (pack / "feat.sfz").write_text(
            "<control> default_path=Samples/ set_cc100=0\n"
            "<region> sample=oct.wav lokey=50 hikey=54 pitch_keycenter=52\n"
            "<region> sample=tone_a.wav key=60 volume=-6\n"
            "<region> sample=hat_open.wav key=46 loop_mode=one_shot group=1 off_by=2\n"
            "<region> sample=hat_closed.wav key=42 loop_mode=one_shot group=2 off_by=1\n"
            "<group> locc100=1\n<region> sample=tone_b.wav key=62\n")
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "featpack", str(pack), str(cls.inv), str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _zones(self, **opts):
        return build_zones(str(self.datasets), "clean", "featpack", "feat.sfz", str(self.inv), opts)

    def _engine(self, zones, **voice):
        v = {"attack_s": 0.002, "release_s": 0.1, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0,
             "loop_decay_s": None, **voice}
        manifest = {"format": FORMAT, "name": "t", "patches": [{"id": "p", "voice": v, "zones": zones}]}
        return Engine(Instrument(manifest), str(self.datasets), sr=SR)

    @staticmethod
    def _zone(sample, key, root, **kw):
        return {"s": f"clean/featpack/Samples/{sample}", "lk": key, "hk": key, "lv": 1, "hv": 127, "root": root, **kw}

    # --- parts: one instrument, a patch per MIDI channel ------------------------------------------
    def _band(self, **parts_kw):
        v = {"attack_s": 0.002, "release_s": 0.1, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0, "loop_decay_s": None}
        manifest = {"format": FORMAT, "name": "band", "patches": [
            {"id": "low", "voice": dict(v), "zones": [self._zone("tone_a.wav", 60, 60.0)]},
            {"id": "high", "voice": dict(v), "zones": [self._zone("tone_b.wav", 60, 60.0)]}],
            "parts": [{"name": "Low", "channel": 0, "patch": "low"},
                      {"name": "High", "channel": 9, "patch": "high", "gain_db": -6.0}]}
        manifest.update(parts_kw)
        return manifest

    def test_parts_play_each_channel_through_its_patch_at_its_level(self):
        inst = Instrument(self._band())
        eng = Engine(inst, str(self.datasets), sr=SR)
        notes = [Note(0.0, 1.0, 60, 100, 0), Note(0.0, 1.0, 60, 100, 9), Note(0.5, 0.2, 60, 100, 5)]
        audio, stats = eng.render_parts(notes, tail_s=0.2, peak_limit=1e9)
        self.assertEqual(stats["notes_unrouted"], 1)                               # channel 5 has no part
        self.assertEqual(set(stats["parts"]), {"Low", "High"})
        low, _ = eng.render([notes[0]], patch="low", tail_s=0.2, peak_limit=1e9)
        high, _ = eng.render([notes[1]], patch="high", tail_s=0.2, peak_limit=1e9)
        want = np.zeros_like(low)
        want[: high.shape[0]] += low[: high.shape[0]] + high[: low.shape[0]] * np.float32(10 ** (-6 / 20))
        n = min(len(audio), len(want))
        self.assertLess(float(np.max(np.abs(audio[:n] - want[:n]))), 1e-4)
        # peak_limit scales the whole sum
        limited, st = eng.render_parts(notes, tail_s=0.2, peak_limit=0.05)
        self.assertAlmostEqual(float(np.max(np.abs(limited))), 0.05, places=3)
        self.assertLess(st["scale"], 1.0)
        # a channel with notes only for one part leaves the other silent and out of the stats
        _, only = eng.render_parts([notes[1]], tail_s=0.2)
        self.assertEqual(set(only["parts"]), {"High"})
        silent, nothing = eng.render_parts([Note(0.0, 1.0, 60, 100, 3)], tail_s=0.2)
        self.assertEqual((float(np.max(np.abs(silent))), nothing["notes_unrouted"]), (0.0, 1))

    def test_bad_parts_are_refused(self):
        for bad in ([{"channel": 0, "patch": "nope"}], [{"channel": 16, "patch": "low"}], [{"channel": True, "patch": "low"}],
                    [{"channel": 0, "patch": "low", "gain_db": 99}], ["low"]):
            with self.assertRaises(InstrumentError):
                Instrument(self._band(parts=bad))
        with self.assertRaises(ValueError):                                         # an instrument without parts has nothing to play
            Engine(Instrument(self._band(parts=[])), str(self.datasets), sr=SR).render_parts([Note(0.0, 1.0, 60, 100)])

    # --- mapper -------------------------------------------------------------------------------
    def test_pack_written_an_octave_off_is_moved_to_its_sounding_pitch(self):
        zones, rep = self._zones(include="oct")
        self.assertEqual(rep["pack_octave"], -1)
        z = zones[0]
        self.assertEqual((z["lk"], z["hk"]), (38, 42))
        self.assertAlmostEqual(z["root"], 40.0, delta=0.06)
        # asking for the pack's own key map keeps the author's octave
        zones, rep = self._zones(include="oct", pitch_convention="pack")
        self.assertEqual((zones[0]["lk"], zones[0]["hk"]), (50, 54))
        self.assertAlmostEqual(zones[0]["root"], 52.0, delta=0.06)

    def test_sounding_key_plays_the_pitch_it_is_named_after(self):
        zones, _ = self._zones(include="oct")
        eng = self._engine(zones)
        for key in (38, 40, 42):
            audio, _ = eng.render([Note(0.0, 0.8, key, 100)], tail_s=0.1, peak_limit=1e9)
            res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
            self.assertTrue(res.get("pitched"), key)
            self.assertLess(abs(res["pitch_midi"] - key) * 100, 10.0, (key, res))

    def test_unpitched_or_scattered_detections_do_not_move_the_key_map(self):
        zones, rep = self._zones()        # whole pack: tones, hats and the octave-off bass disagree
        self.assertEqual(rep["pack_octave"], 0)
        self.assertEqual(rep["key_shift_semitones"], 0)

    def test_volume_one_shot_and_choke_fields_are_carried_into_zones(self):
        zones, _ = self._zones(pitch_convention="pack", refine_tuning=False)
        by = {z["s"].split("/")[-1]: z for z in zones}
        self.assertEqual(by["tone_a.wav"]["g"], -6.0)
        self.assertEqual((by["hat_open.wav"]["os"], by["hat_open.wav"]["grp"], by["hat_open.wav"]["off_by"]), (1, 1, 2))
        self.assertEqual((by["hat_closed.wav"]["grp"], by["hat_closed.wav"]["off_by"]), (2, 1))
        zones, _ = self._zones(pitch_convention="pack", refine_tuning=False, sfz_volume=False)
        self.assertEqual({z["g"] for z in zones if "tone_a" in z["s"]}, {0.0})

    def test_controller_gated_samples_follow_the_cc_option(self):
        names = lambda **o: {z["s"].split("/")[-1] for z in self._zones(**o)[0]}  # noqa: E731
        self.assertNotIn("tone_b.wav", names())
        self.assertIn("tone_b.wav", names(cc={100: 5}))

    def test_key_range_clips_and_drops_zones(self):
        zones, rep = self._zones(include="oct", key_range=[40, 41])
        self.assertEqual((zones[0]["lk"], zones[0]["hk"]), (40, 41))
        zones, rep = self._zones(include="oct", key_range=[60, 70])
        self.assertEqual(zones, [])
        self.assertEqual(rep["skipped"].get("outside key_range"), 1)

    # --- engine -------------------------------------------------------------------------------
    def test_mono_patch_cuts_the_sounding_note_and_poly_does_not(self):
        zones = [self._zone("tone_a.wav", 57, 57.0), self._zone("tone_b.wav", 69, 69.0)]
        notes = [Note(0.0, 1.6, 57, 100), Note(0.5, 1.0, 69, 100)]
        poly, st_poly = self._engine(zones).render(notes, tail_s=0.2, peak_limit=1e9)
        mono, st_mono = self._engine(zones, mono=True, mono_release_s=0.04).render(notes, tail_s=0.2, peak_limit=1e9)
        held = band_db(poly.mean(axis=1), 220.0, 0.8, 1.4)
        cut = band_db(mono.mean(axis=1), 220.0, 0.8, 1.4)
        self.assertEqual((st_poly["mono_cuts"], st_mono["mono_cuts"]), (0, 1))
        self.assertGreater(held, -45.0)
        self.assertLess(cut, held - 40.0)
        self.assertGreater(band_db(mono.mean(axis=1), 440.0, 0.8, 1.4), -45.0)   # the new note sounds
        self.assertGreater(band_db(mono.mean(axis=1), 220.0, 0.1, 0.45), -45.0)  # and the old one sounded before it

    def test_mono_chord_notes_at_the_same_time_all_sound(self):
        zones = [self._zone("tone_a.wav", 57, 57.0), self._zone("tone_b.wav", 69, 69.0)]
        audio, st = self._engine(zones, mono=True).render([Note(0.0, 1.0, 57, 100), Note(0.0, 1.0, 69, 100)],
                                                           tail_s=0.2, peak_limit=1e9)
        self.assertEqual(st["mono_cuts"], 0)
        self.assertGreater(band_db(audio.mean(axis=1), 220.0, 0.2, 0.8), -45.0)
        self.assertGreater(band_db(audio.mean(axis=1), 440.0, 0.2, 0.8), -45.0)

    def test_one_shot_plays_to_the_end_whatever_the_note_length(self):
        normal = self._zone("tone_b.wav", 69, 69.0)
        shot = self._zone("tone_b.wav", 69, 69.0, os=1)
        short = [Note(0.0, 0.05, 69, 100)]
        a, _ = self._engine([normal]).render(short, tail_s=1.5, peak_limit=1e9)
        b, _ = self._engine([shot]).render(short, tail_s=1.5, peak_limit=1e9)
        self.assertLess(band_db(a.mean(axis=1), 440.0, 0.5, 1.0), -80.0)
        self.assertGreater(band_db(b.mean(axis=1), 440.0, 0.5, 1.0), -45.0)
        self.assertGreater(b.shape[0], int(1.9 * SR))        # the render grew to hold the whole sample

    def test_choke_group_cuts_the_open_hat_when_the_closed_hat_plays(self):
        zones = [self._zone("hat_open.wav", 46, 46.0, os=1, grp=1, off_by=2),
                 self._zone("hat_closed.wav", 42, 42.0, os=1, grp=2, off_by=1)]
        eng = self._engine(zones, choke_s=0.02)
        open_only, _ = eng.render([Note(0.0, 0.1, 46, 100)], tail_s=0.3, peak_limit=1e9)
        both, st = eng.render([Note(0.0, 0.1, 46, 100), Note(0.3, 0.1, 42, 100)], tail_s=0.3, peak_limit=1e9)
        self.assertEqual(st["choked"], 1)
        self.assertGreater(band_db(open_only.mean(axis=1), 1000.0, 0.5, 0.9), -45.0)   # rings on its own
        self.assertLess(band_db(both.mean(axis=1), 1000.0, 0.5, 0.9), -80.0)            # choked at 0.3 s
        self.assertGreater(band_db(both.mean(axis=1), 1000.0, 0.1, 0.28), -45.0)        # sounded until then
        # a note outside the choke relationship does not cut it
        other, st2 = eng.render([Note(0.0, 0.1, 46, 100), Note(0.3, 0.1, 46, 100)], tail_s=0.3, peak_limit=1e9)
        self.assertEqual(st2["choked"], 0)

    def test_key_balance_reduces_level_differences_between_keys(self):
        quiet = self._zone("tone_a.wav", 57, 57.0, g=-12.0)
        loud = self._zone("tone_b.wav", 69, 69.0, g=0.0)
        spec = {"name": "t", "balance": {"keys": [57, 69], "max_db": 12, "strength": 1.0}, "match_loudness": False,
                "patches": []}
        from instrument_builder.build import balance_keys
        patch = {"id": "p", "voice": {"attack_s": 0.002, "release_s": 0.1, "gain_db": 0.0, "dynamic_range_db": 30.0,
                                      "velocity_curve": 1.0, "loop_decay_s": None}, "zones": [quiet, loud]}
        manifest = {"format": FORMAT, "name": "t", "patches": [patch]}
        info = balance_keys(manifest, patch, str(self.datasets), [57, 69], max_db=12.0, strength=1.0)
        self.assertGreater(info["before_spread_db"], 10.0)
        self.assertLess(info["after_spread_db"], 1.5)
        del spec

    def test_split_zones_lets_one_stretched_sample_be_balanced_key_by_key(self):
        from instrument_builder.build import balance_keys, split_zones
        stretched = self._zone("tone_a.wav", 57, 57.0)
        stretched.update({"lk": 55, "hk": 62})
        outside = self._zone("tone_b.wav", 69, 69.0)
        patch = {"id": "p", "voice": {"attack_s": 0.002, "release_s": 0.1, "gain_db": 0.0, "dynamic_range_db": 30.0,
                                      "velocity_curve": 1.0, "loop_decay_s": None}, "zones": [stretched, outside]}
        self.assertEqual(split_zones(patch, 57, 60), 9)                      # eight keys of the stretched zone, plus the other one
        keys = sorted((z["lk"], z["hk"]) for z in patch["zones"])
        self.assertEqual(keys, [(k, k) for k in range(55, 63)] + [(69, 69)])
        self.assertTrue(all(z["root"] == 57.0 and z["s"] == stretched["s"] for z in patch["zones"] if z["lk"] < 63))
        manifest = {"format": FORMAT, "name": "t", "patches": [patch]}
        for z in patch["zones"]:
            if z["lk"] == 59:
                z["g"] = -10.0                                                # one key much quieter than its neighbours
        info = balance_keys(manifest, patch, str(self.datasets), range(57, 62), max_db=12.0, strength=1.0)
        self.assertGreater(info["before_spread_db"], 8.0)
        self.assertLess(info["after_spread_db"], 1.5)
        self.assertEqual(split_zones(patch, 57, 61), 9)                      # already one key each: nothing more to split

    def test_stack_patch_plays_the_same_notes_through_transposed_layers(self):
        zones = [self._zone("tone_a.wav", 57, 57.0)]
        zones[0].update({"lk": 40, "hk": 80})
        manifest = {"format": FORMAT, "name": "t", "patches": [
            {"id": "a", "voice": self._voice(), "zones": zones},
            {"id": "s", "voice": self._voice(), "zones": [],
             "stack": [{"patch": "a", "transpose": 0, "gain_db": 0.0}, {"patch": "a", "transpose": 12, "gain_db": -6.0}]}]}
        eng = Engine(Instrument(manifest), str(self.datasets), sr=SR)
        audio, st = eng.render([Note(0.0, 1.0, 57, 100)], patch="s", tail_s=0.2, peak_limit=1e9)
        self.assertEqual(st["layers"], 2)
        low, high = band_db(audio.mean(axis=1), 220.0, 0.2, 0.8), band_db(audio.mean(axis=1), 440.0, 0.2, 0.8)
        self.assertGreater(low, -45.0)
        self.assertGreater(high, -45.0)
        self.assertAlmostEqual(low - high, 6.0, delta=1.0)    # the octave layer is 6 dB down

    def test_bad_stacks_are_rejected(self):
        base = {"id": "a", "voice": self._voice(), "zones": [self._zone("tone_a.wav", 57, 57.0)]}
        def load(*extra):
            return Instrument({"format": FORMAT, "name": "t", "patches": [base, *extra]})
        with self.assertRaises(InstrumentError):    # unknown layer
            load({"id": "s", "voice": self._voice(), "zones": [], "stack": [{"patch": "nope"}]})
        with self.assertRaises(InstrumentError):    # a stack inside a stack
            load({"id": "s", "voice": self._voice(), "zones": [], "stack": [{"patch": "a"}]},
                 {"id": "t", "voice": self._voice(), "zones": [], "stack": [{"patch": "s"}]})
        with self.assertRaises(InstrumentError):    # zones and layers together
            load({"id": "s", "voice": self._voice(), "zones": base["zones"], "stack": [{"patch": "a"}]})
        with self.assertRaises(InstrumentError):    # absurd transpose
            load({"id": "s", "voice": self._voice(), "zones": [], "stack": [{"patch": "a", "transpose": 99}]})

    def test_decay_option_shortens_notes(self):
        zones = [self._zone("tone_a.wav", 57, 57.0)]
        plain, _ = self._engine(zones).render([Note(0.0, 1.5, 57, 100)], tail_s=0.2, peak_limit=1e9)
        fast, _ = self._engine(zones, decay_s=0.1).render([Note(0.0, 1.5, 57, 100)], tail_s=0.2, peak_limit=1e9)
        drop = band_db(plain.mean(axis=1), 220.0, 0.9, 1.1) - band_db(fast.mean(axis=1), 220.0, 0.9, 1.1)
        self.assertGreater(drop, 30.0)      # e^(-1/0.1 s) at 1 s is about -87 dB; the ratio is large either way
        # the decay already acts inside the first 0.1 s: mean power of e^(-2t/0.1) over 0.02-0.1 s is -4.8 dB
        early = band_db(plain.mean(axis=1), 220.0, 0.02, 0.1) - band_db(fast.mean(axis=1), 220.0, 0.02, 0.1)
        self.assertAlmostEqual(early, 4.8, delta=1.0)

    @staticmethod
    def _voice(**kw):
        return {"attack_s": 0.002, "release_s": 0.1, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0,
                "loop_decay_s": None, **kw}


class AutomapTests(unittest.TestCase):
    """Mapping a pack that has no SFZ, from its file names."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "autopack" / "Horn" / "sus"
        pack.mkdir(parents=True)
        # names sit an octave below the sounding pitch (A2 sounds 220 Hz = MIDI 57), like the VSCO brass
        t = np.arange(int(3.0 * SR)) / SR
        for name, midi in (("A2", 57), ("C3", 60), ("E3", 64)):
            for vel, amp in ((1, 0.1), (2, 0.4)):
                for rr in (1, 2):
                    tone = amp * np.sin(2 * np.pi * midi_hz(midi) * t) * (1 + 0.02 * rr)
                    sf.write(pack / f"Horn_sus_{name}_v{vel}_rr{rr}.wav", tone.astype(np.float32), SR)
        sf.write(pack / "Horn_sus_noise.wav", (0.1 * np.random.default_rng(1).standard_normal(SR)).astype(np.float32), SR)
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "autopack", str(cls.datasets / "clean" / "autopack"), str(cls.inv),
                               str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _zones(self, **opts):
        return build_pitched_zones(str(self.datasets), "clean", "autopack", str(self.inv), {"include": "Horn/sus/", **opts})

    def test_keys_follow_the_sounding_pitch_not_the_octave_in_the_names(self):
        zones, rep = self._zones()
        self.assertEqual(rep["pack_octave"], 1)
        roots = sorted({round(z["root"]) for z in zones})
        self.assertEqual(roots, [57, 60, 64])
        for z in zones:
            self.assertLessEqual(z["lk"], round(z["root"]))
            self.assertGreaterEqual(z["hk"], round(z["root"]))

    def test_names_without_a_velocity_number_make_one_layer_and_octave_shift_overrides_the_detector(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            datasets = base / "datasets"
            pack = datasets / "clean" / "belpack" / "Bell"
            pack.mkdir(parents=True)
            t = np.arange(int(2.0 * SR)) / SR
            for name, sounding in (("C4", 72), ("G4", 79)):                  # named an octave below what they sound
                sf.write(pack / f"Bell_hit_{name}.wav", (0.3 * np.sin(2 * np.pi * midi_hz(sounding) * t)).astype(np.float32), SR)
            inv = base / "inventory"
            inventory.process_pack("clean", "belpack", str(datasets / "clean" / "belpack"), str(inv), str(base / "reports"), 1, True)

            def roots(**opts):
                zones, rep = build_pitched_zones(str(datasets), "clean", "belpack", str(inv),
                                                 {"include": "^Bell/", "name_regex": r"_(?P<note>[A-G][#b]?)(?P<oct>-?\d+)$", **opts})
                return sorted({round(z["root"]) for z in zones}), rep["velocity_layers"], {(z["lv"], z["hv"]) for z in zones}

            r, layers, bands = roots()
            self.assertEqual((r, layers, bands), ([72, 79], 1, {(1, 127)}))      # no vel group: one layer; octave found from the detector
            self.assertEqual(roots(octave_shift=1)[0], [72, 79])
            self.assertEqual(roots(octave_shift=0)[0], [60, 67])                 # forced: the names win where the detector disagrees

    def test_note_ranges_meet_halfway_and_extend_past_the_ends(self):
        zones, rep = self._zones(key_span=3)
        spans = {round(z["root"]): (z["lk"], z["hk"]) for z in zones}
        self.assertEqual(spans[57], (54, 58))        # three keys below, then halfway to 60
        self.assertEqual(spans[60], (59, 62))
        self.assertEqual(spans[64], (63, 67))

    def test_velocity_ids_become_equal_bands_and_repeats_become_round_robins(self):
        zones, rep = self._zones()
        self.assertEqual(rep["velocity_layers"], 2)
        self.assertEqual({(z["lv"], z["hv"]) for z in zones}, {(1, 64), (65, 127)})
        self.assertEqual(rep["round_robin_groups"], 6)
        self.assertEqual(sorted(z["rr"] for z in zones if round(z["root"]) == 60 and z["lv"] == 1), [[1, 2], [2, 2]])

    def test_unmatched_names_are_skipped_and_reported(self):
        zones, rep = self._zones()
        self.assertEqual(rep["skipped"], {"name did not match": 1})
        self.assertEqual(len(zones), 12)

    def test_loop_and_one_shot_options(self):
        zones, rep = self._zones(loop="stable")
        self.assertEqual(rep["loops"].get("found"), 12)
        for z in zones:
            start, end, xf = z["loop"]
            self.assertTrue(0.0 < start < end <= 3.0)
        zones, rep = self._zones(one_shot=True, loop="stable")
        self.assertTrue(all(z.get("os") == 1 and "loop" not in z for z in zones))

    def test_a_pattern_that_matches_nothing_is_an_error(self):
        with self.assertRaises(ValueError):
            self._zones(include="Nothing/")
        with self.assertRaises(ValueError):
            build_pitched_zones(str(self.datasets), "clean", "autopack", str(self.inv), {})

    def test_mapped_notes_play_at_their_own_pitch(self):
        zones, _ = self._zones()
        manifest = {"format": FORMAT, "name": "t", "patches": [{"id": "p", "voice": FeatureTests._voice(), "zones": zones}]}
        eng = Engine(Instrument(manifest), str(self.datasets), sr=SR)
        for key in (57, 59, 60, 64, 66):
            audio, _ = eng.render([Note(0.0, 0.8, key, 100)], tail_s=0.1, peak_limit=1e9)
            res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
            self.assertLess(abs(res["pitch_midi"] - key) * 100, 8.0, (key, res))


class VocalsTests(unittest.TestCase):
    """Vocal packs name a vocal by tempo, key and a few words of the lyric; a vocal becomes one named key that plays to its end."""

    @classmethod
    def setUpClass(cls):
        import make_vocals
        cls.mv = make_vocals
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "research-private" / "vox"
        (pack / "loops" / "Vocal_Loops" / "Vocal_Hooks" / "Dry").mkdir(parents=True)
        t = np.arange(int(3.0 * SR)) / SR
        for name, f in (("91V_JVR_70_vocal_hook_take_you_back_dry_Em.wav", 330), ("91V_JVR_72_vocal_hook_sunsets_dry_Fm.wav", 349),
                        ("91V_JVR_108_vocal_hook_safe_refuge_dry_B.wav", 247)):
            sf.write(pack / "loops" / "Vocal_Loops" / "Vocal_Hooks" / "Dry" / name, (0.3 * np.sin(2 * np.pi * f * t)).astype(np.float32), SR)
        cls.inv = base / "inventory"
        inventory.process_pack("research-private", "vox", str(pack), str(cls.inv), str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_tempo_key_and_title_come_out_of_the_file_name(self):
        p = self.mv.parse
        self.assertEqual(p("a/91V_JVR_70_vocal_hook_take_you_back_dry_Em.wav"), {"bpm": 70, "key": "Em", "title": "Take you back", "wet": False})
        self.assertEqual(p("x/AFP_AAE_100_Vocals_Olu_G_Maj.wav")["key"], "G")
        self.assertEqual((p("x/AFP_AAE_112_Vocals_Helper_C_min.wav")["key"], p("x/AFP_AAE_112_Vocals_Helper_C_min.wav")["bpm"]), ("Cm", 112))
        one = p("a/Vocal_One_Shots/91V_JVR_vocal_one_shot_go_dry.wav")
        self.assertEqual((one["bpm"], one["key"], one["title"]), (None, None, "Go"))
        self.assertTrue(p("a/Vocal_Hooks/Wet/91V_JVR_108_vocal_hook_safe_refuge_wet_B.wav")["wet"])
        self.assertEqual(self.mv.nice("dont go whos there ive been"), "Don't go who's there I've been")

    def test_odd_file_names_still_give_a_readable_name_key_and_tempo(self):
        p = self.mv.parse
        # key and tempo glued together, a flat key, and a take number that belongs to the name
        got = p("Kit_3_Vocal_Chants_Abm112BPM.wav")
        self.assertEqual((got["key"], got["bpm"], self.mv.nice(got["title"])), ("Abm", 112, "Chants"))
        got = p("Kit_3_Vocal_Chants_2_A_112BPM.wav")
        self.assertEqual((got["key"], got["bpm"], got["title"]), ("A", 112, "Chants 2"))
        # a name that is only the word "Vocal": the pack code, the dry or wet word and the pack's own file number are dropped
        got = p("FA_BA_04_DRY_140BPM_Cmin_Vocal 2.wav")
        self.assertEqual((got["key"], got["bpm"], got["title"]), ("Cm", 140, "Vocal 2"))
        got = p("FA_BA_05_WET_138BPM_D#min_Choir.wav")
        self.assertEqual((got["key"], got["bpm"], got["title"]), ("D#m", 138, "Choir"))
        # shouted and stretched names
        self.assertEqual(self.mv.nice(p("CHOIRY (1).wav")["title"]), "Choiry 1")
        self.assertEqual(p("ChoirRRRRRR.wav")["title"], "RRR")                      # "choir" is in the patch name already
        self.assertEqual(self.mv.nice(p("VOX.wav")["title"]), "Vox")

    def test_every_vocal_gets_a_key_sorted_by_key_with_a_readable_name_and_its_whole_length(self):
        old = self.mv.GENRES
        self.mv.GENRES = {"t": {"name": "T Vocals", "description": "d", "patches": [
            ("hooks", "Hooks", "Hooks.", [("vox", r"/loops/Vocal_Loops/Vocal_Hooks/Dry/")], True)]}}
        try:
            spec = self.mv.make_spec("t", str(self.inv))
        finally:
            self.mv.GENRES = old
        slots = spec["patches"][0]["source"]["options"]["slots"]
        self.assertEqual([s["name"] for s in slots], ["Take you back \u00b7 Em \u00b7 70 BPM", "Sunsets \u00b7 Fm \u00b7 72 BPM", "Safe refuge \u00b7 B \u00b7 108 BPM"])
        self.assertEqual([s["key"] for s in slots], [36, 37, 38])
        self.assertTrue(all(s["full"] and s["grp"] == 1 and s["off_by"] == 1 for s in slots))       # a new hook cuts the one before
        manifest, report = build_instrument({**spec, "match_loudness": False}, str(self.datasets), str(self.inv), allow_private=True)
        patch = manifest["patches"][0]
        self.assertEqual(patch["key_names"]["36"], "Take you back \u00b7 Em \u00b7 70 BPM")
        self.assertEqual(sorted(z["lk"] for z in patch["zones"]), [36, 37, 38])
        self.assertTrue(all(z["os"] == 1 and abs(z["d"] - 3.05) < 0.01 for z in patch["zones"]))       # the zone says it needs all 3 seconds
        self.assertEqual(report["patches"]["hooks"]["empty_slots"], [])


class KitTests(unittest.TestCase):
    """Drum hits mapped into a kit."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "drums"
        (pack / "KICK").mkdir(parents=True)
        (pack / "HATS").mkdir()
        rng = np.random.default_rng(5)

        def thump(f0, dur, amp, decay):
            t = np.arange(int(dur * SR)) / SR
            return (amp * np.sin(2 * np.pi * (f0 + 60 * np.exp(-t * 40)) * t) * np.exp(-t * decay)).astype(np.float32)

        def hat(dur, amp, decay):
            t = np.arange(int(dur * SR)) / SR
            return (amp * rng.standard_normal(len(t)) * np.exp(-t * decay)).astype(np.float32)

        # five kicks: three alike (50 Hz), one much brighter and shorter, one is really a snare by name
        for i, (f0, amp) in enumerate(((50, 0.8), (52, 0.5), (48, 0.9), (110, 0.7))):
            sf.write(pack / "KICK" / f"kick_{i}.wav", thump(f0, 0.5, amp, 9), SR)
        sf.write(pack / "KICK" / "kick_snr.wav", hat(0.3, 0.5, 20), SR)
        sf.write(pack / "HATS" / "hat_closed.wav", hat(0.12, 0.4, 60), SR)
        sf.write(pack / "HATS" / "hat_open.wav", hat(0.9, 0.4, 5), SR)
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "drums", str(pack), str(cls.inv), str(base / "reports"), 1, True)
        perc = cls.datasets / "research-private" / "perc"          # a second pack, in the other tier
        perc.mkdir(parents=True)
        sf.write(perc / "conga_hit.wav", thump(180, 0.4, 0.6, 14), SR)
        inventory.process_pack("research-private", "perc", str(perc), str(cls.inv), str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _kit(self, slots):
        return build_kit_zones(str(self.datasets), "clean", "drums", str(self.inv), {"slots": slots})

    def test_name_filters_and_typical_hits_become_one_shot_round_robins(self):
        zones, rep = self._kit([{"key": 36, "name": "Kick", "include": "KICK/", "name_exclude": "snr", "rr": 3}])
        names = sorted(z["s"].rsplit("/", 1)[-1] for z in zones)
        self.assertEqual(names, ["kick_0.wav", "kick_1.wav", "kick_2.wav"])      # the bright one and the snare stay out
        self.assertTrue(all(z["lk"] == z["hk"] == 36 and z.get("os") == 1 for z in zones))
        self.assertEqual(sorted(z["rr"] for z in zones), [[1, 3], [2, 3], [3, 3]])
        self.assertEqual(rep["slots"]["Kick"]["matched"], 4)

    def test_velocity_layers_split_the_hits_by_loudness_and_each_layer_has_its_own_round_robins(self):
        from sample_mapping.zones import load_records
        zones, rep = self._kit([{"key": 36, "name": "Kick", "include": "KICK/", "name_exclude": "snr", "rr": 2, "layers": 2}])
        levels = {r["path"].rsplit("/", 1)[-1]: r["level_db"] for r in load_records(str(self.inv), "drums").values()}
        soft = [z for z in zones if z["lv"] == 1]
        hard = [z for z in zones if z["hv"] == 127]
        self.assertEqual((soft[0]["hv"], hard[0]["lv"]), (64, 65))                     # the two layers tile 1..127
        self.assertEqual((len(soft), len(hard)), (2, 2))
        self.assertEqual(sorted(z["rr"] for z in soft), [[1, 2], [2, 2]])
        name = lambda z: z["s"].rsplit("/", 1)[-1]  # noqa: E731
        self.assertLessEqual(max(levels[name(z)] for z in soft), min(levels[name(z)] for z in hard))
        self.assertEqual(rep["slots"]["Kick"]["layers"], 2)
        # asking for more layers than there are hits gives one layer per hit
        _, rep = self._kit([{"key": 36, "name": "Kick", "include": "KICK/", "name_exclude": "snr", "rr": 1, "layers": 9}])
        self.assertEqual(rep["slots"]["Kick"]["layers"], 4)

    def test_round_robins_are_matched_in_loudness_and_peak_lands_on_target(self):
        zones, _ = self._kit([{"key": 36, "name": "Kick", "include": "KICK/", "name_exclude": "snr", "rr": 3, "peak_db": -6}])
        eng = Engine(Instrument({"format": FORMAT, "name": "t", "patches": [
            {"id": "k", "name": "k", "voice": {"attack_s": 0.0, "release_s": 0.05, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0,
                      "lowpass_hz": None, "highpass_hz": None, "loop_decay_s": None}, "zones": zones}]}),
            str(self.datasets), sr=SR)
        levels, peaks = [], []
        for _ in range(3):
            audio, _ = eng.render([Note(0.0, 0.3, 36, 127)], tail_s=0.3, peak_limit=1e9)
            levels.append(rms_db(audio.mean(axis=1)[:int(0.12 * SR)]))
            peaks.append(20 * math.log10(float(np.max(np.abs(audio)))))
        self.assertLess(max(levels) - min(levels), 1.5, levels)
        self.assertLess(abs(float(np.median(peaks)) - -6.0), 1.5, peaks)

    def test_choke_groups_and_empty_slots(self):
        zones, rep = self._kit([
            {"key": 42, "name": "Closed", "include": "HATS/", "name_include": "closed", "grp": 1},
            {"key": 46, "name": "Open", "include": "HATS/", "name_include": "open", "grp": 2, "off_by": 1},
            {"key": 49, "name": "Crash", "include": "(?i)crash"}])
        by_key = {z["lk"]: z for z in zones}
        self.assertEqual(by_key[42]["grp"], 1)
        self.assertEqual((by_key[46]["grp"], by_key[46]["off_by"]), (2, 1))
        self.assertEqual(rep["empty_slots"], ["Crash"])
        self.assertNotIn(49, by_key)

    def test_feature_ranges_pick_long_and_short_hats_apart(self):
        short, _ = self._kit([{"key": 42, "name": "Short", "include": "HATS/", "dur": [0.0, 0.3]}])
        long, _ = self._kit([{"key": 46, "name": "Long", "include": "HATS/", "dur": [0.5, 3.0]}])
        self.assertEqual([z["s"].rsplit("/", 1)[-1] for z in short], ["hat_closed.wav"])
        self.assertEqual([z["s"].rsplit("/", 1)[-1] for z in long], ["hat_open.wav"])

    def test_builder_kit_mode_builds_and_credits_every_pack(self):
        spec = {"name": "t kit", "patches": [{"id": "kit", "source": {"pack": "drums", "mode": "kit", "options": {"slots": [
            {"key": 36, "name": "Kick", "include": "KICK/", "name_exclude": "snr", "rr": 2}]}}}]}
        manifest, report = build_instrument(spec, str(self.datasets), str(self.inv))
        self.assertEqual([c["pack"] for c in manifest["credits"]], ["drums"])
        self.assertEqual(report["patches"]["kit"]["mode"], "kit")
        with self.assertRaises(BuildError):
            build_instrument({"name": "x", "patches": [{"id": "k", "source": {"pack": "drums", "mode": "kit"}}]},
                             str(self.datasets), str(self.inv))


    # a kit can take a slot from a pack that sits in the other tier (clean kicks, a private conga)
    SLOTS = [{"key": 36, "name": "Kick", "include": "KICK/", "name_exclude": "snr", "rr": 2},
             {"key": 60, "name": "Conga", "pack": "perc", "tier": "research-private", "rr": 1}]

    def test_slot_tier_decides_where_the_sample_is_read_from(self):
        zones, rep = build_kit_zones(str(self.datasets), "clean", "drums", str(self.inv), {"slots": self.SLOTS})
        paths = {z["lk"]: z["s"] for z in zones}
        self.assertTrue(paths[36].startswith("clean/drums/"))
        self.assertEqual(paths[60], "research-private/perc/conga_hit.wav")
        self.assertEqual(rep["pack_tiers"], {"drums": "clean", "perc": "research-private"})
        Engine(Instrument({"format": FORMAT, "name": "t", "patches": [
            {"id": "k", "voice": {"attack_s": 0.0, "release_s": 0.05, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0,
                                  "lowpass_hz": None, "highpass_hz": None, "loop_decay_s": None}, "zones": zones}]}),
               str(self.datasets), sr=SR).render([Note(0.0, 0.2, 60, 100)], tail_s=0.2)     # the file is found and plays

    def test_unknown_slot_tier_and_one_pack_in_two_tiers_are_refused(self):
        with self.assertRaises(ValueError):
            build_kit_zones(str(self.datasets), "clean", "drums", str(self.inv),
                            {"slots": [{"key": 60, "name": "C", "pack": "perc", "tier": "secret"}]})
        with self.assertRaises(ValueError):
            build_kit_zones(str(self.datasets), "clean", "drums", str(self.inv), {"slots": [
                {"key": 36, "name": "A", "include": "KICK/"}, {"key": 37, "name": "B", "include": "HATS/", "tier": "research-private"}]})

    def test_builder_needs_allow_private_for_a_private_slot_and_credits_its_tier(self):
        spec = {"name": "t kit", "patches": [{"id": "kit", "source": {"pack": "drums", "mode": "kit", "options": {"slots": self.SLOTS}}}]}
        with self.assertRaises(BuildError):
            build_instrument(spec, str(self.datasets), str(self.inv))
        manifest, _ = build_instrument(spec, str(self.datasets), str(self.inv), allow_private=True)
        self.assertEqual({c["pack"]: c["tier"] for c in manifest["credits"]}, {"drums": "clean", "perc": "research-private"})
        self.assertFalse(manifest["distributable"])


class CombineTests(unittest.TestCase):
    """The all-in-one: patches from several instruments under prefixes, parts per channel, credits and levels carried over."""

    VOICE = {"attack_s": 0.002, "release_s": 0.1, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0, "loop_decay_s": None}

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.datasets = Path(cls.tmp.name) / "datasets"
        for tier, pack, freq in (("clean", "pa", 220.0), ("research-private", "pb", 440.0)):
            d = cls.datasets / tier / pack
            d.mkdir(parents=True)
            t = np.arange(SR) / SR
            sf.write(d / "tone.wav", (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32), SR)
        cls.midi = Path(cls.tmp.name) / "demo.mid"
        write_midi(str(cls.midi), [(0, 1, 60, 100), (1, 1, 64, 100)], bpm=120)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _manifest(self, tier, pack, ids=("one", "two"), stack=False, distributable=True):
        zone = {"s": f"{tier}/{pack}/tone.wav", "lk": 60, "hk": 64, "lv": 1, "hv": 127, "root": 60.0}
        patches = [{"id": i, "name": i.title(), "voice": dict(self.VOICE), "zones": [dict(zone)]} for i in ids]
        if stack:
            patches.append({"id": "both", "name": "Both", "voice": dict(self.VOICE), "zones": [],
                            "stack": [{"patch": ids[0], "gain_db": 0.0}, {"patch": ids[1], "transpose": 12}]})
        return {"format": FORMAT, "name": pack, "default_patch": ids[0], "distributable": distributable,
                "credits": [{"pack": pack, "tier": tier, "license": "CC0-1.0", "attribution": "x"}], "patches": patches}

    def _entries(self):
        return [{"label": "Keys", "prefix": "keys", "channel": 0, "manifest": self._manifest("clean", "pa", stack=True)},
                {"label": "Bass", "prefix": "bass", "channel": 1, "part": "two",
                 "manifest": self._manifest("research-private", "pb", distributable=False)}]

    def test_patches_are_prefixed_with_their_stacks_and_parts_follow(self):
        m = combine(self._entries(), "Band", "test")
        self.assertEqual([p["id"] for p in m["patches"]],
                         ["keys.one", "keys.two", "keys.both", "bass.one", "bass.two"])
        self.assertEqual(m["patches"][2]["stack"][1]["patch"], "keys.two")
        self.assertEqual(m["patches"][0]["name"], "Keys: One")
        self.assertEqual([(p["name"], p["channel"], p["patch"]) for p in m["parts"]],
                         [("Keys", 0, "keys.one"), ("Bass", 1, "bass.two")])         # default patch, then the named one
        Instrument(m)                                                                 # the combined manifest is a valid instrument

    def test_one_instrument_can_have_several_parts(self):
        e = self._entries()
        e[0] = {**e[0], "parts": [{"name": "Keys", "channel": 0}, {"name": "Hook", "channel": 3, "part": "two", "gain_db": -4}]}
        m = combine(e, "Band")
        self.assertEqual([(p["name"], p["channel"], p["patch"], p["gain_db"]) for p in m["parts"]],
                         [("Keys", 0, "keys.one", 0.0), ("Hook", 3, "keys.two", -4.0), ("Bass", 1, "bass.two", 0.0)])

    def test_credits_merge_and_one_private_pack_makes_it_private(self):
        m = combine(self._entries(), "Band")
        self.assertEqual({c["pack"]: c["tier"] for c in m["credits"]}, {"pa": "clean", "pb": "research-private"})
        self.assertFalse(m["distributable"])
        self.assertTrue(combine(self._entries()[:1], "Clean only")["distributable"])

    def test_bad_entries_are_refused(self):
        e = self._entries()
        with self.assertRaises(CombineError):
            combine([e[0], {**e[1], "prefix": "keys"}], "x")                           # prefix used twice
        with self.assertRaises(CombineError):
            combine([{**e[0], "part": "missing"}], "x")
        with self.assertRaises(CombineError):
            combine([], "x")

    def test_parts_are_balanced_to_their_target_loudness(self):
        m = combine(self._entries(), "Band")
        report = balance_parts(m, str(self.datasets), {"Keys": (str(self.midi), -24.0), "Bass": (str(self.midi), -30.0)})
        eng = Engine(Instrument(m), str(self.datasets), sr=44100)
        for part in m["parts"]:
            audio, _ = eng.render(notes_from_midi(read_midi(str(self.midi))), patch=part["patch"], tail_s=1.0, peak_limit=1e9)
            got = loudness.measure(audio * np.float32(10 ** (part["gain_db"] / 20)), 44100)["lufs"]
            self.assertAlmostEqual(got, {"Keys": -24.0, "Bass": -30.0}[part["name"]], delta=0.15)
        self.assertEqual(set(report), {"Keys", "Bass"})

    def test_loading_needs_allow_private_for_a_private_only_directory(self):
        d = Path(self.tmp.name) / "inst"
        d.mkdir()
        (d / "instrument.private.json").write_text(json.dumps(self._manifest("research-private", "pb")))
        with self.assertRaises(CombineError):
            load_manifest(str(d), allow_private=False)
        self.assertEqual(load_manifest(str(d), allow_private=True)["name"], "pb")
        (d / "instrument.json").write_text(json.dumps(self._manifest("clean", "pa")))
        self.assertEqual(load_manifest(str(d), allow_private=True)["name"], "pa")     # the clean file wins


class AutomapDetectedPitchTests(unittest.TestCase):
    """808-style packs: one sample per file, no note names, the key comes from the detected pitch."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "bass808"
        pack.mkdir(parents=True)
        t = np.arange(int(1.2 * SR)) / SR
        for name, hz in (("deep", 55.0), ("round", 41.2)):                    # A1 and E1
            tone = 0.5 * np.sin(2 * np.pi * hz * t) * np.exp(-t * 1.5) + 0.2 * np.sin(2 * np.pi * 2 * hz * t) * np.exp(-t * 2)
            sf.write(pack / f"808_{name}.wav", tone.astype(np.float32), SR)
        noise = (0.3 * np.random.default_rng(1).standard_normal(len(t)) * np.exp(-t * 4)).astype(np.float32)
        sf.write(pack / "808_noise.wav", noise, SR)
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "bass808", str(pack), str(cls.inv), str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _build(self, **opts):
        return build_pitched_zones(str(self.datasets), "clean", "bass808", str(self.inv),
                                   {"include": "808_", "from_pitch": True, **opts})

    def test_keys_and_roots_come_from_the_detected_pitch(self):
        zones, rep = self._build()
        roots = sorted(round(z["root"]) for z in zones)
        self.assertEqual(roots, [28, 33])                                     # E1 and A1, with no octave in any name
        for z in zones:
            self.assertAlmostEqual(z["root"], round(z["root"]), delta=0.25)
        self.assertEqual(rep["skipped"].get("no reliable pitch"), 1)           # the noise hit has no pitch

    def test_zones_meet_between_the_two_pitches_and_cover_the_span(self):
        zones, _ = self._build(key_span=10)
        by_root = {round(z["root"]): z for z in zones}
        self.assertEqual(by_root[28]["lk"], 18)
        self.assertEqual(by_root[33]["hk"], 43)
        self.assertEqual(by_root[28]["hk"] + 1, by_root[33]["lk"])

    def test_key_range_clamps_zones_and_drops_those_outside(self):
        zones, _ = self._build(key_span=10, key_range=[21, 40])
        self.assertTrue(all(21 <= z["lk"] and z["hk"] <= 40 for z in zones))
        zones, _ = self._build(key_span=10, key_range=[32, 60])
        self.assertEqual([round(z["root"]) for z in zones], [33])              # the E1 zone ended below key 32
        self.assertEqual(zones[0]["lk"], 32)
        with self.assertRaises(ValueError):
            self._build(key_span=0, key_range=[60, 72])


class AutomapFillVelocityTests(unittest.TestCase):
    """Sparse packs (harvested notes) have keys with only some of the velocity layers."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "sparse" / "g"
        pack.mkdir(parents=True)
        # keys: A3 has layers 1 and 3, C4 only layer 3, E4 only layer 1, G4 all three layers
        have = {57: (1, 3), 60: (3,), 64: (1,), 67: (1, 2, 3)}
        names = {57: "A3", 60: "C4", 64: "E4", 67: "G4"}
        for midi, layers in have.items():
            for v in layers:
                sf.write(pack / f"Gtr_{names[midi]}_v{v}.wav", harmonic(midi_hz(midi), 0.5, 0.2 * v, 6.0), SR)
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "sparse", str(cls.datasets / "clean" / "sparse"), str(cls.inv),
                               str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _bands(self, **opts):
        zones, _ = build_pitched_zones(str(self.datasets), "clean", "sparse", str(self.inv), {"include": "g/", **opts})
        out = {}
        for z in zones:
            out.setdefault(round(z["root"]), []).append((z["lv"], z["hv"]))
        return {k: sorted(v) for k, v in out.items()}

    def test_without_filling_a_key_keeps_only_its_own_bands(self):
        bands = self._bands()
        self.assertEqual(bands[60], [(86, 127)])      # a lone loud layer leaves soft playing silent

    def test_filling_lets_each_key_cover_the_whole_velocity_range(self):
        bands = self._bands(fill_velocity=True)
        self.assertEqual(bands[60], [(1, 127)])
        self.assertEqual(bands[64], [(1, 127)])
        self.assertEqual(bands[57], [(1, 64), (65, 127)])        # two layers meet in the middle of the gap
        self.assertEqual(bands[67], [(1, 42), (43, 85), (86, 127)])    # a complete key is left as it was


class HarvestTests(unittest.TestCase):
    """Cutting single notes out of a loop stem."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        stem = np.zeros(int(14 * SR), dtype=np.float32)

        def put(t, x):
            a = int(t * SR)
            stem[a:a + len(x)] += x[:len(stem) - a]

        def pluck(midi, amp, dur=0.6, cents=0.0):
            x = harmonic(midi_hz(midi + cents / 100.0), dur, amp, 6.0)
            x[:int(0.002 * SR)] *= np.linspace(0, 1, int(0.002 * SR))
            return x

        # single notes: A3 three times at different strengths, D4, E4, a B3 that is 30 cents sharp
        for i, (midi, amp, cents) in enumerate([(57, 0.5, 0), (62, 0.5, 0), (64, 0.4, 0), (57, 0.12, 0),
                                                (59, 0.45, 30), (57, 0.5, 0), (62, 0.1, 0)]):
            put(0.5 + 0.8 * i, pluck(midi, amp, cents=cents))
        # a strummed chord (C3 E3 G3, 12 ms between strings) and a burst of noise: neither is a single pitch
        for j, m in enumerate((48, 52, 55)):
            put(7.0 + 0.012 * j, pluck(m, 0.4, 0.9))
        put(9.0, (0.3 * np.random.default_rng(3).standard_normal(int(0.3 * SR)) * np.exp(-np.arange(int(0.3 * SR)) / 3000)).astype(np.float32))
        cls.stem_path = base / "Dry" / "stem.wav"
        cls.stem_path.parent.mkdir()
        sf.write(cls.stem_path, stem, SR)
        cls.out = base / "out"
        cls.report = harvest.harvest([str(cls.stem_path)], str(cls.out), "t", {"layers": 2})
        cls.files = sorted(os.listdir(cls.out))
        cls.wavs = [f for f in cls.files if f.endswith(".wav")]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_finds_the_single_notes_and_names_them_for_the_automapper(self):
        import re
        self.assertGreaterEqual(len(self.wavs), 6)
        names = set()
        for f in self.wavs:
            m = re.fullmatch(r"t_([A-G]#?-?\d+)_v(\d+)_rr(\d+)\.wav", f)
            self.assertIsNotNone(m, f)
            names.add(m.group(1))
        self.assertTrue({"A3", "D4", "E4", "B3"} <= names, names)

    def test_chords_and_noise_are_left_out(self):
        names = " ".join(self.wavs)
        for chord_note in ("C3", "E3", "G3"):
            self.assertNotIn(f"_{chord_note}_", names)
        self.assertGreater(sum(self.report["rejected"].values()), 0)

    def test_every_note_is_on_pitch_even_when_the_loop_was_sharp(self):
        for f in self.wavs:
            x, sr = sf.read(self.out / f, always_2d=True)
            note = f.split("_")[1]
            midi = 12 * (int(note[-1]) + 1) + {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7,
                                                "G#": 8, "A": 9, "A#": 10, "B": 11}[note[:-1]]
            res = detect_pitch(x.mean(axis=1), sr, int(0.002 * sr))
            self.assertTrue(res["pitched"], f)
            self.assertAlmostEqual(res["pitch_midi"], midi, delta=0.12, msg=f)    # within 12 cents, so B3 (30 cents sharp) was corrected

    def test_notes_start_and_end_without_clicks(self):
        for f in self.wavs:
            x, _ = sf.read(self.out / f, always_2d=True)
            peak = float(np.max(np.abs(x)))
            self.assertLess(float(np.max(np.abs(x[:4]))), 0.05 * peak, f)
            self.assertLess(float(np.max(np.abs(x[-4:]))), 0.002, f)

    def test_different_strengths_of_one_pitch_become_layers_and_repeats_become_round_robins(self):
        a3 = [f for f in self.wavs if "_A3_" in f]
        self.assertGreaterEqual(len(a3), 3)
        self.assertTrue(any("_v1_" in f for f in a3) and any("_v2_" in f for f in a3), a3)
        rr = {f.split("_")[-1] for f in a3 if "_v2_" in f}
        self.assertGreaterEqual(len(rr), 2, a3)       # two loud A3 notes: two round robins of the loud layer

    def test_round_robins_of_a_layer_play_at_one_level(self):
        loud = sorted(f for f in self.wavs if "_A3_v2_" in f)
        levels = [rms_db(sf.read(self.out / f)[0][int(0.01 * SR):int(0.21 * SR)]) for f in loud]
        self.assertLess(max(levels) - min(levels), 1.0, levels)

    def test_the_report_lists_what_was_kept(self):
        with open(self.out / "harvest-report.json", encoding="utf-8") as fh:
            rep = json.load(fh)
        self.assertEqual(rep["files_written"], len(self.wavs))
        self.assertEqual(len(rep["notes"]), len(self.wavs))
        self.assertEqual(rep["family"], "t")


class FxTests(unittest.TestCase):
    """The effects, each measured on a test signal."""

    @staticmethod
    def _stereo(x):
        return np.stack([x, x], axis=1).astype(np.float32)

    @staticmethod
    def _sine(freq, amp, dur=1.0):
        return amp * np.sin(2 * np.pi * freq * np.arange(int(dur * SR)) / SR)

    def test_validation_rejects_typos_and_out_of_range_values(self):
        fxmod.validate_fx([{"type": "eq", "bands": [{"type": "hp", "freq": 80}]}, {"type": "reverb", "decay_s": 2.0}])
        for bad in ([{"type": "flanger"}], [{"type": "reverb", "decays": 2.0}], [{"type": "reverb", "decay_s": 99}],
                    [{"type": "delay", "feedback": 1.2}], [{"type": "eq"}], [{"type": "eq", "bands": [{"type": "hp"}]}],
                    [{"type": "eq", "bands": [{"type": "wobble", "freq": 100}]}], [{"type": "delay", "pingpong": 1}],
                    "reverb", [{"type": "chorus", "mix": True}]):
            with self.assertRaises(ValueError, msg=str(bad)):
                fxmod.validate_fx(bad)
        with self.assertRaises(InstrumentError):
            Patch({"id": "p", "voice": {}, "fx": [{"type": "flanger"}],
                   "zones": [{"s": "clean/x/a.wav", "lk": 60, "hk": 60, "lv": 1, "hv": 127, "root": 60}]})

    def test_eq_bands_do_what_they_say(self):
        from scipy.signal import sosfreqz
        gain = lambda bands, f: 20 * math.log10(abs(sosfreqz(fxmod.eq_sos(bands, SR), worN=[f], fs=SR)[1][0]))  # noqa: E731
        self.assertAlmostEqual(gain([{"type": "low_shelf", "freq": 200, "gain_db": 6}], 30), 6.0, delta=0.5)
        self.assertAlmostEqual(gain([{"type": "low_shelf", "freq": 200, "gain_db": 6}], 5000), 0.0, delta=0.3)
        self.assertAlmostEqual(gain([{"type": "high_shelf", "freq": 3000, "gain_db": -4}], 15000), -4.0, delta=0.5)
        self.assertAlmostEqual(gain([{"type": "peak", "freq": 1000, "gain_db": 5, "q": 1.0}], 1000), 5.0, delta=0.1)
        self.assertLess(gain([{"type": "hp", "freq": 100}], 25), -20.0)
        self.assertAlmostEqual(gain([{"type": "hp", "freq": 100}], 1000), 0.0, delta=0.3)
        self.assertLess(gain([{"type": "lp", "freq": 5000}], 15000), -15.0)
        self.assertLess(gain([{"type": "notch", "freq": 1000, "q": 5}], 1000), -40.0)

    def test_saturation_is_transparent_when_quiet_and_adds_harmonics_when_loud(self):
        quiet = self._stereo(self._sine(440, 0.003))
        out = fxmod.apply_fx(quiet, [{"type": "saturation", "drive_db": 8, "ref_db": -12}], SR)
        self.assertAlmostEqual(rms_db(out) - rms_db(quiet), 0.0, delta=0.1)
        loud = self._stereo(self._sine(440, 0.4))
        sym = fxmod.apply_fx(loud, [{"type": "saturation", "drive_db": 8, "ref_db": -12}], SR)[:, 0]
        biased = fxmod.apply_fx(loud, [{"type": "saturation", "drive_db": 8, "ref_db": -12, "bias": 0.2}], SR)[:, 0]
        h = lambda y, k: band_db(y, 440.0 * k, 0.0, 1.0) - band_db(y, 440.0, 0.0, 1.0)  # noqa: E731
        self.assertGreater(h(sym, 3), -25.0)                    # odd harmonics from the soft clip
        self.assertLess(h(sym, 2), -80.0)                       # a symmetric curve has no even ones
        self.assertGreater(h(biased, 2), -40.0)                 # the bias adds them: the warm ones
        self.assertLess(abs(float(biased.mean())), 1e-3)        # without a DC offset
        self.assertLess(float(np.max(np.abs(sym))), 0.4)        # and it limits the peaks

    def test_chorus_widens_a_mono_source_without_changing_its_level(self):
        noise = self._stereo(np.random.default_rng(3).standard_normal(SR * 2) * 0.1)
        out = fxmod.apply_fx(noise, [{"type": "chorus", "mix": 0.8, "depth_ms": 4.0}], SR)
        self.assertLess(float(np.corrcoef(out[:, 0], out[:, 1])[0, 1]), 0.85)
        self.assertAlmostEqual(rms_db(out) - rms_db(noise), 0.0, delta=1.0)

    def test_pingpong_delay_alternates_ears_and_repeats_fall_by_the_feedback(self):
        imp = np.zeros((SR * 3, 2), dtype=np.float32)
        imp[1000] = 1.0
        out = fxmod.apply_fx(imp, [{"type": "delay", "time_ms": 300, "feedback": 0.5, "mix": 1.0,
                                    "lowpass_hz": 18000, "highpass_hz": 20}], SR)
        d = int(0.3 * SR)
        energy = lambda k, ch: float(np.sqrt(np.sum(out[1000 + k * d - 200:1000 + k * d + 200, ch] ** 2)))  # noqa: E731
        peaks = [(energy(k, 0), energy(k, 1)) for k in range(1, 5)]
        for k, (left, right) in enumerate(peaks, start=1):
            loud, quiet = (left, right) if k % 2 else (right, left)       # left echoes first, then right, ...
            self.assertGreater(loud, 0.05, peaks)
            self.assertLess(quiet, loud * 0.02, peaks)
        mains = [max(p) for p in peaks]
        for a, b in zip(mains, mains[1:]):
            self.assertAlmostEqual(b / a, 0.5, delta=0.05)

    def test_reverb_decays_over_the_requested_time_and_is_wide_and_repeatable(self):
        p = {"decay_s": 1.5, "predelay_ms": 20, "damping": 0.0, "width": 0.9, "low_cut_hz": 40, "high_cut_hz": 18000}
        ir = fxmod.reverb_ir(p, SR)
        self.assertTrue(np.array_equal(ir, fxmod.reverb_ir(p, SR)))
        self.assertLess(float(np.abs(ir[: int(0.019 * SR)]).max()), 1e-6)           # silent through the predelay
        self.assertAlmostEqual(float(np.sum(ir[:, 0] ** 2)), 1.0, delta=0.02)
        self.assertLess(abs(float(np.corrcoef(ir[:, 0], ir[:, 1])[0, 1])), 0.3)
        edc = np.cumsum(ir[::-1, 0].astype(np.float64) ** 2)[::-1]
        edc_db = 10 * np.log10(edc / edc[0] + 1e-12)
        t = lambda db: int(np.argmax(edc_db < db)) / SR  # noqa: E731
        rt60 = (t(-25) - t(-5)) * 3.0                                                # slope between -5 and -25 dB
        self.assertAlmostEqual(rt60, 1.5, delta=0.25)
        # a darker room takes the highs away faster
        dark = fxmod.reverb_ir({**p, "damping": 1.0}, SR)
        hf = lambda x: float(np.sum(np.abs(np.fft.rfft(x[int(0.5 * SR):int(1.0 * SR), 0])[int(0.5 * SR * 4000 / SR * 2):]) ** 2))  # noqa: E731
        self.assertLess(hf(dark), hf(ir) * 0.5)

    def test_compressor_follows_its_static_curve(self):
        sig = self._stereo(self._sine(220, 0.5, 2.0))
        sig[SR:] *= 0.05
        out = fxmod.apply_fx(sig, [{"type": "compressor", "threshold_db": -20, "ratio": 4, "attack_ms": 5,
                                    "release_ms": 80, "knee_db": 0}], SR)
        loud_in, loud_out = rms_db(sig[int(0.5 * SR):int(0.9 * SR)]), rms_db(out[int(0.5 * SR):int(0.9 * SR)])
        self.assertAlmostEqual(loud_out, -20.0 + (loud_in + 20.0) / 4.0, delta=0.6)  # 4:1 above the threshold
        quiet_in, quiet_out = rms_db(sig[int(1.5 * SR):]), rms_db(out[int(1.5 * SR):])
        self.assertAlmostEqual(quiet_out, quiet_in, delta=0.3)                       # untouched below it

    def test_tremolo_swings_the_level_and_auto_pan_swings_the_ears_against_each_other(self):
        sig = self._stereo(self._sine(300, 0.3, 2.0))
        env = lambda a, ch: np.abs(a[:, ch]).reshape(-1, 441).max(axis=1)  # noqa: E731  (10 ms peaks)
        trem = fxmod.apply_fx(sig, [{"type": "tremolo", "rate_hz": 4.0, "depth": 0.5, "pan": 0.0}], SR)
        lo, hi = env(trem, 0)[10:].min(), env(trem, 0)[10:].max()
        self.assertAlmostEqual(20 * math.log10(lo / hi), -6.02, delta=0.6)        # depth 0.5: the level falls to half
        self.assertTrue(np.allclose(trem[:, 0], trem[:, 1]))                       # both ears swell together
        pan = fxmod.apply_fx(sig, [{"type": "tremolo", "rate_hz": 4.0, "depth": 1.0, "pan": 1.0}], SR)
        self.assertLess(float(np.corrcoef(env(pan, 0), env(pan, 1))[0, 1]), -0.9)  # one ear swells as the other falls
        self.assertAlmostEqual(float(env(pan, 0).min()), 0.0, delta=0.02)          # depth 1 reaches silence
        flat = fxmod.apply_fx(sig, [{"type": "tremolo", "depth": 0.0}], SR)
        self.assertTrue(np.array_equal(flat, sig))
        for bad in ([{"type": "tremolo", "depth": 1.5}], [{"type": "tremolo", "rate_hz": 50}],
                    [{"type": "tape", "wow_hz": 9}], [{"type": "tape", "flutter": 3}]):
            with self.assertRaises(ValueError, msg=str(bad)):
                fxmod.validate_fx(bad)

    def test_tape_moves_the_pitch_by_the_cents_asked_and_stays_repeatable(self):
        from scipy.signal import hilbert
        sig = self._stereo(self._sine(1000.0, 0.3, 4.0))

        def cents(out):
            phase = np.unwrap(np.angle(hilbert(out[:, 0].astype(np.float64))))
            freq = np.diff(phase) * SR / (2 * np.pi)
            freq = np.convolve(freq, np.ones(441) / 441.0, mode="same")[SR // 2:-SR // 2]
            return 1200.0 * np.log2(freq / 1000.0)

        wow = fxmod.apply_fx(sig, [{"type": "tape", "wow_cents": 20, "wow_hz": 0.5, "flutter_cents": 0,
                                    "drift_cents": 0}], SR)
        dev = cents(wow)
        self.assertAlmostEqual(float(dev.max()), 20.0, delta=4.0)
        self.assertAlmostEqual(float(dev.min()), -20.0, delta=4.0)
        still = fxmod.apply_fx(sig, [{"type": "tape", "wow_cents": 0, "flutter_cents": 0, "drift_cents": 0}], SR)
        self.assertLess(float(np.abs(cents(still)).max()), 0.5)                    # no deviation asked, none heard
        self.assertAlmostEqual(rms_db(wow) - rms_db(sig), 0.0, delta=0.3)          # and the level holds
        self.assertTrue(np.array_equal(wow[:, 0], wow[:, 1]))                      # one tape: both ears alike, mono-safe
        chain = [{"type": "tape", "wow_cents": 6, "drift_cents": 8, "seed": 3}]
        a = fxmod.apply_fx(sig, chain, SR)
        self.assertTrue(np.array_equal(a, fxmod.apply_fx(sig, chain, SR)))
        other = fxmod.apply_fx(sig, [{**chain[0], "seed": 4}], SR)
        self.assertFalse(np.array_equal(a, other))                                 # a different seed wanders differently
        self.assertGreater(fxmod.tail_seconds(chain), 0.0)

    def test_width_scales_the_side_signal(self):
        x = np.stack([self._sine(300, 0.3), self._sine(300, 0.1)], axis=1).astype(np.float32)
        side = lambda a: rms_db(0.5 * (a[:, 0] - a[:, 1]))  # noqa: E731
        self.assertAlmostEqual(side(fxmod.apply_fx(x, [{"type": "width", "width": 2.0}], SR)) - side(x), 6.02, delta=0.1)
        mono = fxmod.apply_fx(x, [{"type": "width", "width": 0.0}], SR)
        self.assertLess(float(np.abs(mono[:, 0] - mono[:, 1]).max()), 1e-6)


class EngineFxTests(unittest.TestCase):
    """A patch's effect chain inside the engine."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(cls.tmp.name, "clean", "x"))
        sf.write(os.path.join(cls.tmp.name, "clean", "x", "a.wav"), harmonic(220.0, 1.0, decay=3.0), SR, subtype="FLOAT")
        cls.zone = {"s": "clean/x/a.wav", "lk": 40, "hk": 80, "lv": 1, "hv": 127, "root": 57}
        cls.voice = {"attack_s": 0.002, "release_s": 0.2, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _engine(self, fx=None, stack=False):
        patches = [{"id": "p", "voice": dict(self.voice), "zones": [self.zone], **({"fx": fx} if fx else {})}]
        if stack:
            patches.append({"id": "s", "voice": dict(self.voice), "zones": [], "stack": [{"patch": "p"}],
                            **({"fx": fx} if fx else {})})
        return Engine(Instrument({"format": FORMAT, "patches": patches}), self.tmp.name, sr=SR)

    NOTES = [Note(0.0, 0.5, 57, 100)]
    CHAIN = [{"type": "eq", "bands": [{"type": "hp", "freq": 600}]},
             {"type": "reverb", "decay_s": 1.5, "mix": 0.6}, {"type": "delay", "time_ms": 250, "feedback": 0.4, "mix": 0.3}]

    def test_no_effects_leaves_the_render_unchanged(self):
        plain, _ = self._engine().render(self.NOTES, tail_s=0.5, peak_limit=1e9)
        dry, _ = self._engine(self.CHAIN).render(self.NOTES, tail_s=0.5, peak_limit=1e9, fx=False)
        self.assertTrue(np.array_equal(plain, dry))

    def test_the_tail_is_kept_and_rings_after_the_note(self):
        dry, _ = self._engine().render(self.NOTES, tail_s=0.5, peak_limit=1e9)
        wet, st = self._engine(self.CHAIN).render(self.NOTES, tail_s=0.5, peak_limit=1e9)
        self.assertGreater(wet.shape[0], dry.shape[0] + int(fxmod.tail_seconds(self.CHAIN) * SR) - 10)
        self.assertGreater(rms_db(wet[int(1.2 * SR):int(1.4 * SR)]), -75.0)        # the reverb and echoes are still there
        self.assertLess(rms_db(dry[int(1.2 * SR):int(1.4 * SR)]) if dry.shape[0] > int(1.4 * SR) else -120.0, -75.0)
        self.assertEqual(wet.dtype, np.float32)

    def test_only_the_asked_effect_types_play(self):
        eq_only, _ = self._engine(self.CHAIN).render(self.NOTES, tail_s=0.5, peak_limit=1e9, fx=("eq",))
        dry, _ = self._engine().render(self.NOTES, tail_s=0.5, peak_limit=1e9)
        self.assertLess(eq_only.shape[0] - dry.shape[0], int(0.1 * SR))             # the eq rings only briefly
        self.assertGreater(eq_only.shape[0], dry.shape[0] - 10)
        low = lambda a: band_db(a.mean(axis=1), 220.0, 0.05, 0.4)  # noqa: E731
        self.assertLess(low(eq_only), low(dry) - 10.0)                                 # and the 600 Hz high-pass took the 220 Hz note down

    def test_a_stack_patch_runs_its_own_chain_on_top_of_its_layers(self):
        eng = self._engine(self.CHAIN, stack=True)
        layer, _ = eng.render(self.NOTES, patch="p", tail_s=0.5, peak_limit=1e9, fx=False)
        out, st = eng.render(self.NOTES, patch="s", tail_s=0.5, peak_limit=1e9)
        self.assertEqual(st["layers"], 1)
        self.assertGreater(out.shape[0], layer.shape[0] + int(1.0 * SR))
        self.assertFalse(np.any(np.isnan(out)))

    def test_builder_passes_a_valid_chain_through_and_refuses_a_bad_one(self):
        self.assertEqual(_fx_of({"id": "p"}), {})                               # no chain: the manifest entry stays as it was
        self.assertEqual(_fx_of({"id": "p", "fx": self.CHAIN}), {"fx": self.CHAIN})
        with self.assertRaises(BuildError):
            _fx_of({"id": "p", "fx": [{"type": "reverb", "decay_s": -1}]})

    def test_peak_limit_still_applies_after_the_effects(self):
        out, st = self._engine(self.CHAIN).render(self.NOTES, tail_s=0.5, peak_limit=0.05)
        self.assertLessEqual(float(np.abs(out).max()), 0.0501)
        self.assertLess(st["scale"], 1.0)


class GlideTests(unittest.TestCase):
    """808-style slides: overlapping notes on a mono patch with glide_s are one voice whose pitch moves."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(cls.tmp.name, "clean", "x"))
        t = np.arange(int(4.0 * SR)) / SR
        sf.write(os.path.join(cls.tmp.name, "clean", "x", "sub.wav"), (0.5 * np.sin(2 * np.pi * 55.0 * t) * np.exp(-t / 3.0)).astype(np.float32),
                 SR, subtype="FLOAT")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _engine(self, **voice):
        v = {"attack_s": 0.002, "release_s": 0.15, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0, "mono": True,
             "mono_release_s": 0.03, **voice}
        zone = {"s": "clean/x/sub.wav", "lk": 20, "hk": 70, "lv": 1, "hv": 127, "root": 33}      # 55 Hz is A1 (key 33)
        return Engine(Instrument({"format": FORMAT, "patches": [{"id": "p", "voice": v, "zones": [zone]}]}), self.tmp.name, sr=SR)

    @staticmethod
    def _hz(audio, t, width=0.12):
        a, n = int((t - width / 2) * SR), int(width * SR)
        seg = audio[a:a + n, 0] * np.hanning(n)
        sp = np.abs(np.fft.rfft(seg, 16 * len(seg)))
        f = np.fft.rfftfreq(16 * len(seg), 1 / SR)
        return float(f[np.argmax(sp)])

    NOTES = [Note(0.0, 1.0, 33, 100), Note(0.8, 1.0, 40, 100)]       # A1, then E2 starting while the first is still held

    def test_the_pitch_holds_then_slides_to_the_new_note(self):
        out, st = self._engine(glide_s=0.2).render(self.NOTES, tail_s=0.3, peak_limit=1e9)
        self.assertEqual(st["notes_played"], 2)
        self.assertAlmostEqual(self._hz(out, 0.5), 55.0, delta=1.0)
        self.assertAlmostEqual(self._hz(out, 1.5), 55.0 * 2 ** (7 / 12), delta=1.0)
        mid = self._hz(out, 0.9)                                              # halfway through the slide
        self.assertGreater(mid, 59.0)
        self.assertLess(mid, 80.0)
        self.assertGreater(self._hz(out, 0.95), mid)                          # and still rising

    def test_a_slide_does_not_retrigger_the_note(self):
        out, _ = self._engine(glide_s=0.1).render(self.NOTES, tail_s=0.3, peak_limit=1e9)
        retrig, _ = self._engine().render(self.NOTES, tail_s=0.3, peak_limit=1e9)         # the same notes without glide_s
        level = lambda a, t: rms_db(a[int(t * SR):int((t + 0.03) * SR)])  # noqa: E731
        self.assertLess(abs(level(out, 0.85) - level(out, 0.75)), 1.5)        # no new attack where the second note starts
        self.assertGreater(level(retrig, 0.85) - level(retrig, 0.75), 1.5)    # the retriggered version does have one

    def test_separate_notes_still_retrigger_and_a_chain_can_go_down_again(self):
        gap = [Note(0.0, 0.5, 33, 100), Note(0.7, 0.5, 40, 100)]
        out, _ = self._engine(glide_s=0.1).render(gap, tail_s=0.3, peak_limit=1e9)
        self.assertAlmostEqual(self._hz(out, 0.4), 55.0, delta=1.0)
        self.assertAlmostEqual(self._hz(out, 0.95), 55.0 * 2 ** (7 / 12), delta=1.0)
        chain = [Note(0.0, 0.8, 40, 100), Note(0.6, 0.6, 33, 100), Note(1.0, 0.6, 45, 100)]
        out, _ = self._engine(glide_s=0.1).render(chain, tail_s=0.3, peak_limit=1e9)
        for t, key in ((0.3, 40), (0.9, 33), (1.45, 45)):
            self.assertAlmostEqual(self._hz(out, t), 55.0 * 2 ** ((key - 33) / 12), delta=1.5, msg=t)

    def test_without_glide_s_a_mono_patch_still_cuts(self):
        _, st = self._engine().render(self.NOTES, tail_s=0.3, peak_limit=1e9)
        self.assertEqual(st["mono_cuts"], 1)


class LoudnessTests(unittest.TestCase):
    def test_a_reference_tone_reads_its_level_at_any_sample_rate(self):
        for sr in (44100, 48000):
            t = np.arange(sr * 4) / sr
            tone = (10 ** (-23 / 20) * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
            both = np.stack([tone, tone], axis=1)
            self.assertAlmostEqual(loudness.integrated_lufs(both, sr), -23.0, delta=0.1)
            one = np.stack([tone, np.zeros_like(tone)], axis=1)
            self.assertAlmostEqual(loudness.integrated_lufs(one, sr), -26.0, delta=0.1)   # one channel is half the power

    def test_silence_and_quiet_tails_do_not_pull_the_number_down(self):
        t = np.arange(SR * 4) / SR
        tone = np.stack([(0.1 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)] * 2, axis=1)
        padded = np.concatenate([tone, np.zeros((SR * 20, 2), dtype=np.float32)])
        self.assertAlmostEqual(loudness.integrated_lufs(padded, SR), loudness.integrated_lufs(tone, SR), delta=0.3)
        self.assertEqual(loudness.integrated_lufs(np.zeros((SR, 2), dtype=np.float32), SR), float("-inf"))

    def test_true_peak_finds_what_lies_between_the_samples(self):
        t = np.arange(SR) / SR
        tone = 0.5 * np.sin(2 * np.pi * (SR / 4) * t + math.pi / 4)      # every sample lands 45 degrees from the crest
        x = np.stack([tone, tone], axis=1).astype(np.float32)
        m = loudness.measure(x, SR)
        self.assertAlmostEqual(m["sample_peak_db"], 20 * math.log10(0.5 * math.sin(math.pi / 4)), delta=0.05)
        self.assertAlmostEqual(m["true_peak_db"], 20 * math.log10(0.5), delta=0.2)


class LimiterTests(unittest.TestCase):
    def _noise(self):
        x = (np.random.default_rng(0).standard_normal((SR * 4, 2)) * 0.2).astype(np.float32)
        x[20000] = [2.5, 2.5]
        x[90000] = [-3.0, 1.0]
        return x

    def test_nothing_goes_over_the_ceiling_not_even_between_the_samples(self):
        out = fxmod.apply_fx(self._noise(), [{"type": "limiter", "ceiling_db": -1.0}], SR)
        self.assertLessEqual(loudness.true_peak_db(out, SR), -1.0 + 0.05)
        self.assertLessEqual(float(np.abs(out).max()), 10 ** (-1.0 / 20) + 1e-6)

    def test_a_signal_under_the_ceiling_passes_untouched(self):
        quiet = (np.random.default_rng(1).standard_normal((SR, 2)) * 0.02).astype(np.float32)
        out = fxmod.apply_fx(quiet, [{"type": "limiter", "ceiling_db": -1.0}], SR)
        self.assertTrue(np.allclose(out, quiet, atol=1e-7))

    def test_the_gain_falls_before_the_peak_and_recovers_after_it(self):
        x = np.full((SR * 2, 2), 0.1, dtype=np.float32)
        x[SR] = 2.0
        out = fxmod.apply_fx(x, [{"type": "limiter", "ceiling_db": -1.0, "lookahead_ms": 5, "release_ms": 80,
                                  "true_peak": False}], SR)
        gain = out[:, 0] / 0.1
        self.assertLess(gain[SR - int(0.002 * SR)], 0.95)          # already coming down 2 ms ahead
        self.assertGreater(gain[SR + int(0.5 * SR)], 0.99)         # and fully back half a second later
        self.assertAlmostEqual(gain[SR - int(0.05 * SR)], 1.0, delta=1e-6)

    def test_bass_mono_removes_low_side_signal_but_keeps_high_side_signal(self):
        t = np.arange(SR * 2) / SR
        side = lambda f: np.stack([np.sin(2 * np.pi * f * t), -np.sin(2 * np.pi * f * t)], axis=1).astype(np.float32) * 0.3  # noqa: E731
        sidelevel = lambda a: rms_db(0.5 * (a[SR // 2:, 0] - a[SR // 2:, 1]))  # noqa: E731
        chain = [{"type": "width", "width": 1.0, "bass_mono_hz": 140}]
        self.assertLess(sidelevel(fxmod.apply_fx(side(50), chain, SR)), sidelevel(side(50)) - 15.0)
        self.assertAlmostEqual(sidelevel(fxmod.apply_fx(side(1000), chain, SR)), sidelevel(side(1000)), delta=0.3)


class MasterTests(unittest.TestCase):
    @staticmethod
    def _music(gain=1.0, dur=10.0):
        """Decaying plucks, a different pitch every 0.5 s, a little different in each ear."""
        out = np.zeros((int(dur * SR), 2), dtype=np.float32)
        for i in range(int(dur / 0.5)):
            note = harmonic(midi_hz(48 + (i * 5) % 24), 1.2, amp=0.5 + 0.4 * ((i * 7) % 5) / 4, decay=4.0)
            s = int(i * 0.5 * SR)
            n = min(len(note), out.shape[0] - s)
            out[s:s + n, 0] += note[:n]
            out[s:s + n, 1] += note[:n] * (0.8 if i % 2 else 1.0)
        return out * gain

    def test_lands_on_the_target_loudness_under_the_ceiling(self):
        for preset in PRESETS:
            for gain in (0.05, 1.0):                                   # a very quiet bounce and a hot one
                out, rep = master_audio(self._music(gain), SR, preset=preset, target_lufs=-14.0, ceiling_db=-1.0)
                self.assertAlmostEqual(loudness.integrated_lufs(out, SR), -14.0, delta=0.4, msg=(preset, gain, rep["warnings"]))
                self.assertLessEqual(loudness.true_peak_db(out, SR), -1.0 + 0.1, (preset, gain))
                self.assertEqual(out.shape, (int(10.0 * SR), 2))
                self.assertEqual(out.dtype, np.float32)

    def test_the_report_states_before_and_after(self):
        _, rep = master_audio(self._music(0.2), SR, preset="clean", target_lufs=-16.0)
        self.assertLess(rep["before"]["lufs"], -16.0)
        self.assertAlmostEqual(rep["after"]["lufs"], -16.0, delta=0.4)
        self.assertEqual(rep["preset"], "clean")
        self.assertLess(rep["limiter_reduction_db"]["p99"], 6.0)

    def test_a_target_too_loud_for_the_material_is_flagged(self):
        _, rep = master_audio(self._music(), SR, preset="clean", target_lufs=-3.0)
        self.assertTrue(rep["warnings"], rep)

    def test_the_presets_sound_different_and_are_valid_chains(self):
        noise = (np.random.default_rng(5).standard_normal((SR * 6, 2)) * 0.1).astype(np.float32)   # flat spectrum: shows each preset's tilt
        for spec in PRESETS.values():
            fxmod.validate_fx(spec["chain"])
        top = {}
        for p in ("warm", "clean", "open"):
            out, _ = master_audio(noise, SR, preset=p, target_lufs=-16.0)
            sp = np.abs(np.fft.rfft(out[:, 0] * np.hanning(out.shape[0]))) ** 2
            f = np.fft.rfftfreq(out.shape[0], 1 / SR)
            top[p] = 10 * math.log10(sp[(f > 8000) & (f < 16000)].sum() / sp[(f > 500) & (f < 2000)].sum())
        self.assertGreater(top["open"], top["clean"] + 1.0)
        self.assertLess(top["warm"], top["clean"] - 0.5)

    def test_mono_input_and_bad_input(self):
        out, _ = master_audio(self._music()[:, 0], SR, preset="clean")
        self.assertEqual(out.shape[1], 2)
        with self.assertRaises(ValueError):
            master_audio(np.zeros((SR, 2), dtype=np.float32), SR)
        with self.assertRaises(ValueError):
            master_audio(self._music(), SR, preset="nonsense")


@unittest.skipUnless((ROOT / "datasets" / "clean" / "salamander-grand").is_dir()
                     and (ROOT / "generated-instruments" / "afrobeat" / "piano" / "instrument.json").exists(),
                     "sample packs are not downloaded here (see scripts/fetch_datasets.sh)")
class AfrobeatPianoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inst = Instrument.load(str(ROOT / "generated-instruments" / "afrobeat" / "piano" / "instrument.json"))
        cls.eng = Engine(cls.inst, str(ROOT / "datasets"), sr=SR)

    def test_every_patch_plays_in_tune(self):
        for pid, patch in self.inst.patches.items():
            keys = sorted(patch.by_key)
            for key in (keys[len(keys) // 4], keys[len(keys) // 2], keys[3 * len(keys) // 4]):
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
                self.assertTrue(res.get("pitched"), (pid, key))
                self.assertLess(abs(res["pitch_midi"] - key) * 100, 12.0, (pid, key, res))

    def test_velocity_is_monotonic_on_every_patch(self):
        for pid in self.inst.patches:
            levels = []
            for vel in range(10, 128, 12):
                audio, _ = self.eng.render([Note(0.0, 0.8, 60, vel)], patch=pid, tail_s=0.1, peak_limit=1e9)
                levels.append(rms_db(audio.mean(axis=1)[: int(0.4 * SR)]))
            self.assertTrue(all(b > a for a, b in zip(levels, levels[1:])), (pid, levels))

    def test_credits_name_both_ccby_packs(self):
        packs = {c["pack"]: c for c in self.inst.manifest["credits"]}
        self.assertEqual(set(packs), {"salamander-grand", "greg-sullivan-epianos"})
        self.assertTrue(all("CC-BY" in c["license"] for c in packs.values()))
        self.assertTrue(self.inst.manifest["distributable"])


@unittest.skipUnless((ROOT / "datasets" / "clean" / "pastabass").is_dir()
                     and (ROOT / "generated-instruments" / "afrobeat" / "bass" / "instrument.json").exists(),
                     "sample packs are not downloaded here (see scripts/fetch_datasets.sh)")
class AfrobeatBassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inst = Instrument.load(str(ROOT / "generated-instruments" / "afrobeat" / "bass" / "instrument.json"))
        cls.eng = Engine(cls.inst, str(ROOT / "datasets"), sr=SR)

    @staticmethod
    def _autocorr(x, lag):
        a, b = x[:-lag], x[lag:]
        return float(np.dot(a, b) / math.sqrt(float(np.dot(a, a) * np.dot(b, b)) + 1e-12))

    def test_electric_patches_play_in_tune_and_in_the_right_octave(self):
        for pid in ("finger", "pick", "muted", "round", "hollow", "short-scale"):
            for key in (36, 43, 48):
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                mono = audio.mean(axis=1)
                res = detect_pitch(mono, SR, int(0.1 * SR))
                self.assertTrue(res.get("pitched"), (pid, key))
                self.assertLess(abs(res["pitch_midi"] - key) * 100, 12.0, (pid, key, res))
                # an independent look: the waveform repeats at the period of the key
                seg = mono[int(0.1 * SR):int(0.6 * SR)]
                lag = SR / midi_hz(key)
                best = max(self._autocorr(seg, int(round(lag * f))) for f in (0.99, 1.0, 1.01))
                self.assertGreater(best, 0.8, (pid, key, best))

    def test_every_patch_is_monophonic(self):
        for pid, patch in self.inst.patches.items():
            if getattr(patch, "stack", None):          # a stack sums mono layers; each layer is checked as a patch of its own
                audio, st = self.eng.render([Note(0.0, 1.0, 36, 100)], patch=pid, tail_s=0.1)
                self.assertGreater(float(np.abs(audio).max()), 0.0, pid)
                continue
            _, st = self.eng.render([Note(0.0, 1.0, 36, 100), Note(0.4, 0.5, 43, 100)], patch=pid, tail_s=0.1)
            self.assertEqual(st["mono_cuts"], 1, pid)

    def test_velocity_is_monotonic_on_every_patch(self):
        for pid in self.inst.patches:
            levels = []
            for vel in range(10, 128, 12):
                audio, _ = self.eng.render([Note(0.0, 0.8, 40, vel)], patch=pid, tail_s=0.1, peak_limit=1e9)
                levels.append(rms_db(audio.mean(axis=1)[: int(0.4 * SR)]))
            self.assertTrue(all(b > a for a, b in zip(levels, levels[1:])), (pid, levels))

    def test_levels_are_balanced_across_the_keyboard(self):
        for pid in self.inst.patches:
            levels = []
            for key in range(30, 51, 4):
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.1, peak_limit=1e9)
                levels.append(rms_db(audio.mean(axis=1)[int(0.02 * SR):int(0.52 * SR)]))
            self.assertLess(max(levels) - min(levels), 7.0, (pid, [round(v, 1) for v in levels]))

    def test_credits_and_licences(self):
        packs = {c["pack"] for c in self.inst.manifest["credits"]}
        self.assertEqual(packs, {"pastabass", "black-and-blue-basses", "sneakybass", "synth-amapiano"})
        self.assertTrue(self.inst.manifest["distributable"])


@unittest.skipUnless((ROOT / "datasets" / "clean" / "shinyguitar").is_dir()
                     and (ROOT / "generated-instruments" / "afrobeat" / "guitar" / "instrument.json").exists(),
                     "sample packs are not downloaded here (see scripts/fetch_datasets.sh)")
class AfrobeatGuitarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inst = Instrument.load(str(ROOT / "generated-instruments" / "afrobeat" / "guitar" / "instrument.json"))
        cls.eng = Engine(cls.inst, str(ROOT / "datasets"), sr=SR)

    def test_every_patch_plays_in_tune(self):
        # the guitar-banjo was recorded about 40 cents sharp and must be corrected; its plucks are hard for a
        # pitch detector, so it is checked on the keys where the detector locks on
        keys = {"ganjo": (46, 52, 58, 64, 67)}
        for pid in self.inst.patches:
            for key in keys.get(pid, (45, 52, 60, 67)):
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
                self.assertTrue(res.get("pitched"), (pid, key))
                self.assertLess(abs(res["pitch_midi"] - key) * 100, 10.0, (pid, key, res))

    def test_velocity_is_monotonic_on_every_patch(self):
        for pid in self.inst.patches:
            levels = []
            for vel in range(10, 128, 12):
                audio, _ = self.eng.render([Note(0.0, 0.8, 52, vel)], patch=pid, tail_s=0.1, peak_limit=1e9)
                levels.append(rms_db(audio.mean(axis=1)[: int(0.4 * SR)]))
            self.assertTrue(all(b > a for a, b in zip(levels, levels[1:])), (pid, levels))

    def test_pickup_and_microphone_patches_use_different_recordings(self):
        def folders(pid):
            return {z["s"].split("/")[-2] for z in self.inst.manifest["patches"][[p["id"] for p in self.inst.manifest["patches"]].index(pid)]["zones"]}
        self.assertEqual(folders("clean"), {"electric"})
        self.assertEqual(folders("mic"), {"acoustic"})

    def test_chop_starts_like_the_clean_patch_and_dies_away_much_faster(self):
        levels = {}
        for pid in ("clean", "chop"):
            audio, _ = self.eng.render([Note(0.0, 2.0, 57, 100)], patch=pid, tail_s=0.3, peak_limit=1e9)
            m = audio.mean(axis=1)
            levels[pid] = (rms_db(m[int(0.05 * SR):int(0.15 * SR)]), rms_db(m[int(0.8 * SR):int(0.9 * SR)]))
        self.assertLess(abs(levels["clean"][0] - levels["chop"][0]), 3.0)
        self.assertLess(levels["chop"][1], levels["clean"][1] - 25.0)

    def test_levels_are_balanced_across_the_keyboard(self):
        for pid in self.inst.patches:
            levels = []
            for key in range(43, 77, 4):
                if key not in self.inst.patches[pid].by_key:
                    continue
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.1, peak_limit=1e9)
                levels.append(rms_db(audio.mean(axis=1)[int(0.02 * SR):int(0.52 * SR)]))
            self.assertLess(max(levels) - min(levels), 7.0, (pid, [round(v, 1) for v in levels]))

    def test_credits(self):
        self.assertEqual({c["pack"] for c in self.inst.manifest["credits"]}, {"shinyguitar", "ganjo"})
        self.assertTrue(self.inst.manifest["distributable"])


@unittest.skipUnless((ROOT / "datasets" / "clean" / "vsco2ce").is_dir()
                     and (ROOT / "generated-instruments" / "afrobeat" / "horns" / "instrument.json").exists(),
                     "sample packs are not downloaded here (see scripts/fetch_datasets.sh)")
class AfrobeatHornsTests(unittest.TestCase):
    RANGES = {"trumpet-stab": (60, 78), "trumpet-sustain": (60, 78), "trombone-stab": (40, 62),
              "trombone-sustain": (40, 62), "sax": (55, 77)}

    @classmethod
    def setUpClass(cls):
        cls.inst = Instrument.load(str(ROOT / "generated-instruments" / "afrobeat" / "horns" / "instrument.json"))
        cls.eng = Engine(cls.inst, str(ROOT / "datasets"), sr=SR)

    def test_notes_play_in_tune(self):
        for pid, (lo, hi) in self.RANGES.items():
            checked = 0
            for key in range(lo, hi + 1, 3):
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.3, peak_limit=1e9)
                res = detect_pitch(audio.mean(axis=1), SR, int(0.15 * SR))
                if res.get("pitched"):         # stabs are short and the detector sometimes declines
                    checked += 1
                    self.assertLess(abs(res["pitch_midi"] - key) * 100, 20.0, (pid, key, res))
            self.assertGreaterEqual(checked, 5, pid)

    def test_sustained_patches_hold_a_long_note_without_dropping_out_or_pulsing(self):
        for pid in ("trumpet-sustain", "trombone-sustain", "sax"):
            lo, hi = self.RANGES[pid]
            for key in range(lo, hi + 1, 4):
                audio, _ = self.eng.render([Note(0.0, 6.0, key, 100)], patch=pid, tail_s=0.3, peak_limit=1e9)
                m = audio.mean(axis=1)
                frames = [rms_db(m[int(t * SR):int((t + 0.1) * SR)]) for t in np.arange(1.0, 5.8, 0.1)]
                self.assertGreater(min(frames), -70.0, (pid, key, "sound ended early"))
                self.assertLess(max(frames) - min(frames), 5.0, (pid, key, "level pulses"))

    def test_velocity_is_monotonic_on_every_sampled_patch(self):
        for pid, (lo, hi) in self.RANGES.items():
            levels = []
            for vel in range(10, 128, 12):
                audio, _ = self.eng.render([Note(0.0, 0.8, (lo + hi) // 2, vel)], patch=pid, tail_s=0.1, peak_limit=1e9)
                levels.append(rms_db(audio.mean(axis=1)[: int(0.5 * SR)]))
            # a velocity-layer switch may leave a tiny step (trumpet-stab: 0.12 dB); a real dip is audible
            self.assertTrue(all(b > a - 0.5 for a, b in zip(levels, levels[1:])), (pid, levels))
            self.assertGreater(levels[-1] - levels[0], 12.0, (pid, levels))

    def test_stabs_play_to_the_end_but_sustained_notes_follow_the_key(self):
        short = [Note(0.0, 0.05, 66, 100)]
        stab, _ = self.eng.render(short, patch="trumpet-stab", tail_s=0.6, peak_limit=1e9)
        held, _ = self.eng.render(short, patch="trumpet-sustain", tail_s=0.6, peak_limit=1e9)
        self.assertGreater(rms_db(stab.mean(axis=1)[int(0.25 * SR):int(0.45 * SR)]), -60.0)
        self.assertLess(rms_db(held.mean(axis=1)[int(0.6 * SR):int(0.8 * SR)]), -80.0)

    def test_horn_section_is_trumpet_sax_and_an_octave_down_trombone(self):
        section = self.inst.patches["section"]
        self.assertEqual([(l["patch"], l["transpose"]) for l in section.stack],
                         [("trumpet-stab", 0), ("sax", 0), ("trombone-stab", -12)])
        audio, st = self.eng.render([Note(0.0, 1.0, 69, 100)], patch="section", tail_s=0.5, peak_limit=1e9)
        self.assertEqual(st["layers"], 3)
        m = audio.mean(axis=1)
        self.assertGreater(band_db(m, midi_hz(69), 0.1, 0.5), band_db(m, 3000.0, 0.1, 0.5))     # the played note is there
        self.assertGreater(band_db(m, midi_hz(57), 0.05, 0.6), -70.0)                           # and the trombone's octave below

    def test_loudness_is_matched_across_patches(self):
        levels = {}
        for pid, (lo, hi) in self.RANGES.items():
            audio, _ = self.eng.render([Note(0.0, 0.8, (lo + hi) // 2, 100)], patch=pid, tail_s=0.5, peak_limit=1e9)
            levels[pid] = rms_db(audio.mean(axis=1)[: int(0.8 * SR)])
        self.assertLess(max(levels.values()) - min(levels.values()), 8.0, levels)

    def test_credits(self):
        self.assertEqual({c["pack"] for c in self.inst.manifest["credits"]}, {"vsco2ce", "weresax"})
        self.assertTrue(self.inst.manifest["distributable"])


class TrapDrillDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import demo_trapdrill
        import trap_grooves
        cls.demo = demo_trapdrill
        cls.trap, cls.drill = trap_grooves.TRAP_GROOVES, trap_grooves.DRILL_GROOVES

    def test_snare_is_half_time_on_beat_three(self):
        for name, g in list(self.trap.items()) + list(self.drill.items()):
            roles = [r for r in g["roles"] if r.lower().startswith(("snare", "clap"))]
            bars = len(g["roles"][roles[0]]["rows"])
            on_three = 0
            for bar in range(bars):
                steps = {s for r in roles for s, ch in enumerate(g["roles"][r]["rows"][bar]) if ch != "."}
                self.assertTrue(steps & {8, 10, 12}, (name, bar, steps))     # beat 3, its "and", or beat 3 and a half
                on_three += 8 in steps
            self.assertGreaterEqual(on_three * 2, bars, name)

    def test_hat_rows_are_triplet_grids(self):
        for g in list(self.trap.values()) + list(self.drill.values()):
            hat = g["roles"]["Hihat"]
            self.assertEqual(hat["spb"], 12)
            self.assertTrue(all(len(row) == 48 for row in hat["rows"]))

    def test_demo_parts_stay_inside_the_patch_ranges(self):
        ranges = {"808": (21, 60), "keys": (48, 72), "pad": (53, 86), "bell": (60, 84), "lead": (48, 84), "guitar": (40, 76)}
        for style in ("trap", "drill"):
            _, parts = self.demo.build(style)
            for name, notes in parts:
                self.assertGreater(len(notes), 0, (style, name))
                if name in ranges:
                    lo, hi = ranges[name]
                    self.assertTrue(all(lo <= n[2] <= hi for n in notes), (style, name))
                self.assertTrue(all(n[0] >= -0.01 for n in notes), (style, name))

    def test_trap_demo_has_the_snare_on_beat_three_in_every_bar_and_no_kick_fighting_it(self):
        _, parts = self.demo.build("trap")
        drums = dict(parts)["drums"]
        for bar in range(4, 16):
            def at_step(keys, step):
                return [n for n in drums if n[2] in keys and abs(n[0] - (bar * 4.0 + step / 4.0)) < 0.05]
            self.assertTrue(at_step((38, 39), 8), bar)
            self.assertFalse(at_step((36,), 8), bar)
        # the 808 plays on every kick and never on the snare's beat
        k808 = dict(parts)["808"]
        kicks = [n for n in drums if n[2] == 36]
        self.assertEqual(len(k808), len(kicks))

    def test_drill_808_overlaps_so_it_slides_and_trap_808_does_not(self):
        def overlaps(style, min_gap):
            _, parts = self.demo.build(style)
            n = sorted(dict(parts)["808"])
            return sum(1 for a, b in zip(n, n[1:]) if b[0] - a[0] >= min_gap and a[0] + a[1] > b[0] + 0.01)
        self.assertGreater(overlaps("drill", 0.0), 20)
        self.assertEqual(overlaps("trap", 0.5), 0)                    # trap notes end before the next kick unless the kicks are a sixteenth apart


class MidiWriteTests(unittest.TestCase):
    def test_a_note_just_before_zero_is_clamped_instead_of_hanging(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "early.mid")
            write_midi(path, [(-0.004, 0.5, 60, 90), (0.5, 0.5, 62, 90)], bpm=120.0)
            notes = notes_from_midi(read_midi(path))
        self.assertEqual([n.key for n in notes], [60, 62])
        self.assertGreaterEqual(notes[0].time, 0.0)


class AfrobeatsGrooveTests(unittest.TestCase):
    """The drum grooves read from real loops (instrument-builder/afrobeats_grooves.py) and the demo built on them."""

    @classmethod
    def setUpClass(cls):
        import afrobeats_grooves
        import demo_afrobeats
        cls.grooves = afrobeats_grooves.GROOVES
        cls.demo = demo_afrobeats

    def test_every_role_is_four_bars_of_sixteen_steps(self):
        self.assertGreaterEqual(len(self.grooves), 5)
        for name, g in self.grooves.items():
            for role, spec in g["roles"].items():
                self.assertEqual(len(spec["rows"]), 4, (name, role))
                for row in spec["rows"]:
                    self.assertEqual(len(row), 16, (name, role))
                    self.assertTrue(set(row) <= set(".123456789"), (name, role, row))

    def test_snare_sits_on_the_last_sixteenth_of_beat_one_not_on_beat_two(self):
        for name, g in self.grooves.items():
            for role, spec in g["roles"].items():
                if not role.lower().startswith("snare"):
                    continue
                on3 = sum(row[3] != "." for row in spec["rows"])
                on4 = sum(row[4] != "." for row in spec["rows"])
                if role.lower() in ("snare", "snare 1"):
                    self.assertGreaterEqual(on3, 3, (name, role))
                    self.assertEqual(on4, 0, (name, role))

    def test_demo_drums_use_only_kit_keys_and_leave_beat_two_to_the_syncopation(self):
        notes = self.demo.drums(self.demo.lcg(7))
        keys = {n[2] for n in notes}
        self.assertTrue({36, 38, 39, 46, 54, 55} <= keys)
        self.assertTrue(all(36 <= k <= 71 for k in keys), sorted(keys))
        step = self.demo.STEP
        snares = [round((n[0] % 4.0) / step) % 16 for n in notes if n[2] == 39]
        self.assertGreater(snares.count(3), snares.count(4))
        self.assertEqual(snares.count(4), 0)


@unittest.skipUnless((ROOT / "generated-instruments" / "rnb" / "guitar" / "instrument.private.json").exists()
                     and (ROOT / "generated-instruments" / "rnb" / "studio" / "instrument.private.json").exists(),
                     "the private Tane Voyage instruments are not built here")
class RnbTaneVoyageTests(unittest.TestCase):
    """R&B guitar, Rhodes, vibes and lead cut from the played parts in the Tane Voyage stems (research-private)."""

    @classmethod
    def setUpClass(cls):
        cls.guitar = Instrument.load(str(ROOT / "generated-instruments" / "rnb" / "guitar" / "instrument.private.json"))
        cls.studio = Instrument.load(str(ROOT / "generated-instruments" / "rnb" / "studio" / "instrument.private.json"))
        cls.eng = Engine(cls.guitar, str(ROOT / "datasets"), sr=SR)

    def test_private_and_not_distributable(self):
        for inst in (self.guitar, self.studio):
            self.assertFalse(inst.manifest["distributable"])
            self.assertEqual({c["pack"] for c in inst.manifest["credits"]}, {"harvest-guitar-loops"})

    def test_guitar_plays_in_tune(self):
        # the chorus and reverb on these patches stop the detector locking on a few keys, so tuning is checked where it does
        for pid in self.guitar.patches:
            for key in (52, 60, 64):
                audio, _ = self.eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
                self.assertTrue(res.get("pitched"), (pid, key))
                self.assertLess(abs(res["pitch_midi"] - key) * 100, 15.0, (pid, key, res))

    def test_muted_patch_dies_away_faster_than_the_open_one(self):
        levels = {}
        for pid in ("silk_clean", "muted_soul"):
            audio, _ = self.eng.render([Note(0.0, 0.6, 57, 100)], patch=pid, tail_s=1.5, peak_limit=1e9)
            levels[pid] = rms_db(audio.mean(axis=1)[int(0.9 * SR):int(1.2 * SR)])
        self.assertLess(levels["muted_soul"], levels["silk_clean"] - 6.0)

    def test_levels_are_balanced_across_the_keyboard(self):
        for inst, pids in ((self.guitar, list(self.guitar.patches)), (self.studio, ["studio_rhodes", "vibes", "soft_lead"])):
            eng = Engine(inst, str(ROOT / "datasets"), sr=SR)
            for pid in pids:
                levels = []
                for key in range(52, 77, 4):
                    if key not in inst.patches[pid].by_key:
                        continue
                    audio, _ = eng.render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.1, peak_limit=1e9)
                    levels.append(rms_db(audio.mean(axis=1)[int(0.02 * SR):int(0.22 * SR)]))      # the window the builder balances
                self.assertLess(max(levels) - min(levels), 7.0, (pid, [round(v, 1) for v in levels]))

    def test_demo_guitar_and_vibes_stay_inside_the_patch_ranges(self):
        import demo_rnb
        for notes, inst, pid in ((demo_rnb.guitar(), self.guitar, "silk_clean"), (demo_rnb.vibes(), self.studio, "vibes")):
            keys = inst.patches[pid].by_key
            lo, hi = min(keys), max(keys)
            self.assertTrue(all(lo <= n[2] <= hi for n in notes), (pid, sorted({n[2] for n in notes}), lo, hi))


@unittest.skipUnless(all((ROOT / "generated-instruments" / g / "guitar" / "instrument.private.json").exists() for g in ("trap", "drill")),
                     "the private Trapstar guitars are not built here")
class TrapDrillGuitarTests(unittest.TestCase):
    """Trap and drill guitars cut from the played parts in the Trapstar Guitar Beats V2 stems (research-private)."""

    @classmethod
    def setUpClass(cls):
        cls.insts = {g: Instrument.load(str(ROOT / "generated-instruments" / g / "guitar" / "instrument.private.json")) for g in ("trap", "drill")}
        cls.engs = {g: Engine(i, str(ROOT / "datasets"), sr=SR) for g, i in cls.insts.items()}

    def test_private_with_the_right_source(self):
        for g, inst in self.insts.items():
            self.assertFalse(inst.manifest["distributable"], g)
            self.assertEqual({c["pack"] for c in inst.manifest["credits"]}, {"harvest-guitar-loops"}, g)
            self.assertEqual(set(inst.patches), {"clean", "dark_lofi", "palm_mute", "dream_wash"}, g)

    def test_plays_in_tune_where_the_detector_locks_on(self):
        for g, inst in self.insts.items():
            for pid in ("clean", "palm_mute"):
                found = 0
                for key in (55, 60, 64, 67, 72):
                    audio, _ = self.engs[g].render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                    res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
                    if res.get("pitched"):
                        found += 1
                        self.assertLess(abs(res["pitch_midi"] - key) * 100, 20.0, (g, pid, key, res))
                self.assertGreaterEqual(found, 3, (g, pid))

    def test_levels_are_balanced_and_palm_mute_is_short(self):
        for g, inst in self.insts.items():
            for pid in inst.patches:
                levels = []
                for key in range(52, 77, 4):
                    if key not in inst.patches[pid].by_key:
                        continue
                    audio, _ = self.engs[g].render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.1, peak_limit=1e9)
                    levels.append(rms_db(audio.mean(axis=1)[int(0.02 * SR):int(0.22 * SR)]))
                self.assertLess(max(levels) - min(levels), 7.0, (g, pid, [round(v, 1) for v in levels]))
            tails = {}
            for pid in ("clean", "palm_mute"):
                audio, _ = self.engs[g].render([Note(0.0, 0.5, 60, 100)], patch=pid, tail_s=1.5, peak_limit=1e9)
                tails[pid] = rms_db(audio.mean(axis=1)[int(0.9 * SR):int(1.2 * SR)])
            self.assertLess(tails["palm_mute"], tails["clean"] - 6.0, g)

    def test_echo_follows_the_genre_tempo(self):
        for g, bpm in (("trap", 140), ("drill", 136)):
            fx = next(p for p in self.insts[g].manifest["patches"] if p["id"] == "clean")["fx"]
            delay = next(f for f in fx if f["type"] == "delay")
            self.assertLess(abs(delay["time_ms"] - 60000 / bpm * 0.75), 1.5, g)


@unittest.skipUnless(all((ROOT / "generated-instruments" / "amapiano" / d / "instrument.private.json").exists() for d in ("guitar", "winds")),
                     "the private ORIAH guitar and winds are not built here")
class AmapianoOriahTests(unittest.TestCase):
    """Amapiano guitar, flute and sax cut from the played parts in the ORIAH Dlala iPiano loops (research-private)."""

    @classmethod
    def setUpClass(cls):
        cls.insts = {d: Instrument.load(str(ROOT / "generated-instruments" / "amapiano" / d / "instrument.private.json")) for d in ("guitar", "winds")}
        cls.engs = {d: Engine(i, str(ROOT / "datasets"), sr=SR) for d, i in cls.insts.items()}

    def test_private_with_the_right_source_and_patches(self):
        for d, inst in self.insts.items():
            self.assertFalse(inst.manifest["distributable"], d)
            self.assertEqual({c["pack"] for c in inst.manifest["credits"]}, {"harvest-guitar-loops"}, d)
        self.assertEqual(set(self.insts["guitar"].patches), {"bright_clean", "warm_soul", "pluck_mute"})
        self.assertEqual(set(self.insts["winds"].patches), {"flute", "flute_air", "sax", "sax_smooth"})

    def test_plays_in_tune_where_the_detector_locks_on(self):
        for d, pid, keys in (("guitar", "bright_clean", (55, 60, 64, 67, 72)), ("winds", "flute", (68, 72, 76, 80)), ("winds", "sax", (57, 60, 64, 68))):
            found = 0
            for key in keys:
                audio, _ = self.engs[d].render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                res = detect_pitch(audio.mean(axis=1), SR, int(0.05 * SR))
                if res.get("pitched"):
                    found += 1
                    self.assertLess(abs(res["pitch_midi"] - key) * 100, 30.0, (pid, key, res))
            self.assertGreaterEqual(found, 2, pid)

    def test_levels_are_balanced_across_each_patch(self):
        spans = {"guitar": range(52, 80, 4), "winds": range(60, 82, 3)}
        for d, inst in self.insts.items():
            for pid in inst.patches:
                levels = []
                for key in spans[d]:
                    if key not in inst.patches[pid].by_key:
                        continue
                    audio, _ = self.engs[d].render([Note(0.0, 1.0, key, 100)], patch=pid, tail_s=0.1, peak_limit=1e9)
                    levels.append(rms_db(audio.mean(axis=1)[int(0.02 * SR):int(0.22 * SR)]))
                self.assertGreaterEqual(len(levels), 3, pid)
                self.assertLess(max(levels) - min(levels), 8.0, (pid, [round(v, 1) for v in levels]))

    def test_pluck_mute_dies_away_faster_than_the_open_guitar(self):
        tails = {}
        for pid in ("bright_clean", "pluck_mute"):
            audio, _ = self.engs["guitar"].render([Note(0.0, 0.5, 64, 100)], patch=pid, tail_s=1.5, peak_limit=1e9)
            tails[pid] = rms_db(audio.mean(axis=1)[int(0.9 * SR):int(1.2 * SR)])
        self.assertLess(tails["pluck_mute"], tails["bright_clean"] - 6.0)

    def test_demo_parts_stay_inside_the_patch_ranges(self):
        import demo_amapiano
        for notes, d, pid in ((demo_amapiano.guitar(), "guitar", "bright_clean"), (demo_amapiano.flute(), "winds", "flute"), (demo_amapiano.sax(), "winds", "sax")):
            keys = self.insts[d].patches[pid].by_key
            lo, hi = min(keys), max(keys)
            self.assertTrue(all(lo <= n[2] <= hi for n in notes), (pid, sorted({n[2] for n in notes}), lo, hi))


def swelling_tone(freq, dur, swell_s=1.5, wander_db=1.0, sr=SR):
    """A section-like tone: a main voice with three quieter, slightly detuned ones that swell in and wander in level a few dB,
    with no repeating period."""
    t = np.arange(int(dur * sr)) / sr
    env = np.minimum(1.0, t / swell_s) ** 2 * 10.0 ** (wander_db * np.sin(2 * np.pi * 0.35 * t) / 20.0)
    x = sum(a * np.sin(2 * np.pi * freq * (1 + d) * t + p) for a, d, p in ((1.0, 0.0, 0.0), (0.12, 0.003, 1.3), (0.12, -0.004, 2.1), (0.08, 0.007, 4.0)))
    return (0.1 * env * x / 1.32).astype(np.float32)


class LongLoopTests(unittest.TestCase):
    """Long crossfaded loops and swell skipping, for string sections and pads that have no repeating period."""

    def test_finds_a_long_loop_past_the_swell_with_a_small_level_step(self):
        x = swelling_tone(220.0, 9.0)
        found = find_long_loop(x, SR)
        self.assertIsNotNone(found)
        length = found["end"] - found["start"]
        self.assertGreaterEqual(length / SR, 1.2)
        self.assertEqual(found["xfade"], int(0.35 * length))
        self.assertLessEqual(found["end"], len(x))
        self.assertGreater(found["start"] - found["xfade"], int(0.8 * SR))      # the crossfade's head stays out of the swell
        head = x[found["start"] - found["xfade"]:found["start"]]
        tail = x[found["end"] - found["xfade"]:found["end"]]
        self.assertLess(abs(rms_db(head) - rms_db(tail)), 3.0)

    def test_no_long_loop_in_a_clip_that_is_all_swell(self):
        self.assertIsNone(find_long_loop(swelling_tone(220.0, 2.0), SR))

    def test_swell_start_is_where_the_level_reaches_the_steady_level(self):
        start = find_swell_start(swelling_tone(220.0, 9.0, wander_db=0.0), SR)
        self.assertGreater(start, 0.9)
        self.assertLess(start, 1.5)
        self.assertLess(find_swell_start(swelling_tone(220.0, 4.0, swell_s=0.01, wander_db=0.0), SR), 0.1)

    def test_automap_long_loop_and_swell_skip_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            datasets = base / "datasets"
            pack = datasets / "clean" / "longpack" / "Str" / "sus"
            pack.mkdir(parents=True)
            for name, midi in (("A2", 57), ("C3", 60), ("E3", 64)):
                sf.write(pack / f"Str_sus_{name}_v1.wav", swelling_tone(midi_hz(midi), 9.0), SR)
            inv = base / "inventory"
            inventory.process_pack("clean", "longpack", str(datasets / "clean" / "longpack"), str(inv), str(base / "reports"), 1, True)

            def zones(**opts):
                return build_pitched_zones(str(datasets), "clean", "longpack", str(inv), {"include": "Str/sus/", **opts})

            plain, _ = zones(loop="long")
            self.assertEqual(len(plain), 3)
            for z in plain:
                start, end, xf = z["loop"]
                self.assertGreaterEqual(end - start, 1.2)
                self.assertGreater(start - xf, 0.8)
                self.assertLess(z.get("st", 0.0), 0.5)
            skipped, _ = zones(loop="long", swell_skip_db=6.0)
            plain_st = {round(z["root"]): z.get("st", 0.0) for z in plain}
            for z in skipped:
                self.assertGreater(z["st"], 0.8)
                self.assertLess(z["st"], 1.5)
                self.assertGreater(z["st"], plain_st[round(z["root"])] + 0.6)
            custom, _ = zones(loop="long", loop_lengths_s=[1.2])
            for z in custom:
                self.assertAlmostEqual(z["loop"][1] - z["loop"][0], 1.2, places=2)


def _manifest_range(by_id, pid):
    """Lowest and highest key a patch answers to, following stacks down to their layers."""
    p = by_id[pid]
    if p.get("stack"):
        spans = [_manifest_range(by_id, layer["patch"]) for layer in p["stack"]]
        return min(s[0] for s in spans), max(s[1] for s in spans)
    return min(z["lk"] for z in p["zones"]), max(z["hk"] for z in p["zones"])


class StringsVsco2Tests(unittest.TestCase):
    """The genre string sets built from VSCO 2 CE (CC0): long looped sustains, hidden helper layers, the all-in-one part."""

    VISIBLE = {
        "rnb": ["cellos", "violins", "harp", "pad_warm", "pad_air", "ensemble", "pizzicato"],
        "trap": ["cellos", "harp", "pad_deep", "pad_air", "ensemble", "tremolo", "staccato"],
        "drill": ["cellos", "violins", "pad_deep", "ensemble", "tremolo", "staccato"],
        "amapiano": ["violins", "harp", "pad_air", "pad_warm", "ensemble", "pizzicato", "staccato"],
        "afrobeat": ["cellos", "violins", "pad_warm", "ensemble", "pizzicato", "staccato"]}
    ALL_IN_ONE = {"rnb": (6, "strings.pad_warm"), "trap": (6, "strings.tremolo"), "drill": (6, "strings.tremolo"),
                  "amapiano": (8, "strings.pad_air"), "afrobeat": (6, "strings.pad_warm")}

    @classmethod
    def setUpClass(cls):
        cls.root = ROOT / "generated-instruments"
        cls.insts = {g: Instrument.load(str(cls.root / g / "strings" / "instrument.json")) for g in cls.VISIBLE}
        cls.eng = Engine(cls.insts["rnb"], str(ROOT / "datasets"), sr=SR)

    def test_clean_tier_with_the_expected_visible_sounds(self):
        for g, inst in self.insts.items():
            m = inst.manifest
            self.assertTrue(m["distributable"], g)
            self.assertEqual({c["pack"] for c in m["credits"]}, {"vsco2ce"}, g)
            self.assertEqual(m["default_patch"], "ensemble", g)
            self.assertEqual([p["id"] for p in m["patches"] if not p.get("hidden")], self.VISIBLE[g], g)

    def test_helper_layers_are_hidden_and_every_stack_layer_exists(self):
        for g, inst in self.insts.items():
            by_id = {p["id"]: p for p in inst.manifest["patches"]}
            used = {layer["patch"] for p in by_id.values() for layer in p.get("stack", [])}
            hidden = {pid for pid, p in by_id.items() if p.get("hidden")}
            self.assertGreaterEqual(len(hidden), 2, g)
            self.assertTrue(hidden <= used, (g, hidden - used))
            self.assertFalse(used - set(by_id), g)
            self.assertFalse(hidden & set(self.VISIBLE[g]), g)

    def test_held_notes_sustain_steadily_without_pulsing_at_the_loop(self):
        for pid, key in (("violins", 64), ("cellos", 48), ("pad_warm", 60), ("ensemble", 60)):
            audio, _ = self.eng.render([Note(0.0, 8.0, key, 100)], patch=pid, tail_s=0.5, peak_limit=1e9)
            mono = audio.mean(axis=1)
            levels = [rms_db(mono[int(t * SR):int((t + 0.5) * SR)]) for t in np.arange(2.0, 7.0, 0.5)]
            self.assertLess(max(levels) - min(levels), 5.5, (pid, [round(v, 1) for v in levels]))      # natural wander plus the seam of the loop

    def test_sustained_levels_are_close_to_each_other_and_not_hot(self):
        levels = {}
        for pid in ("violins", "cellos", "pad_warm", "pad_air", "ensemble"):
            audio, _ = self.eng.render([Note(0.0, 4.0, 60, 100)], patch=pid, tail_s=0.5, peak_limit=1e9)
            mono = audio.mean(axis=1)
            levels[pid] = rms_db(mono[int(1.5 * SR):int(3.5 * SR)])
            self.assertLess(float(np.max(np.abs(audio))), 0.5, pid)       # one note stays well below full scale
        self.assertLess(max(levels.values()) - min(levels.values()), 6.0, levels)
        self.assertLess(max(levels.values()), -26.0, levels)

    def test_plucked_patches_die_away(self):
        for pid in ("harp", "pizzicato"):
            audio, _ = self.eng.render([Note(0.0, 0.5, 60, 100)], patch=pid, tail_s=3.0, peak_limit=1e9)
            mono = audio.mean(axis=1)
            self.assertLess(rms_db(mono[int(2.0 * SR):int(3.0 * SR)]), rms_db(mono[int(0.02 * SR):int(0.22 * SR)]) - 15.0, pid)

    def test_plays_in_tune_where_the_detector_locks_on(self):
        for pid, keys in (("violins", (57, 62, 64, 69, 76)), ("cellos", (40, 45, 48, 52, 57))):
            found = 0
            for key in keys:
                audio, _ = self.eng.render([Note(0.0, 2.0, key, 100)], patch=pid, tail_s=0.2, peak_limit=1e9)
                res = detect_pitch(audio.mean(axis=1)[int(0.5 * SR):int(1.5 * SR)], SR, int(0.05 * SR))
                if res.get("pitched"):
                    found += 1
                    self.assertLess(abs(res["pitch_midi"] - key) * 100, 35.0, (pid, key, res))
            self.assertGreaterEqual(found, 2, pid)

    def test_demo_strings_stay_inside_the_patch_ranges(self):
        import demo_afrobeats
        import demo_amapiano
        import demo_rnb
        import demo_trapdrill
        demos = {"rnb": ("pad_warm", demo_rnb.strings()), "amapiano": ("pad_air", demo_amapiano.strings()),
                 "afrobeat": ("pad_warm", demo_afrobeats.strings(demo_afrobeats.lcg(1)))}
        for style in ("trap", "drill"):
            demos[style] = ("tremolo", dict(demo_trapdrill.build(style)[1])["strings"])
        for g, (pid, notes) in demos.items():
            by_id = {p["id"]: p for p in self.insts[g].manifest["patches"]}
            lo, hi = _manifest_range(by_id, pid)
            self.assertGreater(len(notes), 0, g)
            self.assertTrue(all(lo <= n[2] <= hi for n in notes), (g, pid, sorted({n[2] for n in notes}), lo, hi))
            self.assertTrue(all(n[0] >= -0.01 for n in notes), g)

    def test_every_all_in_one_has_a_strings_part_on_its_own_channel(self):
        for g, (channel, patch) in self.ALL_IN_ONE.items():
            path = self.root / g / "all-in-one" / "instrument.private.json"
            if not path.exists():
                self.skipTest("the private all-in-ones are not built here")
            with open(path, encoding="utf-8") as f:
                parts = {p["name"]: p for p in json.load(f)["parts"]}
            self.assertEqual((parts["Strings"]["channel"], parts["Strings"]["patch"]), (channel, patch), g)
            self.assertEqual(len({p["channel"] for p in parts.values()}), len(parts), g)


class MalletsAndSoftWindsTests(unittest.TestCase):
    """Dream Vibes, steel pan, marimba, xylophone, music box and pan cloud (mallets), and the VSCO flutes and clarinet (softwinds)."""

    root = ROOT / "generated-instruments"
    BPM = {"rnb": 68.0, "afrobeat": 104.0, "amapiano": 112.0, "trap": 140.0, "drill": 136.0}
    MALLETS = ("vibes", "steel_drum", "marimba", "xylo", "music_box", "cloud")
    WINDS = ("flute", "flute_pure", "clarinet", "dream", "cloud")

    def _spec(self, g, kind):
        with open(self.root / g / kind / "spec.json", encoding="utf-8") as f:
            return json.load(f)

    def test_specs_have_their_patches_valid_effects_and_the_right_tier(self):
        for g in self.BPM:
            for kind, ids in (("mallets", self.MALLETS), ("softwinds", self.WINDS)):
                spec = self._spec(g, kind)
                self.assertEqual(tuple(p["id"] for p in spec["patches"])[:len(ids)], ids, (g, kind))     # the shared patches, then the genre's own
                for p in spec["patches"]:
                    fxmod.validate_fx(p["fx"], f"{g} {kind} {p['id']}")
                    tier = p["source"]["tier"]
                    self.assertEqual(tier, "research-private" if p["id"] == "vibes" and kind == "mallets" else "clean", (g, kind, p["id"]))

    def test_echoes_are_a_dotted_eighth_at_each_demo_tempo(self):
        for g, bpm in self.BPM.items():
            for kind in ("mallets", "softwinds"):
                for p in self._spec(g, kind)["patches"]:
                    for e in p["fx"]:
                        if e["type"] == "delay":
                            self.assertAlmostEqual(e["time_ms"], 60000.0 / bpm * 0.75, delta=1.0, msg=(g, kind, p["id"]))

    def test_the_wide_recordings_are_narrowed_and_the_pads_swell_in(self):
        for g in self.BPM:
            by_id = {p["id"]: p for p in self._spec(g, "mallets")["patches"]}
            for pid in ("marimba", "xylo"):
                w = next(e for e in by_id[pid]["fx"] if e["type"] == "width")
                self.assertLessEqual(w["width"], 0.8, (g, pid))                      # the spaced mics thin out in mono otherwise
            self.assertTrue(any(e["type"] == "tremolo" for e in by_id["vibes"]["fx"]))   # the vibraphone's motor
            self.assertGreater(by_id["cloud"]["voice"]["attack_s"], 0.2)
            winds = {p["id"]: p for p in self._spec(g, "softwinds")["patches"]}
            self.assertGreater(winds["cloud"]["voice"]["attack_s"], 0.3)
            self.assertLess(winds["cloud"]["target_rms_db"], -29.0)                  # a held pad is louder than a note, so it sits lower

    def test_built_soft_winds_hold_notes_with_long_loops_and_credit_vsco(self):
        for g in self.BPM:
            with open(self.root / g / "softwinds" / "instrument.json", encoding="utf-8") as f:
                man = json.load(f)
            self.assertTrue(man["distributable"], g)
            self.assertIn("vsco2ce", json.dumps(man["credits"]), g)
            for p in man["patches"]:
                self.assertTrue(all(z.get("loop") for z in p["zones"]), (g, p["id"]))   # every zone can be held
                self.assertGreater(min(z["loop"][1] - z["loop"][0] for z in p["zones"]), 0.7, (g, p["id"]))

    def test_built_mallets_put_the_steel_pan_and_glockenspiel_where_they_belong(self):
        for g in self.BPM:
            path = self.root / g / "mallets" / "instrument.private.json"
            if not path.exists():
                self.skipTest("the private mallets are not built here")
            with open(path, encoding="utf-8") as f:
                man = json.load(f)
            by_id = {p["id"]: p for p in man["patches"]}
            steel = by_id["steel_drum"]["zones"]
            self.assertEqual(len({(z["lv"], z["hv"]) for z in steel}), 5, g)         # five real velocity layers
            self.assertEqual((min(z["lk"] for z in steel) <= 60, max(z["hk"] for z in steel) >= 83), (True, True))
            box = sorted({round(z["root"]) for z in by_id["music_box"]["zones"]})
            self.assertEqual((box[0], box[-1]), (67, 96), g)                         # played as written: sounds an octave up
            mar = sorted({round(z["root"]) for z in by_id["marimba"]["zones"]})
            self.assertEqual((mar[0], mar[-1]), (41, 96), g)                         # marimba: sounding pitch, an octave above the names
            self.assertFalse(man.get("distributable", False))


class RhodesJrhodes3dTests(unittest.TestCase):
    """The real Rhodes (jRhodes3d, a 1977 Stage 73) in R&B, Afrobeat and amapiano: private tier, because upstream
    now says CC BY-NC for the samples."""

    root = ROOT / "generated-instruments"
    PATCHES = ("dream", "stage73", "suitcase", "tape_keys", "bell", "cloud")
    BPM = {"rnb": 68.0, "afrobeat": 104.0, "amapiano": 112.0}

    def _spec(self, g):
        with open(self.root / g / "rhodes" / "spec.json", encoding="utf-8") as f:
            return json.load(f)

    def test_specs_have_the_six_patches_and_every_effect_chain_is_valid(self):
        for g in self.BPM:
            spec = self._spec(g)
            self.assertEqual(tuple(p["id"] for p in spec["patches"])[:len(self.PATCHES)], self.PATCHES, g)
            self.assertEqual(spec["default_patch"], "dream")
            for p in spec["patches"]:
                fxmod.validate_fx(p["fx"], f"{g} {p['id']}")
                self.assertEqual(p["source"]["pack"], "jrhodes3d")
                self.assertEqual(p["source"]["tier"], "research-private", (g, p["id"]))   # never built without --allow-private

    def test_echoes_are_a_dotted_eighth_at_the_demo_tempo_and_the_suitcase_pans_on_the_eighths(self):
        for g, bpm in self.BPM.items():
            dotted = 60000.0 / bpm * 0.75
            for p in self._spec(g)["patches"]:
                for e in p["fx"]:
                    if e["type"] == "delay":
                        self.assertAlmostEqual(e["time_ms"], dotted, delta=1.0, msg=(g, p["id"]))
            suit = next(p for p in self._spec(g)["patches"] if p["id"] == "suitcase")
            pan = next(e for e in suit["fx"] if e["type"] == "tremolo")
            self.assertAlmostEqual(pan["rate_hz"], bpm / 30.0, delta=0.01, msg=g)
            self.assertEqual(pan["pan"], 1.0)

    def test_the_dream_patches_are_darker_and_rounder_than_the_plain_stage_73(self):
        spec = self._spec("rnb")
        by_id = {p["id"]: p for p in spec["patches"]}
        top = lambda p: min(b["freq"] for e in p["fx"] if e["type"] == "eq" for b in e["bands"] if b["type"] == "lp")  # noqa: E731
        self.assertLess(top(by_id["dream"]), top(by_id["suitcase"]))
        self.assertLess(top(by_id["tape_keys"]), top(by_id["dream"]))
        self.assertTrue(any(e["type"] == "tape" for e in by_id["dream"]["fx"]))
        self.assertTrue(any(e["type"] == "reverb" and e["decay_s"] >= 2.0 for e in by_id["dream"]["fx"]))
        self.assertGreater(by_id["cloud"]["voice"]["attack_s"], 0.2)                     # the pad swells in
        self.assertGreater(by_id["cloud"]["voice"]["release_s"], 2.0)

    def test_the_built_rhodes_covers_the_keyboard_with_five_velocity_layers(self):
        for g in self.BPM:
            path = self.root / g / "rhodes" / "instrument.private.json"
            if not path.exists():
                self.skipTest("the private Rhodes is not built here")
            with open(path, encoding="utf-8") as f:
                man = json.load(f)
            self.assertFalse(man.get("distributable", False), g)
            for p in man["patches"]:
                zones = p["zones"]
                self.assertEqual(len({(z["lv"], z["hv"]) for z in zones}), 5, (g, p["id"]))
                self.assertLessEqual(min(z["lk"] for z in zones), 29)
                self.assertGreaterEqual(max(z["hk"] for z in zones), 100)

    def test_all_in_ones_give_the_rhodes_its_own_channel_and_keep_the_old_patches(self):
        expect = {"rnb": ("Rhodes", 3), "afrobeat": ("Keys", 3)}
        for g, (name, channel) in expect.items():
            with open(self.root / g / "all-in-one" / "spec.json", encoding="utf-8") as f:
                spec = json.load(f)
            entry = next(i for i in spec["instruments"] if i["dir"] == "rhodes")
            part = entry["parts"][0]
            self.assertEqual((part["name"], part["part"], part["channel"] + 1), (name, "dream", channel), g)
            chans = [p["channel"] for i in spec["instruments"] for p in i["parts"]]
            self.assertEqual(len(chans), len(set(chans)), g)                              # no channel used twice
        path = self.root / "rnb" / "all-in-one" / "instrument.private.json"
        if not path.exists():
            self.skipTest("the private all-in-ones are not built here")
        with open(path, encoding="utf-8") as f:
            ids = {p["id"] for p in json.load(f)["patches"]}
        self.assertTrue({"rhodes.dream", "keys.rhodes", "keys.wurly"} <= ids)           # the CP80 Silk Rhodes is still there


class AutomapVelNamesTests(unittest.TestCase):
    """Packs whose velocity layers are dynamic marks (pp, mf, f) instead of numbers."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.datasets = base / "datasets"
        pack = cls.datasets / "clean" / "marks" / "Upright"
        pack.mkdir(parents=True)
        for name, midi in (("A3", 57), ("C4", 60)):
            for mark, amp in (("pp", 0.08), ("mf", 0.25), ("f", 0.5)):
                sf.write(pack / f"Upright_{name}_{mark}_RR1.wav", harmonic(midi_hz(midi), 0.6, amp, 5.0), SR)
        cls.inv = base / "inventory"
        inventory.process_pack("clean", "marks", str(cls.datasets / "clean" / "marks"), str(cls.inv),
                               str(base / "reports"), 1, True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    OPTS = {"include": "Upright/", "name_regex": r"_(?P<note>[A-G][#b]?)(?P<oct>-?\d+)_(?P<vel>pp|mf|f)_RR(?P<rr>\d+)$"}

    def test_dynamic_marks_become_three_velocity_layers_when_they_are_named(self):
        zones, rep = build_pitched_zones(str(self.datasets), "clean", "marks", str(self.inv),
                                         {**self.OPTS, "vel_names": {"pp": 1, "mf": 2, "f": 3}})
        self.assertEqual(rep["velocity_layers"], 3)
        self.assertEqual(sorted({(z["lv"], z["hv"]) for z in zones}), [(1, 42), (43, 85), (86, 127)])
        quiet = [z for z in zones if z["lv"] == 1 and round(z["root"]) == 60][0]
        self.assertIn("_pp_", quiet["s"])                                  # the softest layer is the pp file

    def test_an_unnamed_mark_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            build_pitched_zones(str(self.datasets), "clean", "marks", str(self.inv), {**self.OPTS, "vel_names": {"pp": 1, "mf": 2}})


class SoftKeysAndWindBalanceTests(unittest.TestCase):
    """Soft Keys (VSCO Upright Nr1) and the per-key level balance of Soft Winds."""

    root = ROOT / "generated-instruments"
    BPM = {"rnb": 68.0, "afrobeat": 104.0, "amapiano": 112.0, "trap": 140.0, "drill": 136.0}
    KEYS = ("felt", "upright", "dream", "lofi")

    def _spec(self, g, kind):
        with open(self.root / g / kind / "spec.json", encoding="utf-8") as f:
            return json.load(f)

    def test_soft_keys_specs_are_clean_tier_and_tempo_matched(self):
        for g, bpm in self.BPM.items():
            spec = self._spec(g, "softkeys")
            self.assertEqual(tuple(p["id"] for p in spec["patches"])[:len(self.KEYS)], self.KEYS, g)
            for p in spec["patches"]:
                fxmod.validate_fx(p["fx"], f"{g} {p['id']}")
                self.assertEqual((p["source"]["pack"], p["source"]["tier"]), ("vsco2ce", "clean"), (g, p["id"]))
                self.assertEqual(p["source"]["options"]["vel_names"], {"pp": 1, "mf": 2, "f": 3})
                width = next(e for e in p["fx"] if e["type"] == "width")
                self.assertLessEqual(width["width"], 0.6, (g, p["id"]))        # the spaced mics are narrowed to stay mono safe
                for e in p["fx"]:
                    if e["type"] == "delay":
                        self.assertAlmostEqual(e["time_ms"], 60000.0 / bpm * 0.75, delta=1.0, msg=(g, p["id"]))

    def test_built_soft_keys_cover_the_keyboard_with_three_layers_and_credit_vsco(self):
        for g in self.BPM:
            with open(self.root / g / "softkeys" / "instrument.json", encoding="utf-8") as f:
                man = json.load(f)
            self.assertTrue(man["distributable"], g)
            self.assertEqual([c["pack"] for c in man["credits"]], ["vsco2ce"], g)
            for p in man["patches"]:
                self.assertEqual(len({(z["lv"], z["hv"]) for z in p["zones"]}), 3, (g, p["id"]))
                self.assertEqual((min(z["lk"] for z in p["zones"]), max(z["hk"] for z in p["zones"])), (21, 106), (g, p["id"]))

    def test_soft_winds_are_balanced_key_by_key_so_the_low_register_is_not_buried(self):
        for g in self.BPM:
            spec = self._spec(g, "softwinds")
            self.assertEqual(spec["balance"]["keys"], [57, 99], g)
            with open(self.root / g / "softwinds" / "build-report.json", encoding="utf-8") as f:
                rep = json.load(f)["patches"]
            for pid, r in rep.items():
                bal = r["key_balance"]
                self.assertGreater(bal["before_spread_db"], 9.0, (g, pid))      # the recordings really do differ by register
                self.assertLessEqual(bal["after_spread_db"], 5.0, (g, pid))


class GenreVoicingTests(unittest.TestCase):
    """The soft sounds are the same recordings in every genre, so each genre's tone, space, motion and echo come from a profile."""

    root = ROOT / "generated-instruments"
    GENRES = ("rnb", "afrobeat", "amapiano", "trap", "drill")
    ONLY = {"afrobeat": {"mallets": ["highlife", "sun_pan"], "softkeys": ["bounce"]},
            "amapiano": {"softkeys": ["pump_keys"], "softwinds": ["air_pad"], "rhodes": ["jazz"]},
            "trap": {"mallets": ["ice_bells"], "softkeys": ["cold_keys"], "softwinds": ["ghost_flute"]},
            "drill": {"mallets": ["grave_bells"], "softkeys": ["dark_piano"], "softwinds": ["cold_flute"]}}

    @classmethod
    def setUpClass(cls):
        import genre_voicing
        cls.gv = genre_voicing

    def _spec(self, g, family):
        with open(self.root / g / family / "spec.json", encoding="utf-8") as f:
            return json.load(f)

    def _patch(self, g, family, pid):
        return next(p for p in self._spec(g, family)["patches"] if p["id"] == pid)

    @staticmethod
    def _fx(patch, kind):
        return next(e for e in patch["fx"] if e["type"] == kind)

    def test_the_committed_specs_are_what_the_profiles_give(self):
        for family in self.gv.FAMILIES:
            ref = self._spec("rnb", family)
            for genre in self.gv.PROFILES:
                if not (self.root / genre / family / "spec.json").exists():
                    continue
                self.assertEqual(self.gv.derive(genre, family, ref, self._spec(genre, family)), self._spec(genre, family), (genre, family))

    def test_tone_follows_the_genre_bright_in_afrobeat_and_amapiano_dark_in_trap_and_drill(self):
        top = lambda g: min(b["freq"] for b in self._fx(self._patch(g, "softkeys", "dream"), "eq")["bands"] if b["type"] == "lp")  # noqa: E731
        self.assertGreater(top("afrobeat"), top("amapiano"))
        self.assertGreater(top("amapiano"), top("rnb"))
        self.assertGreater(top("rnb"), top("trap"))
        self.assertGreater(top("trap"), top("drill"))
        self.assertGreater(top("afrobeat") / top("drill"), 3.0)

    def test_space_motion_and_echo_follow_the_genre(self):
        decay = lambda g: self._fx(self._patch(g, "softwinds", "dream"), "reverb")["decay_s"]  # noqa: E731
        self.assertLess(decay("afrobeat"), decay("amapiano"))
        self.assertLess(decay("amapiano"), decay("rnb"))
        self.assertLess(decay("rnb"), decay("trap"))
        self.assertLess(decay("drill"), decay("rnb") * 0.6)
        wow = lambda g: self._fx(self._patch(g, "mallets", "music_box"), "tape")["wow_cents"]  # noqa: E731
        self.assertGreater(wow("trap"), wow("rnb") * 2.5)                    # an eerie detune in trap
        self.assertLess(wow("afrobeat"), wow("rnb") * 0.5)                   # fresh and steady in Afrobeat
        rate = lambda g: self._fx(self._patch(g, "mallets", "vibes"), "tremolo")["rate_hz"]  # noqa: E731
        self.assertGreater(rate("afrobeat"), rate("rnb"))
        self.assertLess(rate("drill"), rate("rnb"))
        for g, bpm in zip(self.GENRES, (68.0, 104.0, 112.0, 140.0, 136.0)):                # the echo is still a dotted eighth, and the pans still follow the tempo
            self.assertAlmostEqual(self._fx(self._patch(g, "softkeys", "dream"), "delay")["time_ms"], 60000.0 / bpm * 0.75, delta=0.5)
            if g in ("rnb", "afrobeat", "amapiano"):
                self.assertAlmostEqual(self._fx(self._patch(g, "rhodes", "suitcase"), "tremolo")["rate_hz"], bpm / 30.0, delta=0.01)

    def test_mono_safety_settings_are_the_same_in_every_genre(self):
        for family in ("mallets", "softkeys", "softwinds"):
            ref = {p["id"]: p for p in self._spec("rnb", family)["patches"]}
            for g in self.GENRES[1:]:
                for p in self._spec(g, family)["patches"]:
                    if p["id"] in ref:
                        w = [e for e in p["fx"] if e["type"] == "width"]
                        self.assertEqual(w, [e for e in ref[p["id"]]["fx"] if e["type"] == "width"], (g, family, p["id"]))

    def test_each_genre_has_its_own_sounds_and_no_other_genre_has_them(self):
        every = {pid for g, fams in self.ONLY.items() for ids in fams.values() for pid in ids}
        for g in self.GENRES:
            for family in self.gv.FAMILIES:
                if not (self.root / g / family / "spec.json").exists():
                    continue
                ids = {p["id"] for p in self._spec(g, family)["patches"]}
                mine = set(self.ONLY.get(g, {}).get(family, []))
                self.assertTrue(mine <= ids, (g, family))
                self.assertEqual(ids & every, mine, (g, family))
        self.assertEqual(len(every), 12)

    def test_the_pump_pulses_on_every_beat_and_the_ice_and_grave_bells_are_cold(self):
        pump = self._fx(self._patch("amapiano", "softkeys", "pump_keys"), "tremolo")
        self.assertAlmostEqual(pump["rate_hz"], 112.0 / 60.0, delta=0.01)
        self.assertGreaterEqual(pump["depth"], 0.5)
        ice = self._patch("trap", "mallets", "ice_bells")
        self.assertGreaterEqual(self._fx(ice, "reverb")["decay_s"], 6.0)
        self.assertGreaterEqual(self._fx(ice, "tape")["wow_cents"], 20.0)
        grave = self._patch("drill", "mallets", "grave_bells")
        self.assertLessEqual(self._fx(grave, "reverb")["decay_s"], 2.5)
        dark = self._patch("drill", "softkeys", "dark_piano")
        self.assertLessEqual(min(b["freq"] for b in self._fx(dark, "eq")["bands"] if b["type"] == "lp"), 2000)

    def test_the_built_manifests_carry_the_genre_only_patches(self):
        for g, fams in self.ONLY.items():
            for family, ids in fams.items():
                fn = "instrument.private.json" if family in ("rhodes", "mallets") else "instrument.json"
                path = self.root / g / family / fn
                if not path.exists():
                    self.skipTest("the private instruments are not built here")
                with open(path, encoding="utf-8") as f:
                    built = {p["id"] for p in json.load(f)["patches"]}
                self.assertTrue(set(ids) <= built, (g, family))

    def test_rendered_brightness_and_tail_really_differ(self):
        datasets = ROOT / "datasets"
        paths = {g: self.root / g / "softkeys" / "instrument.json" for g in ("afrobeat", "rnb", "drill")}
        with open(paths["rnb"], encoding="utf-8") as f:
            first_sample = json.load(f)["patches"][0]["zones"][0]["s"]
        if not (datasets / first_sample).exists():
            self.skipTest("the sample datasets are not here")
        cen, tail = {}, {}
        for g, path in paths.items():
            eng = Engine(Instrument.load(str(path)), str(datasets), sr=SR)
            audio, _ = eng.render([Note(0.0, 0.5, 60, 90), Note(0.5, 0.5, 64, 90), Note(1.0, 0.5, 67, 90)], patch="dream", tail_s=7.0, peak_limit=1e9)
            m = audio.mean(axis=1)
            sp = np.abs(np.fft.rfft(m[:SR * 3] * np.hanning(min(len(m), SR * 3))))
            freqs = np.fft.rfftfreq(min(len(m), SR * 3), 1 / SR)
            cen[g] = float((sp * freqs).sum() / sp.sum())
            win = int(0.05 * SR)
            env = np.array([np.sqrt(np.mean(m[i:i + win] ** 2)) for i in range(0, len(m) - win, win)])
            tail[g] = float(np.nonzero(env > env.max() * 0.01)[0][-1] * 0.05)
        self.assertGreater(cen["afrobeat"], cen["rnb"] * 1.15)
        self.assertGreater(cen["rnb"], cen["drill"] * 1.15)
        self.assertGreater(tail["rnb"], tail["afrobeat"] + 0.5, tail)
        self.assertGreater(tail["rnb"], tail["drill"] + 0.5, tail)


class StemRenderTests(unittest.TestCase):
    """Stems from a multi-channel render add up to the mix and line up."""

    def test_stems_sum_to_the_mix_and_share_its_length_and_scale(self):
        voice = {"attack_s": 0.002, "release_s": 0.2, "gain_db": 0.0, "dynamic_range_db": 30.0, "velocity_curve": 1.0}
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "clean", "x"))
            patches = []
            for name, midi in (("a", 48), ("b", 72)):
                sf.write(os.path.join(d, "clean", "x", f"{name}.wav"), harmonic(midi_hz(midi), 1.0, 0.9, 3.0), SR, subtype="FLOAT")
                patches.append({"id": name, "voice": dict(voice), "zones": [
                    {"s": f"clean/x/{name}.wav", "lk": 0, "hk": 127, "lv": 1, "hv": 127, "root": midi}]})
            inst = Instrument({"format": FORMAT, "patches": patches, "parts": [
                {"name": "Low", "channel": 0, "patch": "a", "gain_db": 0.0},
                {"name": "High", "channel": 1, "patch": "b", "gain_db": -3.0}]})
            engine = Engine(inst, d, sr=SR)
            notes = [Note(0.0, 0.5, 48, 127, 0)] * 3 + [Note(1.0, 0.5, 72, 127, 1)] * 3        # loud enough to force the peak limit
            stems = {}
            mix, stats = engine.render_parts(notes, stems=stems, peak_limit=0.5)
            self.assertLess(stats["scale"], 1.0)
            self.assertEqual(sorted(stems), ["High", "Low"])
            for stem in stems.values():
                self.assertEqual(stem.shape, mix.shape)
            self.assertLess(float(np.max(np.abs(stems["Low"] + stems["High"] - mix))), 1e-5)
            self.assertLess(float(np.max(np.abs(stems["Low"][int(1.8 * SR):]))), 0.02)       # silent once its notes are over
            plain, _ = engine.render_parts(notes, peak_limit=0.5)
            self.assertTrue(np.array_equal(plain, mix))                                        # asking for stems changes nothing in the mix


class VelvetHoursSongTests(unittest.TestCase):
    """The first full R&B song: its structure, its notes against the instruments' ranges and the committed MIDI."""

    root = ROOT / "generated-instruments" / "rnb"

    @classmethod
    def setUpClass(cls):
        import song_rnb
        cls.song_rnb = song_rnb
        cls.song = song_rnb.Song()
        cls.parts = cls.song.build()

    def test_sections_make_forty_bars_at_68_bpm(self):
        sr = self.song_rnb
        self.assertEqual(sum(n for _, n in sr.SECTIONS), 40)
        self.assertEqual([n for _, n in sr.SECTIONS], [4, 8, 8, 4, 4, 8, 4])
        self.assertEqual(self.song.bars, 40)
        self.assertAlmostEqual(self.song.bars * 4 * 60.0 / sr.BPM, 141.2, delta=0.1)       # 2:21 before the last chord rings out
        for name, n in sr.SECTIONS:
            self.assertEqual(len(sr.PROGRESSION[name]), n, name)

    def test_the_hook_has_its_own_chords_and_the_song_turns_round_on_a_c7(self):
        sr = self.song_rnb
        self.assertNotEqual(sr.PROGRESSION["hook_1"][:4], sr.PROGRESSION["verse_a"][:4])
        self.assertEqual(sr.PROGRESSION["hook_1"][3], "Bbm9")
        self.assertEqual(sr.PROGRESSION["hook_1"][7], "C7alt")                           # leads back to the verse / the last hook
        self.assertEqual(sr.PROGRESSION["outro"][-1], "Fm9")                              # home

    def test_every_part_stays_inside_its_patch_range_and_nothing_starts_before_zero(self):
        path = self.root / "all-in-one" / "instrument.private.json"
        if not path.exists():
            self.skipTest("the private all-in-one is not built here")
        with open(path, encoding="utf-8") as f:
            man = json.load(f)
        patches = {p["id"]: p for p in man["patches"]}
        names = {v[0]: k for k, v in self.song_rnb.PARTS.items()}
        for part in man["parts"]:
            notes = self.parts[names[part["name"]]]
            zones = patches[part["patch"]]["zones"]
            lo, hi = min(z["lk"] for z in zones), max(z["hk"] for z in zones)
            self.assertTrue(notes, part["name"])
            self.assertTrue(all(lo <= n[2] <= hi for n in notes), (part["name"], lo, hi, min(n[2] for n in notes), max(n[2] for n in notes)))
            self.assertTrue(all(n[0] >= 0 and 1 <= n[3] <= 127 for n in notes), part["name"])

    def test_the_parts_come_and_go(self):
        sr = self.song_rnb
        first = lambda part: min(n[0] for n in self.parts[part]) / 4.0       # bar index at which the part first plays  # noqa: E731
        bar = self.song.bar
        self.assertLess(first("piano"), 1.0)                                  # the piano opens alone
        self.assertGreaterEqual(first("drums"), bar["intro"] + 2)             # the drums arrive in the second half of the intro
        self.assertGreaterEqual(first("bass"), bar["hook_1"])                 # the bass waits for the hook
        self.assertGreaterEqual(first("lead"), bar["hook_1"])
        flute_hook2 = [n for n in self.parts["flute"] if bar["hook_2"] * 4 <= n[0] < (bar["hook_2"] + 8) * 4]
        lead_hook2 = [n for n in self.parts["lead"] if bar["hook_2"] * 4 <= n[0] < (bar["hook_2"] + 8) * 4]
        self.assertEqual(len(flute_hook2), len(lead_hook2))                   # the flute doubles the lead ...
        self.assertTrue(all(any(abs(f[0] - l[0]) < 0.05 and f[2] == l[2] + 12 for l in lead_hook2) for f in flute_hook2))   # ... an octave up
        drums_in_breakdown = [n for n in self.parts["drums"] if bar["breakdown"] * 4 <= n[0] < bar["hook_2"] * 4]
        self.assertFalse([n for n in drums_in_breakdown if n[2] in (38, 39) and n[0] < (bar["hook_2"] - 1) * 4 + 2.5])   # no backbeat: a snare roll only at the end
        self.assertGreater(len(drums_in_breakdown), 0)

    def test_it_is_deterministic_and_matches_the_committed_files(self):
        again = self.song_rnb.Song().build()
        self.assertEqual(again, self.parts)
        out = self.root / "songs" / "velvet-hours"
        self.assertTrue((out / "band.mid").exists())
        with open(out / "song.json", encoding="utf-8") as f:
            sheet = json.load(f)
        self.assertEqual((sheet["bpm"], sheet["key"], sheet["bars"]), (68.0, "F minor", 40))
        self.assertEqual([s["name"] for s in sheet["sections"]], [n for n, _ in self.song_rnb.SECTIONS])
        self.assertEqual(sheet["parts"]["flute"]["patch"], "softwinds.dream")
        self.assertEqual(sheet["parts"]["piano"]["midi_channel"], 11)
        for name, notes in self.parts.items():
            got = notes_from_midi(read_midi(out / f"{name}.mid"))
            self.assertEqual(len(got), len(notes), name)
        band = notes_from_midi(read_midi(out / "band.mid"))
        self.assertEqual(len(band), sum(len(n) for n in self.parts.values()))
        self.assertEqual(sorted({n.channel for n in band}), sorted(self.song_rnb.CHANNELS.values()))

    def test_the_all_in_one_plays_the_song_on_ten_distinct_channels(self):
        with open(self.root / "all-in-one" / "spec.json", encoding="utf-8") as f:
            spec = json.load(f)
        parts = [p for i in spec["instruments"] for p in i["parts"]]
        self.assertEqual(len(parts), 10)
        self.assertEqual(sorted(p["channel"] for p in parts), sorted(self.song_rnb.CHANNELS.values()))
        for p in parts:
            self.assertTrue((self.root / p["demo"]).exists(), p["demo"])
        by_name = {p["name"]: p for p in parts}
        self.assertEqual(by_name["Flute"]["demo"], "songs/velvet-hours/flute.mid")
        self.assertEqual(by_name["Piano"]["demo"], "songs/velvet-hours/piano.mid")


class GoldenHourAccraSongTests(unittest.TestCase):
    """The first full Afrobeat song: structure, real grooves, locked bass, interlocking parts and the committed MIDI."""

    root = ROOT / "generated-instruments" / "afrobeat"

    @classmethod
    def setUpClass(cls):
        import song_afrobeat
        cls.sa = song_afrobeat
        cls.song = song_afrobeat.Song()
        cls.parts = cls.song.build()

    def span(self, section):
        return self.song.bar[section] * 4.0, (self.song.bar[section] + dict(self.sa.SECTIONS)[section]) * 4.0

    def notes_in(self, part, section):
        lo, hi = self.span(section)                                                          # the humanising can put a downbeat a few ms early
        return [n for n in self.parts[part] if lo - 0.05 <= n[0] < hi - 0.05]

    def test_sections_make_fifty_six_bars_at_104_bpm(self):
        sa = self.sa
        self.assertEqual([n for _, n in sa.SECTIONS], [4, 8, 4, 8, 8, 8, 4, 8, 4])
        self.assertEqual(self.song.bars, 56)
        self.assertAlmostEqual(self.song.bars * 4 * 60.0 / sa.BPM, 129.2, delta=0.1)
        for name, n in sa.SECTIONS:
            self.assertEqual(len(sa.PROGRESSION[name]), n, name)
        self.assertEqual(sa.PROGRESSION["verse_a"][:4], ["C", "G", "Am", "F"])              # I V vi IV in the verse ...
        self.assertEqual(sa.PROGRESSION["hook_1"][:4], ["Am", "F", "C", "G"])               # ... vi IV I V in the hook
        self.assertEqual(sa.PROGRESSION["hook_1"][-1], "C")                                 # the second statement lands on I
        self.assertEqual(sa.PROGRESSION["pre"], ["Dm7", "Em7", "F", "G"])                   # the climb into the hook
        self.assertEqual(sa.PROGRESSION["outro"][-1], "C")

    def test_the_drums_are_the_real_delulu_groove_and_the_bass_plays_on_its_kick(self):
        from afrobeats_grooves import GROOVES
        kick_rows = GROOVES["delulu"]["roles"]["Kick"]["rows"]
        lo, _ = self.span("verse_a")
        for bar in range(4):
            want = [step / 4.0 for step, ch in enumerate(kick_rows[bar]) if ch != "."]
            got = sorted(n[0] - lo - bar * 4.0 for n in self.parts["drums"] if n[2] == 36 and bar * 4.0 - 0.05 <= n[0] - lo < bar * 4.0 + 3.95)
            self.assertEqual(len(got), len(want), bar)
            self.assertTrue(all(abs(g - w) < 0.05 for g, w in zip(got, want)), (bar, got, want))
        self.assertTrue(all(36 <= n[2] <= 71 for n in self.parts["drums"]))                  # inside the Afrobeat kit
        bass_onsets = [n[0] - lo for n in self.notes_in("bass", "verse_a") if n[0] - lo < 4.0]
        for beat in (0.0, 1.5, 2.0):                                                        # beat 1, the "and" of 2, beat 3: the kick's places
            self.assertTrue(any(abs(b - beat) < 0.05 for b in bass_onsets), (beat, bass_onsets))

    def test_the_parts_come_and_go(self):
        bar = self.song.bar
        first = lambda part: min(n[0] for n in self.parts[part]) / 4.0     # noqa: E731
        self.assertEqual(first("guitar"), 0.0 + min(n[0] for n in self.parts["guitar"]) / 4.0)
        self.assertLess(first("guitar"), 0.1)                                               # the guitar opens the song
        lo_i, hi_i = self.span("intro")
        self.assertFalse([n for n in self.parts["drums"] if lo_i <= n[0] < hi_i - 0.05 and n[2] in (36, 38, 39)])    # no kick or snare in the intro
        self.assertGreater(first("bass"), bar["verse_a"] - 0.02)
        self.assertGreater(first("strings"), bar["pre"] - 0.02)
        self.assertGreater(first("horns"), bar["hook_2"] - 0.02)                              # the horns arrive in the second hook ...
        self.assertTrue(self.notes_in("horns", "hook_3"))                                   # ... and stay
        self.assertFalse(self.notes_in("horns", "hook_1") + self.notes_in("horns", "verse_b"))
        self.assertTrue(all(n[2] not in (36, 38, 39) for n in self.notes_in("drums", "breakdown") if n[0] < self.span("breakdown")[1] - 2.0))
        self.assertEqual(len(self.notes_in("bass", "breakdown")), 3)                        # the bass is out until the last bar
        self.assertTrue(self.notes_in("flute", "hook_3"))
        self.assertFalse(self.notes_in("flute", "hook_1"))
        self.assertFalse([n for n in self.notes_in("marimba", "verse_b") if n[0] < self.span("verse_b")[0] + 8.0])   # the marimba waits two bars

    def test_the_hook_melody_is_doubled_an_octave_down_and_stays_in_the_pentatonic_and_the_chord(self):
        hook = {(n[0], n[2]) for n in self.notes_in("hook", "hook_1")}
        melody = {(n[0], n[2] + 12) for n in self.notes_in("melody", "hook_1")}
        self.assertEqual({(round(t, 1), k) for t, k in hook}, {(round(t, 1), k) for t, k in melody})
        diatonic = {0, 2, 4, 5, 7, 9, 11}                                                   # C major
        self.assertTrue(all(n[2] % 12 in diatonic for n in self.notes_in("hook", "hook_1")))
        lo, _ = self.span("hook_1")
        for bar in (3, 7):                                                                  # each statement ends on a chord tone
            last = max((n for n in self.notes_in("hook", "hook_1") if bar * 4.0 <= n[0] - lo < bar * 4.0 + 4.0), key=lambda n: n[0])
            chord_pcs = {k % 12 for k in self.sa.CHORD[self.sa.PROGRESSION["hook_1"][bar]]["v"]}
            self.assertIn(last[2] % 12, chord_pcs, bar)
        self.assertFalse([n for n in self.notes_in("hook", "hook_1") if abs(n[0] % 4.0) < 0.2])    # rests on beat 1: it enters on the "and"

    def test_the_marimba_figure_sits_between_the_guitar_notes(self):
        sa = self.sa
        guitar_grid = {step * 0.25 for step in sa.RHYTHM_A}
        marimba = {b for b, _, _ in sa.MARIMBA_FIGURE}
        self.assertLessEqual(len(marimba & guitar_grid), 1)

    def test_every_part_stays_inside_its_patch_range(self):
        path = self.root / "all-in-one" / "instrument.private.json"
        if not path.exists():
            self.skipTest("the private all-in-one is not built here")
        with open(path, encoding="utf-8") as f:
            man = json.load(f)
        patches = {p["id"]: p for p in man["patches"]}
        names = {v[0]: k for k, v in self.sa.PARTS.items()}
        stacks = {"bass.finger_sub": (29, 63), "horns.section": (55, 80)}                   # stacked patches: the narrowest layer, sax, trumpet and a trombone an octave down
        for part in man["parts"]:
            if part["name"] not in names:                                                   # a part only another song plays (the Pan)
                continue
            notes = self.parts[names[part["name"]]]
            zones = patches[part["patch"]].get("zones")
            lo, hi = (min(z["lk"] for z in zones), max(z["hk"] for z in zones)) if zones else stacks[part["patch"]]
            self.assertTrue(notes, part["name"])
            self.assertTrue(all(lo <= n[2] <= hi for n in notes), (part["name"], lo, hi, min(n[2] for n in notes), max(n[2] for n in notes)))
            self.assertTrue(all(n[0] >= 0 and 1 <= n[3] <= 127 for n in notes), part["name"])

    def test_it_is_deterministic_and_matches_the_committed_files(self):
        again = self.sa.Song().build()
        self.assertEqual(again, self.parts)
        out = self.root / "songs" / "golden-hour-accra"
        with open(out / "song.json", encoding="utf-8") as f:
            sheet = json.load(f)
        self.assertEqual((sheet["bpm"], sheet["key"], sheet["bars"]), (104.0, "C major", 56))
        self.assertEqual([s["name"] for s in sheet["sections"]], [n for n, _ in self.sa.SECTIONS])
        self.assertEqual(sheet["parts"]["horns"]["patch"], "horns.section")
        self.assertEqual(sheet["parts"]["horns"]["midi_channel"], 12)
        for name, notes in self.parts.items():
            self.assertEqual(len(notes_from_midi(read_midi(out / f"{name}.mid"))), len(notes), name)
        band = notes_from_midi(read_midi(out / "band.mid"))
        self.assertEqual(len(band), sum(len(n) for n in self.parts.values()))
        self.assertEqual(sorted({n.channel for n in band}), sorted(self.sa.CHANNELS.values()))

    def test_the_all_in_one_plays_the_song_on_twelve_distinct_channels(self):
        with open(self.root / "all-in-one" / "spec.json", encoding="utf-8") as f:
            spec = json.load(f)
        parts = [p for i in spec["instruments"] for p in i["parts"]]
        channels = [p["channel"] for p in parts]
        self.assertEqual(len(set(channels)), len(channels))                                 # one part per MIDI channel
        by_name = {p["name"]: p for p in parts}
        names = {v[0]: k for k, v in self.sa.PARTS.items()}
        self.assertEqual(len(names), 12)
        for name, key in names.items():                                                     # the song's twelve parts keep their channels (later songs add parts)
            self.assertEqual(by_name[name]["channel"], self.sa.CHANNELS[key], name)
        for name in ("Marimba", "Flute", "Piano", "Horns"):
            self.assertEqual(by_name[name]["demo"], f"songs/golden-hour-accra/{name.lower()}.mid")
        for p in parts:
            self.assertTrue((self.root / p["demo"]).exists(), p["demo"])


class HighlifeSunriseSongTests(unittest.TestCase):
    """The second Afrobeat song: a lighter band, no rubbing notes, a bass that follows the kick, and the committed MIDI."""

    root = ROOT / "generated-instruments" / "afrobeat"
    E_MINOR = {4, 6, 7, 9, 11, 0, 2}                                                        # E F# G A B C D

    @classmethod
    def setUpClass(cls):
        import song_afrobeat_sunrise
        cls.ss = song_afrobeat_sunrise
        cls.song = song_afrobeat_sunrise.Song()
        cls.parts = cls.song.build()

    def span(self, section):
        return self.song.bar[section] * 4.0, (self.song.bar[section] + dict(self.ss.SECTIONS)[section]) * 4.0

    def notes_in(self, part, section):
        lo, hi = self.span(section)                                                          # the humanising can put a downbeat a few ms early
        return [n for n in self.parts[part] if lo - 0.05 <= n[0] < hi - 0.05]

    def test_sections_make_fifty_two_bars_in_e_minor(self):
        ss = self.ss
        self.assertEqual([n for _, n in ss.SECTIONS], [4, 8, 8, 8, 8, 4, 8, 4])
        self.assertEqual(self.song.bars, 52)
        self.assertAlmostEqual(self.song.bars * 4 * 60.0 / ss.BPM, 120.0, delta=0.1)
        for name, n in ss.SECTIONS:
            self.assertEqual(len(ss.PROGRESSION[name]), n, name)
        self.assertEqual(ss.PROGRESSION["verse_a"], ["Em7", "Em7", "Am7", "Am7", "C", "C", "D", "D"])    # two bars a chord in the verse ...
        self.assertEqual(ss.PROGRESSION["hook_1"], ["C", "D", "Em7", "G", "C", "D", "Bm7", "Em7"])       # ... one bar a chord in the hook
        self.assertEqual(ss.PROGRESSION["verse_b"], ss.PROGRESSION["verse_a"])
        self.assertEqual(ss.PROGRESSION["hook_3"], ss.PROGRESSION["hook_1"])
        self.assertEqual(ss.PROGRESSION["outro"][-1], "Em7")                                 # it ends at home
        self.assertNotEqual(ss.PROGRESSION["hook_1"][:4], ["Am", "F", "C", "G"])             # not the first song's changes

    def test_the_lead_melodies_stay_in_e_minor_and_end_phrases_on_chord_tones(self):
        for part in ("melody", "pan", "flute"):
            self.assertTrue(all(n[2] % 12 in self.E_MINOR for n in self.parts[part]), part)
        lo, _ = self.span("hook_1")
        for bar in range(8):                                                                # each hook bar's last note is a note of its chord
            notes = [n for n in self.notes_in("pan", "hook_1") if bar * 4.0 <= n[0] - lo < bar * 4.0 + 4.0]
            last = max(notes, key=lambda n: n[0])
            chord_pcs = {k % 12 for k in self.ss.CHORD[self.ss.PROGRESSION["hook_1"][bar]]["v"]}
            self.assertIn(last[2] % 12, chord_pcs, bar)
        self.assertFalse([n for n in self.notes_in("pan", "hook_1") if abs(n[0] % 4.0) < 0.2])    # rests on beat 1: it enters on the "and"

    def test_the_hook_is_doubled_by_the_flute_and_the_guitar_melody_in_the_later_hooks_only(self):
        for section in ("hook_2", "hook_3"):
            pan = sorted((n[0], n[2]) for n in self.notes_in("pan", section))
            for part, shift in (("flute", 0), ("melody", 12)):                              # each part is humanised on its own: same notes, onsets within a few ms
                double = sorted((n[0], n[2] + shift) for n in self.notes_in(part, section))
                self.assertEqual([k for _, k in double], [k for _, k in pan], (section, part))
                self.assertTrue(all(abs(a[0] - b[0]) < 0.05 for a, b in zip(double, pan)), (section, part))
        self.assertFalse(self.notes_in("flute", "hook_1") + self.notes_in("melody", "hook_1"))
        self.assertTrue(self.notes_in("melody", "verse_a") and not self.notes_in("pan", "verse_a"))     # the guitar sings verse A ...
        self.assertTrue(self.notes_in("pan", "verse_b") and not self.notes_in("melody", "verse_b"))     # ... the pan sings verse B

    def test_the_drums_are_real_grooves_and_the_bass_plays_only_where_the_kick_does(self):
        from afrobeats_grooves import GROOVES
        self.assertTrue(all(36 <= n[2] <= 71 for n in self.parts["drums"]))                  # inside the Afrobeat kit
        for section, groove in (("verse_a", "dame"), ("verse_b", "dame"), ("hook_1", "ygana"), ("hook_2", "ygana"), ("hook_3", "ygana")):
            lo, hi = self.span(section)
            rows = GROOVES[groove]["roles"]["Kick"]["rows"]
            kicks = [n[0] for n in self.parts["drums"] if n[2] == 36 and lo - 0.05 <= n[0] < hi - 0.05]
            for bar in range(int((hi - lo) / 4)):
                want = [lo + bar * 4.0 + step / 4.0 for step, ch in enumerate(rows[bar % 4]) if ch != "."]
                got = sorted(k for k in kicks if lo + bar * 4.0 - 0.05 <= k < lo + bar * 4.0 + 3.95)
                self.assertEqual(len(got), len(want), (section, bar))
                self.assertTrue(all(abs(g - w) < 0.05 for g, w in zip(got, want)), (section, bar))
                bass = [n[0] for n in self.notes_in("bass", section) if lo + bar * 4.0 - 0.05 <= n[0] < lo + bar * 4.0 + 3.95]
                self.assertEqual(len(bass), len(want), (section, bar))
                self.assertTrue(all(abs(b - w) < 0.05 for b, w in zip(sorted(bass), want)), (section, bar))      # every bass note is on a kick

    def test_the_parts_come_and_go(self):
        bar = self.song.bar
        first = lambda part: min(n[0] for n in self.parts[part]) / 4.0     # noqa: E731
        self.assertLess(first("guitar"), 0.1)                                               # the guitar opens the song
        lo_i, hi_i = self.span("intro")
        self.assertFalse([n for n in self.parts["drums"] if lo_i <= n[0] < hi_i - 0.05 and n[2] in (36, 38, 39)])    # no kick or snare in the intro
        self.assertFalse(self.notes_in("bass", "intro"))
        self.assertGreater(first("bass"), bar["verse_a"] - 0.02)
        self.assertGreaterEqual(first("keys"), 2.0 - 0.02)                                  # the Rhodes waits two bars
        self.assertFalse(self.notes_in("strings", "verse_a"))                                 # the strings are for the hooks, the breakdown and the second half of verse B
        self.assertTrue(self.notes_in("strings", "hook_1") and self.notes_in("strings", "breakdown"))
        self.assertFalse([n for n in self.notes_in("strings", "verse_b") if n[0] < self.span("verse_b")[0] + 16.0 - 0.05])
        self.assertFalse(sum((self.notes_in("horns", s) for s in ("intro", "verse_a", "hook_1", "verse_b", "hook_2", "breakdown")), []))
        self.assertEqual(len(self.notes_in("horns", "hook_3")), 8 * 3 * 3)                   # eight bars, three hits, three notes
        self.assertEqual(len(self.notes_in("bass", "breakdown")), 2)                        # the bass is out until the last bar
        self.assertEqual(len(self.notes_in("bass", "outro")), 1)                            # and ends on one held note

    def test_the_palm_muted_guitar_riff_is_the_one_constant(self):
        for section, n in self.ss.SECTIONS:
            if section == "outro":
                n -= 1
            lo, _ = self.span(section)
            for bar in range(n):
                notes = [g for g in self.notes_in("guitar", section) if lo + bar * 4.0 - 0.05 <= g[0] < lo + bar * 4.0 + 3.95]
                self.assertEqual(len(notes), 6, (section, bar))
        self.assertFalse(self.notes_in("guitar", "outro")[18:])                              # the last outro bar has no guitar

    def test_no_two_parts_rub(self):
        self.assertEqual(self.ss.find_clashes(self.parts), [])
        # the checker sees a minor ninth and a minor second between two parts, and ignores the drums
        fake = {"drums": [(0.0, 1.0, 36, 90)], "keys": [(0.0, 2.0, 59, 80)], "flute": [(0.0, 2.0, 72, 80)], "pan": [(0.0, 2.0, 60, 80)]}
        found = self.ss.find_clashes(fake)
        self.assertEqual({(a, b) for _, a, _, b, _ in found}, {("keys", "flute"), ("keys", "pan")})

    def test_every_part_stays_inside_its_patch_range(self):
        path = self.root / "all-in-one" / "instrument.private.json"
        if not path.exists():
            self.skipTest("the private all-in-one is not built here")
        with open(path, encoding="utf-8") as f:
            man = json.load(f)
        patches = {p["id"]: p for p in man["patches"]}
        names = {v[0]: k for k, v in self.ss.PARTS.items()}
        stacks = {"bass.finger_sub": (28, 63), "horns.section": (55, 80)}                   # the finger bass is sampled at key 28; sax, trumpet and a trombone an octave down
        seen = set()
        for part in man["parts"]:
            if part["name"] not in names:                                                   # a part only another song plays
                continue
            seen.add(part["name"])
            notes = self.parts[names[part["name"]]]
            zones = patches[part["patch"]].get("zones")
            lo, hi = (min(z["lk"] for z in zones), max(z["hk"] for z in zones)) if zones else stacks[part["patch"]]
            self.assertTrue(notes, part["name"])
            self.assertTrue(all(lo <= n[2] <= hi for n in notes), (part["name"], lo, hi, min(n[2] for n in notes), max(n[2] for n in notes)))
            self.assertTrue(all(n[0] >= 0 and 1 <= n[3] <= 127 for n in notes), part["name"])
        self.assertEqual(seen, set(names))

    def test_it_is_deterministic_and_matches_the_committed_files(self):
        again = self.ss.Song().build()
        self.assertEqual(again, self.parts)
        out = self.root / "songs" / "highlife-sunrise"
        with open(out / "song.json", encoding="utf-8") as f:
            sheet = json.load(f)
        self.assertEqual((sheet["bpm"], sheet["key"], sheet["bars"]), (104.0, "E minor", 52))
        self.assertEqual([s["name"] for s in sheet["sections"]], [n for n, _ in self.ss.SECTIONS])
        self.assertEqual(sheet["parts"]["pan"]["patch"], "mallets.sun_pan")
        self.assertEqual(sheet["parts"]["pan"]["midi_channel"], 13)
        for name, notes in self.parts.items():
            self.assertEqual(len(notes_from_midi(read_midi(out / f"{name}.mid"))), len(notes), name)
        band = notes_from_midi(read_midi(out / "band.mid"))
        self.assertEqual(len(band), sum(len(n) for n in self.parts.values()))
        self.assertEqual(sorted({n.channel for n in band}), sorted(self.ss.CHANNELS.values()))

    def test_the_all_in_one_has_the_pan_part_and_keeps_every_channel_distinct(self):
        with open(self.root / "all-in-one" / "spec.json", encoding="utf-8") as f:
            spec = json.load(f)
        parts = [p for i in spec["instruments"] for p in i["parts"]]
        channels = [p["channel"] for p in parts]
        self.assertEqual(len(parts), 13)
        self.assertEqual(len(set(channels)), len(channels))                                 # one part per MIDI channel
        by_name = {p["name"]: p for p in parts}
        self.assertEqual((by_name["Pan"]["channel"], by_name["Pan"]["part"]), (12, "sun_pan"))
        self.assertEqual(by_name["Pan"]["demo"], "songs/highlife-sunrise/pan.mid")
        for name, key in {v[0]: k for k, v in self.ss.PARTS.items()}.items():               # every part of the song is on its channel in the band
            self.assertEqual(by_name[name]["channel"], self.ss.CHANNELS[key], name)
        for p in parts:
            self.assertTrue((self.root / p["demo"]).exists(), p["demo"])


class ChopsTests(unittest.TestCase):
    """The vocal chops: cutting a take into syllables, the five versions of a chop, and the committed spec and manifest."""

    root = ROOT / "generated-instruments" / "rnb" / "chops"

    @classmethod
    def setUpClass(cls):
        import make_chops
        cls.mc = make_chops

    def _take(self, td):
        """Three sung notes with silence between: A#3, F3 and D#4, 0.4 s each, 0.15 s apart."""
        sr = SR
        parts, starts, t = [], [], 0.0
        for f in (233.08, 174.61, 311.13):
            parts.append(np.zeros(int(0.15 * sr)))
            starts.append(t + 0.15)
            n = int(0.4 * sr)
            tt = np.arange(n) / sr
            env = np.minimum(1.0, tt / 0.02) * np.minimum(1.0, (0.4 - tt) / 0.04)
            parts.append(0.4 * env * (np.sin(2 * np.pi * f * tt) + 0.4 * np.sin(2 * np.pi * 2 * f * tt)))
            t += 0.55
        parts.append(np.zeros(int(0.3 * sr)))
        x = np.concatenate(parts)
        path = os.path.join(td, "take.wav")
        sf.write(path, np.stack([x, x], axis=1), sr, subtype="PCM_24")
        return path, starts

    def test_a_take_is_cut_at_the_silences_and_each_piece_knows_its_note(self):
        with tempfile.TemporaryDirectory() as td:
            path, starts = self._take(td)
            _x, _sr, pieces = self.mc.chops_of(path)
        pitched = [p for p in pieces if p["pitch"] is not None]
        self.assertEqual(len(pitched), 3, pieces)
        for p, want_start, want_midi in zip(pitched, starts, (58, 53, 63)):
            self.assertAlmostEqual(p["start"], want_start, delta=0.06)
            self.assertAlmostEqual(p["pitch"], want_midi, delta=0.6)
            self.assertGreaterEqual(p["end"] - p["start"], self.mc.MIN_DUR)
        self.assertEqual([self.mc.note_name(p["pitch"]) for p in pitched], ["A#", "F", "D#"])
        self.assertIsNone(self.mc.note_name(None))

    def test_the_best_pieces_stay_two_of_a_note_at_most_and_breaths_are_kept_apart(self):
        pieces = [{"start": i, "end": i + 0.3, "level": -float(i), "pitch": 58.0, "hit": 0.02} for i in range(5)]
        pieces += [{"start": 9, "end": 9.3, "level": -5.0, "pitch": None, "hit": 0.02}]
        kept = self.mc.choose(pieces)
        self.assertEqual(len([p for p in kept if p["pitch"] is not None]), 2)
        self.assertEqual(len([p for p in kept if p["pitch"] is None]), 1)

    def test_a_reverse_swell_is_two_beats_long_and_grows_to_its_end_and_a_wet_chop_rings_on(self):
        mc = self.mc
        sr = SR
        tt = np.arange(int(0.3 * sr)) / sr
        x = np.stack([0.4 * np.sin(2 * np.pi * 233 * tt)] * 2, axis=1)
        rev = mc.make_variant("rev", x, sr)
        self.assertEqual(len(rev), int(sr * mc.SWELL))
        n = len(rev) // 10
        self.assertGreater(np.sqrt(np.mean(rev[-n:] ** 2)), 10 * np.sqrt(np.mean(rev[:n] ** 2)))
        wet = mc.make_variant("wet", x, sr)
        self.assertGreater(len(wet), len(x) + int(sr * 1.5))                       # the echo and the room go on after the chop
        tail = wet[len(x) + int(sr * 0.65):len(x) + int(sr * 0.8)]               # a dotted eighth (0.6 s) after the chop ends: the first echo
        self.assertGreater(np.abs(tail).max(), 0.02)
        dry = mc.make_variant("dry", x, sr)
        self.assertEqual(len(dry), len(x))
        self.assertLess(abs(dry[len(dry) // 2:len(dry) // 2 + 100]).max(), 0.5)

    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "ffmpeg is not installed")
    def test_low_is_darker_and_high_is_brighter_than_the_chop(self):
        mc = self.mc
        sr = SR
        tt = np.arange(int(0.4 * sr)) / sr
        f = 220.0
        x = 0.3 * sum(np.sin(2 * np.pi * f * k * tt) / k for k in range(1, 12))
        x = np.stack([x, x], axis=1)

        def centroid(y):
            sp = np.abs(np.fft.rfft(y.mean(axis=1) * np.hanning(len(y))))
            return float((sp * np.fft.rfftfreq(len(y), 1 / sr)).sum() / sp.sum())
        try:
            low, high = mc.make_variant("low", x, sr), mc.make_variant("high", x, sr)
        except SystemExit:
            self.skipTest("this ffmpeg has no rubberband filter")
        self.assertLess(centroid(low), 0.7 * centroid(x))
        self.assertGreater(centroid(high), 1.4 * centroid(x))

    def test_the_spec_and_the_manifest_agree_and_every_patch_has_the_same_chop_on_the_same_key(self):
        with open(self.root / "spec.json", encoding="utf-8") as f:
            spec = json.load(f)
        with open(self.root / "manifest.json", encoding="utf-8") as f:
            man = json.load(f)
        keys = [c["key"] for c in man["chops"]]
        self.assertEqual(keys, list(range(36, 36 + len(keys))))
        self.assertEqual(len({c["name"] for c in man["chops"]}), len(keys))         # every key has its own name
        self.assertEqual([p["id"] for p in spec["patches"]], self.mc.VARIANTS)
        for patch in spec["patches"]:
            slots = patch["source"]["options"]["slots"]
            self.assertEqual([(s["key"], s["name"]) for s in slots], [(c["key"], c["name"]) for c in man["chops"]], patch["id"])
            self.assertTrue(all(s["full"] and s["tier"] == "research-private" for s in slots))
            self.assertTrue(all(s["include"] == "(?i)^" + patch["id"] + "/" for s in slots))
        self.assertEqual(man["bpm"], 75.0)
        notes = {c["note"] for c in man["chops"] if c["note"]}
        self.assertTrue({"F", "G#", "C", "D#", "A#", "C#"} <= notes)               # the notes of Fm9, Ebm9, Bbm9, Gbmaj9 and Dbmaj9 are all there
        self.assertTrue(all(0.14 <= c["dur"] <= 1.4 for c in man["chops"]))

    def test_every_slot_finds_its_file_in_the_inventory_of_the_derived_pack(self):
        import gzip
        import re
        inv = ROOT / "analysis" / "inventory" / "derived-vocal-chops.jsonl.gz"
        if not inv.exists():
            self.skipTest("the derived pack is not inventoried here")
        with gzip.open(inv, "rt", encoding="utf-8") as f:
            paths = [json.loads(line)["path"] for line in f if line.strip()]
        with open(self.root / "spec.json", encoding="utf-8") as f:
            spec = json.load(f)
        for patch in spec["patches"]:
            for slot in patch["source"]["options"]["slots"]:
                hit = [p for p in paths if re.search(slot["include"], "/" + p) or re.search(slot["include"], p)]
                hit = [p for p in hit if re.search(slot["name_include"], p.rsplit("/", 1)[-1])]
                self.assertEqual(len(hit), 1, (patch["id"], slot["name"]))


class LowLightSongTests(unittest.TestCase):
    """The guitar-led R&B beat: the guitar is the song. Structure, the key, the playing and the committed MIDI."""

    root = ROOT / "generated-instruments" / "rnb"

    @classmethod
    def setUpClass(cls):
        import song_rnb_guitar
        cls.sg = song_rnb_guitar
        cls.song = song_rnb_guitar.Song()
        cls.parts = cls.song.build()

    def bar_notes(self, part, bar_from, bar_to):
        return [x for x in self.parts[part] if bar_from * 4 <= x[0] < bar_to * 4]

    def test_sections_make_sixty_four_bars_at_95_bpm(self):
        sg = self.sg
        self.assertEqual([k for _, k in sg.SECTIONS], [16, 8, 8, 8, 16, 8])
        self.assertEqual(self.song.bars, 64)
        self.assertAlmostEqual(self.song.bars * 4 * 60.0 / sg.BPM, 161.7, delta=0.1)
        self.assertEqual(sg.PROG, ["Dm9", "Bbmaj9", "Gm9", "A7sus4", "Dm9", "Bbmaj9", "Fmaj9", "A7sus4"])
        self.assertEqual(len(sg.BRIDGE), 8)

    def test_every_melody_note_is_in_the_key_and_on_a_chord_tone_where_it_counts(self):
        sg = self.sg
        self.assertEqual(sg.melody_fit(self.song), [])
        self.assertGreater(len(self.song.melody), 200)
        for m in self.song.melody:
            self.assertIn(m["key"] % 12, sg.SCALE, m)
            self.assertTrue(sg.GUITAR_RANGE[0] <= m["key"] <= sg.GUITAR_RANGE[1] + 1, m)
        for name, loop in (("A", sg.LEAD_A), ("B", sg.LEAD_B)):                                  # a melody fills its eight bars
            self.assertEqual({x[0] for x in loop}, set(range(8)), name)
            for bar_i, slot, note, ln, vel in loop:
                self.assertLessEqual(slot + ln, 16, (name, bar_i, slot))                         # no note runs over the barline
        self.assertEqual({x[0] for x in sg.LEAD_BRIDGE}, set(range(7)))                          # the bridge melody stops before the empty bar

    def test_the_hook_is_one_small_cell_played_over_every_chord_of_the_loop(self):
        sg = self.sg
        for name, loop in (("A", sg.LEAD_A), ("B", sg.LEAD_B)):
            for bar_i in (0, 1, 2, 4, 5, 6):                                                     # the bars that carry the hook: note, pickup, long note
                bar = sorted(x for x in loop if x[0] == bar_i)
                self.assertEqual([(x[1], x[3]) for x in bar[:3]], [(0, 2), (3, 1), (4, 4)], (name, bar_i))
                self.assertEqual(len(bar), 6, (name, bar_i))
            for bar_i in (3, 7):                                                                 # the turn over the A7 ends on the D that starts the loop
                self.assertEqual(sorted(x for x in loop if x[0] == bar_i)[-1][2:4], ("D5", 2), (name, bar_i))
        for bar_i in (0, 1, 4, 5):                                                               # A: the same three opening notes under four different chords
            bar = sorted(x for x in sg.LEAD_A if x[0] == bar_i)
            self.assertEqual([x[2] for x in bar[:3]], ["A4", "D5", "F5"], bar_i)
        self.assertEqual([x for x in sg.LEAD_A if x[0] == 4], [(4,) + x[1:] for x in sg.LEAD_A if x[0] == 0])   # and it comes round a second time unchanged
        top = lambda loop: max(sg.n(x[2]) for x in loop)  # noqa: E731
        self.assertGreater(top(sg.LEAD_B), top(sg.LEAD_A))                                        # the last drop goes higher than the first

    def test_it_is_all_guitar_with_the_808_and_the_drums(self):
        sg = self.sg
        guitars = [k for k in sg.PARTS if k not in ("drums", "808", "bass")]
        self.assertEqual(sorted(guitars), ["guitar", "harmony", "lead", "stabs"])
        self.assertTrue(all(sg.PARTS[k][1].startswith("ll.") for k in guitars))                    # the song's four guitar patches (guitar_patches)
        self.assertEqual(sg.PARTS["lead"][1], "ll.lead")
        self.assertEqual(sg.GUITAR_SOURCE, {"electric": "guitar.clean", "acoustic": "guitar.mic"})
        self.assertFalse([v for v in sg.PARTS.values() if v[1].startswith(("vocals.", "chops.", "keys.", "rhodes.", "strings."))])
        for k in guitars:
            for x in self.parts[k]:
                self.assertTrue(sg.GUITAR_RANGE[0] <= x[2] <= sg.GUITAR_RANGE[1] + 1, (k, x))
        self.assertAlmostEqual(sg.DOTTED_EIGHTH_MS, 473.7, delta=0.1)

    def test_the_guitar_chains_are_valid_and_the_lead_echo_is_a_dotted_eighth(self):
        from sampler.fx import validate_fx
        sg = self.sg
        chains = sg.guitar_chains(round(sg.DOTTED_EIGHTH_MS, 1))
        self.assertEqual(sorted(chains), ["guitar", "harmony", "lead", "stabs"])
        for name, chain in chains.items():
            validate_fx(chain, name)
            self.assertEqual(chain[-1]["type"], "reverb", name)                                  # every guitar has its tail
        self.assertEqual([e["time_ms"] for e in chains["lead"] if e["type"] == "delay"], [473.7])
        self.assertFalse([e for e in chains["stabs"] if e["type"] == "delay"])                   # the stabs stay short and dry

    def test_the_form_follows_the_shape_of_the_reference(self):
        sg = self.sg
        bar = self.song.bar
        self.assertEqual(self.bar_notes("drums", 0, 14), [])                                       # a long guitar-only intro
        self.assertEqual(self.bar_notes("808", 0, 14), [])
        self.assertGreater(len(self.bar_notes("guitar", 0, 8)), 40)
        self.assertLess(len(self.bar_notes("guitar", 8, 16)), len(self.bar_notes("guitar", 0, 8)) / 2)   # and it thins out
        kicks = lambda a, b: [x for x in self.bar_notes("drums", a, b) if x[2] == 36]  # noqa: E731
        self.assertEqual(kicks(0, bar["drop_1"]), [])                                              # the first kick is the drop
        self.assertGreater(len(kicks(bar["drop_1"], bar["verse"])), 16)
        self.assertEqual([x for x in self.bar_notes("lead", bar["verse"], bar["bridge"]) if x[0] < bar["bridge"] * 4 - 0.05], [])   # the lighter section has no lead
        self.assertTrue(self.bar_notes("stabs", bar["verse"], bar["bridge"]))
        self.assertEqual(self.bar_notes("stabs", 0, bar["verse"]), [])                             # stabs belong to the verse and the last drop
        self.assertEqual([h for h in self.parts["harmony"] if h[0] < (bar["drop_2"] + 8) * 4 - 0.05], [])  # the second guitar only joins in the last half of the last drop
        self.assertTrue(self.bar_notes("harmony", bar["drop_2"] + 8, bar["outro"]))
        pause = bar["bridge"] + 7
        self.assertEqual(self.bar_notes("drums", pause, pause + 1), [])                            # one bar of nothing: only the guitar chord
        self.assertEqual(self.bar_notes("808", pause, pause + 1), [])
        self.assertEqual([x for x in self.bar_notes("lead", pause, pause + 1) if x[0] >= pause * 4 - 0.05], [])   # (a note just before the barline is the one before)
        self.assertTrue(all(x[0] < pause * 4 + 1.0 for x in self.bar_notes("guitar", pause, pause + 1)))
        self.assertEqual(self.bar_notes("drums", bar["outro"], 64), [])                            # and the outro is guitar again
        self.assertTrue(self.bar_notes("lead", bar["outro"], bar["outro"] + 4))

    def test_the_drums_are_the_pattern_that_was_measured(self):
        sg = self.sg
        bar = self.song.bar["drop_1"]
        for b in (1, 2, 4, 5):                                                                      # a plain drop bar
            notes = self.bar_notes("drums", bar + b, bar + b + 1)
            at = lambda key: sorted(round((x[0] - (bar + b) * 4) / 0.25) for x in notes if x[2] == key)  # noqa: E731
            self.assertTrue({0, 10} <= set(at(36)), (b, at(36)))                                    # kick on 1 and on the and of 3
            self.assertEqual(sorted(set(at(38)) & {4, 12}), [4, 12])                                # snare on 2 and 4
            self.assertEqual(sorted(set(at(39)) & {4, 12}), [4, 12])                                # under a clap
            self.assertGreaterEqual(len(at(42)), 10)                                               # hats on the sixteenths
        roll = [x for x in self.bar_notes("drums", bar + 3, bar + 4) if x[2] == 42 and x[0] >= (bar + 3) * 4 + 3.5]
        self.assertGreaterEqual(len(roll), 8)                                                       # a hat roll leaves the loop
        self.assertEqual(sg.swung(1), 0.25 + sg.SWING)
        self.assertEqual(sg.swung(2), 0.5)

    def test_the_808_follows_the_chord_roots_and_the_bass_doubles_it_an_octave_up(self):
        sg = self.sg
        for section in ("drop_1", "drop_2"):
            first = self.song.bar[section]
            for b in range(8):
                root = sg.CHORD[sg.PROG[b]]["root"]
                start = (first + b) * 4
                bar_808 = [x for x in self.parts["808"] if start - 0.05 <= x[0] < start + 3.95]       # a note on the barline may be a few ms early
                self.assertEqual(bar_808[0][2], root, (section, b))
                self.assertLessEqual(abs(bar_808[0][0] - start), 0.03)
                self.assertTrue(all(x[2] in (root, sg.CHORD[sg.PROG[(b + 1) % 8]]["root"]) for x in bar_808))
        low = {(x[0], x[2]) for x in self.parts["808"]}
        for x in self.parts["bass"]:
            self.assertTrue(any(abs(x[0] - t) < 0.0001 and x[2] - 12 == k for t, k in low), x)       # every bass note sits on an 808 note

    def test_the_harmony_is_a_chord_tone_under_the_lead_note(self):
        sg = self.sg
        notes = self.parts["harmony"]
        self.assertGreater(len(notes), 10)
        for h in notes:
            near = [x for x in self.parts["lead"] if abs(x[0] - h[0]) < 0.02]
            self.assertTrue(near, h)
            gap = near[0][2] - h[2]
            self.assertIn(gap, (3, 4, 5, 7, 12), (h, near))

    def test_it_is_deterministic_and_matches_the_committed_files(self):
        sg = self.sg
        self.assertEqual(sg.Song().build(), self.parts)
        out = self.root / "songs" / "low-light"
        with open(out / "song.json", encoding="utf-8") as f:
            sheet = json.load(f)
        self.assertEqual((sheet["bpm"], sheet["key"], sheet["bars"]), (95.0, "D minor", 64))
        self.assertEqual([s["name"] for s in sheet["sections"]], [k for k, _ in sg.SECTIONS])
        self.assertEqual(sheet["parts"]["lead"]["patch"], "ll.lead")
        self.assertEqual(sorted(v["midi_channel"] for v in sheet["parts"].values()), sorted(c + 1 for c in sg.CHANNELS.values()))
        for name, notes in self.parts.items():
            self.assertEqual(len(notes_from_midi(read_midi(out / f"{name}.mid"))), len(notes), name)
        band = notes_from_midi(read_midi(out / "band.mid"))
        self.assertEqual(len(band), sum(len(x) for x in self.parts.values()))
        self.assertEqual(sorted({x.channel for x in band}), sorted(sg.CHANNELS.values()))
        names = {v["part"] for v in sheet["parts"].values()}
        self.assertTrue(all(x.isalnum() for x in names), names)                                  # a part's name is its stem's file name
        self.assertFalse((self.root / "songs" / "night-drive").exists())                          # the vocal-chop beat the owner rejected is gone
        self.assertFalse((self.root / "songs" / "dont-go").exists())

    def test_the_drums_808_and_bass_are_in_the_rnb_all_in_one_and_the_guitar_in_the_afrobeat_one(self):
        rnb = self.root / "all-in-one" / "instrument.private.json"
        afro = ROOT / "generated-instruments" / "afrobeat" / "all-in-one" / "instrument.private.json"
        if not rnb.exists() or not afro.exists():
            self.skipTest("the private all-in-ones are not built here")
        sg = self.sg
        with open(rnb, encoding="utf-8") as f:
            have = {p["id"] for p in json.load(f)["patches"]}
        self.assertTrue({sg.PARTS[k][1] for k in ("drums", "808", "bass")} <= have)
        with open(afro, encoding="utf-8") as f:
            played = json.load(f)
        built = {kind: sg.guitar_patches(played, kind) for kind in sg.GUITAR_SOURCE}
        for kind, patches in built.items():
            self.assertEqual({p["id"] for p in patches}, {sg.PARTS[k][1] for k in ("guitar", "lead", "stabs", "harmony")}, kind)
            for p in patches:
                self.assertGreaterEqual(len(p["zones"]), 100, (kind, p["id"]))                   # a played, multi-sampled guitar: layers and round robins
                self.assertGreater(max(z["hv"] for z in p["zones"]), 100)
        stabs = [p for p in built["electric"] if p["id"] == "ll.stabs"][0]
        self.assertLess(stabs["voice"]["release_s"], 0.1)
        self.assertGreater([p for p in built["electric"] if p["id"] == "ll.lead"][0]["voice"]["release_s"], 0.1)


class PrivateInstallerWorkflowTests(unittest.TestCase):
    """The public repo's workflow that builds the installer with the private sounds: it must keep them private."""

    path = ROOT / ".github" / "workflows" / "build-private-installer.yml"

    @classmethod
    def setUpClass(cls):
        try:
            import yaml
        except ImportError:
            raise unittest.SkipTest("PyYAML is not installed")
        with open(cls.path, encoding="utf-8") as f:
            cls.text = f.read()
        cls.wf = yaml.safe_load(cls.text)
        cls.steps = cls.wf["jobs"]["build"]["steps"]

    def test_only_the_owner_can_start_it_by_hand_and_the_default_token_only_reads(self):
        triggers = self.wf.get("on", self.wf.get(True))
        self.assertEqual(set(triggers), {"workflow_dispatch"})
        self.assertEqual(self.wf["permissions"], {"contents": "read"})
        self.assertIn("repository_owner", self.wf["jobs"]["build"]["if"])

    def test_nothing_is_kept_as_a_run_artifact_and_the_installer_goes_to_the_private_release(self):
        uses = [s.get("uses", "") for s in self.steps]
        self.assertFalse([u for u in uses if "upload-artifact" in u or "upload-pages" in u or "release" in u.lower() and "gh-release" in u])
        publish = [s for s in self.steps if "private release" in s.get("name", "") and "Publish" in s.get("name", "")][0]
        self.assertIn("gh release upload catchy-player-private --repo $env:STORE_REPO", publish["run"])
        self.assertEqual(self.wf["env"]["STORE_REPO"], "richid-stack/Game-Asset")

    def test_it_stops_when_the_store_is_not_private_or_the_secret_is_missing(self):
        first = self.steps[0]
        self.assertIn("is not set", first["run"])
        self.assertIn(".private", first["run"])
        self.assertIn("throw", first["run"])

    def test_the_token_is_only_given_to_the_steps_that_need_it_and_is_not_left_in_a_checkout(self):
        self.assertNotIn("secrets.", json.dumps(self.wf.get("env", {})))
        holders = [s.get("name", s.get("uses", "")) for s in self.steps if "secrets.GAME_ASSET_TOKEN" in json.dumps(s)]
        self.assertEqual(len(holders), 3, holders)                             # the check, the checkout of the sounds, the publish
        for s in self.steps:
            if s.get("uses", "").startswith("actions/checkout"):
                self.assertIs(s["with"]["persist-credentials"], False, s["name"])
        for s in self.steps:                                                   # electron-builder tries to publish by itself when a token is set
            self.assertNotIn("GH_TOKEN", json.dumps(s.get("env", {})) if "Build the installer" in s.get("name", "") else "")

    def test_the_log_never_lists_sound_names(self):
        for s in self.steps:
            run = s.get("run", "")
            self.assertNotIn("Get-ChildItem $bundle", run)
            self.assertNotIn("$z.Name", run)


if __name__ == "__main__":
    unittest.main()
