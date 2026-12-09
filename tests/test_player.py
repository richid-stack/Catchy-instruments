"""The browser player's sampler engine against the Python reference engine.

A small synthetic instrument (tones written to a temporary folder) is rendered twice with the same notes: by audio-engine/sampler
(the reference) and by player/engine (the AudioWorklet, run in headless Chromium through Playwright). The two must agree.

    python3 -I tests/test_player.py [ClassName ...]

The engine tests are skipped when Playwright or Chromium is missing.
"""
import base64
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "audio-engine"))
sys.path.insert(0, str(ROOT / "player"))

from sampler.engine import Engine  # noqa: E402
from sampler.fx import reverb_ir  # noqa: E402
from sampler.instrument import Instrument  # noqa: E402
from sampler.midi import Note  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:      # pragma: no cover
    sync_playwright = None

SR = 44100

HARNESS = """<!doctype html><meta charset=utf-8><title>engine harness</title>
<script src="/player/engine/worklet-src.js"></script>
<script src="/player/engine/engine.js"></script>
<script src="/player/fx.js"></script>
<script>
function b64(f32) { const u = new Uint8Array(f32.buffer, f32.byteOffset, f32.byteLength); let s = ""; for (let i = 0; i < u.length; i += 8192) s += String.fromCharCode.apply(null, u.subarray(i, i + 8192)); return btoa(s); }
window.run = async (manifestUrl, patchId, events, seconds, sr) => {
  const manifest = await (await fetch(manifestUrl)).json();
  const dir = manifestUrl.slice(0, manifestUrl.lastIndexOf("/") + 1);
  const read = async (p) => (await fetch(p)).arrayBuffer();
  const out = await Catchy.renderOffline(manifest, (p) => read(dir + p), patchId, events, seconds, sr);
  return out.map((c) => b64(c));
};
window.live = async (manifestUrl, patchId, key, vel) => {   // the live path: samples and notes arrive by messages, no frame numbers
  const manifest = await (await fetch(manifestUrl)).json();
  const dir = manifestUrl.slice(0, manifestUrl.lastIndexOf("/") + 1);
  const ctx = new AudioContext({ sampleRate: 44100 });
  const engine = new Catchy.Engine(ctx);
  await engine.init();
  const inst = engine.loadInstrument(manifest, async (p) => (await fetch(dir + p)).arrayBuffer());
  const patch = await inst.createPatch(patchId);
  const an = ctx.createAnalyser(); an.fftSize = 2048;
  patch.output.connect(an);
  const buf = new Float32Array(an.fftSize);
  const peak = () => { an.getFloatTimeDomainData(buf); return buf.reduce((m, v) => Math.max(m, Math.abs(v)), 0); };
  await ctx.resume();
  await new Promise((r) => setTimeout(r, 300));
  const silent = peak();
  patch.noteOn(key, vel);
  let heard = 0;
  for (let i = 0; i < 20; i++) { await new Promise((r) => setTimeout(r, 40)); heard = Math.max(heard, peak()); }
  patch.noteOff(key);
  let after = 1;
  for (let i = 0; i < 40; i++) { await new Promise((r) => setTimeout(r, 50)); after = peak(); if (after < 1e-4) break; }
  await ctx.close();
  return { silent, heard, after, rate: ctx.sampleRate };
};
window.rack = async (settings, seconds, sr) => {            // the effects rack on a steady, bright, slightly different left and right
  const ctx = new OfflineAudioContext(2, Math.ceil(seconds * sr), sr);
  const n = Math.ceil(1.5 * sr), src = ctx.createBuffer(2, n, sr);
  for (let c = 0; c < 2; c++) {
    const d = src.getChannelData(c);
    for (let i = 0; i < n; i++) {
      const t = i / sr; let v = 0;
      for (let h = 1; h <= 20; h++) v += Math.sin(2 * Math.PI * 220 * h * t + (c ? 0.9 * h : 0)) / h * (c && h % 3 === 0 ? 0.4 : 1);
      d[i] = v * 0.12 * Math.min(1, t / 0.02, (n - i) / sr / 0.02);
    }
  }
  const node = ctx.createBufferSource(); node.buffer = src;
  const rack = new CatchyFx.Rack(ctx);
  node.connect(rack.input); rack.output.connect(ctx.destination);
  for (const [k, v] of Object.entries(settings)) rack.set(k, v);
  await new Promise((r) => setTimeout(r, 400));                // a new reverb tail is made when the knob has rested
  node.start();
  const out = await ctx.startRendering();
  return { input: [b64(src.getChannelData(0)), b64(src.getChannelData(1))], out: [b64(out.getChannelData(0)), b64(out.getChannelData(1))] };
};
window.ready = true;
</script>"""


def tone(root_key, seconds, stereo=False, decay=1.2, sr=SR, vibrato=0.0):
    """A bright decaying tone with a few harmonics, so that mistakes in pitch, interpolation or level show up."""
    f = 440.0 * 2.0 ** ((root_key - 69) / 12.0)
    t = np.arange(int(seconds * sr)) / sr
    x = sum(np.sin(2 * np.pi * f * h * t + vibrato * np.sin(2 * np.pi * 5.0 * t)) / h for h in (1, 2, 3, 5))
    x = x * np.exp(-t / decay) * (1.0 - np.exp(-t / 0.004)) * 0.3
    if not stereo:
        return x.astype(np.float32)
    y = sum(np.sin(2 * np.pi * f * 1.003 * h * t) / h for h in (1, 2, 3)) * np.exp(-t / decay) * (1.0 - np.exp(-t / 0.004)) * 0.3
    return np.stack([x, y], axis=1).astype(np.float32)


def sustained(root_key, seconds, sr=SR):
    f = 440.0 * 2.0 ** ((root_key - 69) / 12.0)
    t = np.arange(int(seconds * sr)) / sr
    x = (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(2 * np.pi * 2 * f * t + 0.5) + 0.1 * np.sin(2 * np.pi * 3 * f * t)) * 0.3
    x *= 1.0 + 0.1 * np.sin(2 * np.pi * 3.0 * t)
    return (x * (1.0 - np.exp(-t / 0.05))).astype(np.float32)


def voice(**kw):
    v = {"attack_s": 0.004, "release_s": 0.25, "gain_db": -6.0, "dynamic_range_db": 24.0, "velocity_curve": 1.0,
         "lowpass_hz": None, "highpass_hz": None, "loop_decay_s": None}
    v.update(kw)
    return v


def build_fixture(folder):
    """Write the samples, the reverb impulse response and the manifest; return the manifest dict."""
    folder = Path(folder)
    (folder / "samples").mkdir(parents=True)
    (folder / "ir").mkdir()
    zones = {}

    def write(name, data):
        sf.write(folder / "samples" / name, data, SR, subtype="PCM_24")
        return f"samples/{name}"

    # a piano-like patch: three sampled keys, two velocity layers, a mono one and a stereo one
    piano = []
    for root_key, stereo in ((48, False), (60, True), (72, False)):
        lo, hi = (36, 54) if root_key == 48 else (55, 66) if root_key == 60 else (67, 84)
        for lv, hv, gain in ((1, 80, 0.0), (81, 127, 3.0)):
            piano.append({"s": write(f"p{root_key}_{lv}.wav", tone(root_key + (1 if lv > 1 else 0) * 0, 3.0, stereo, vibrato=0.0)),
                          "lk": lo, "hk": hi, "lv": lv, "hv": hv, "root": root_key, "g": gain, "rl": 0.0})
    # round robins: three versions of one key
    rr = [{"s": write(f"rr{i}.wav", tone(60, 1.5, decay=0.5 + 0.2 * i)), "lk": 36, "hk": 84, "lv": 1, "hv": 127, "root": 60,
           "g": 0.0, "rr": [i + 1, 3]} for i in range(3)]
    # a looped, sustained patch (loop points in seconds) with a one-shot and a start offset in other zones
    loop = [{"s": write("loop60.wav", sustained(60, 2.0)), "lk": 40, "hk": 80, "lv": 1, "hv": 127, "root": 60, "g": 0.0,
             "loop": [0.4, 1.6, 0.08]}]
    hits = [{"s": write("hit.wav", tone(60, 0.6, decay=0.15)), "lk": 36, "hk": 36, "lv": 1, "hv": 127, "root": 36, "g": 0.0, "os": 1},
            {"s": write("start.wav", tone(60, 1.0, decay=0.4)), "lk": 37, "hk": 37, "lv": 1, "hv": 127, "root": 37, "g": -2.0, "st": 0.05},
            {"s": write("hatc.wav", tone(72, 0.5, decay=0.2)), "lk": 42, "hk": 42, "lv": 1, "hv": 127, "root": 42, "g": 0.0, "grp": 1, "os": 1},
            {"s": write("hato.wav", tone(72, 1.0, decay=0.6)), "lk": 46, "hk": 46, "lv": 1, "hv": 127, "root": 46, "g": 0.0, "off_by": 1}]
    sub = [{"s": write("sub.wav", tone(36, 2.0, decay=1.5)), "lk": 24, "hk": 60, "lv": 1, "hv": 127, "root": 36, "g": 0.0}]

    # the reverb's impulse response: made by the reference, so the two engines convolve with the same room
    rv = {"type": "reverb", "decay_s": 0.8, "predelay_ms": 10, "damping": 0.5, "mix": 0.35, "low_cut_hz": 200, "high_cut_hz": 9000}
    sf.write(folder / "ir" / "room.wav", reverb_ir(rv, SR), SR, subtype="PCM_24")

    eq = {"type": "eq", "bands": [{"type": "hp", "freq": 90}, {"type": "peak", "freq": 1200, "gain_db": 3.0, "q": 1.1},
                                    {"type": "high_shelf", "freq": 6000, "gain_db": -4.0, "slope": 0.8}, {"type": "low_shelf", "freq": 200, "gain_db": 2.0}]}
    patches = [
        {"id": "dry", "name": "Dry piano", "voice": voice(), "zones": piano, "fx": [],
         "key_names": {"69": "Take you back \u00b7 Em \u00b7 70 BPM", "71": "Hold up"}},
        {"id": "filtered", "name": "Tone filters", "voice": voice(highpass_hz=120, lowpass_hz=4000, decay_s=0.9), "zones": piano, "fx": []},
        {"id": "rr", "name": "Round robin", "voice": voice(release_s=0.1), "zones": rr, "fx": []},
        {"id": "loop", "name": "Loop", "voice": voice(attack_s=0.05, release_s=0.4, loop_decay_s=2.0), "zones": loop, "fx": []},
        {"id": "kit", "name": "Kit", "voice": voice(release_s=0.05, choke_s=0.015), "zones": hits, "fx": []},
        {"id": "mono", "name": "Mono", "voice": voice(mono=True, mono_release_s=0.03), "zones": sub, "fx": []},
        {"id": "eq", "name": "EQ", "voice": voice(), "zones": piano, "fx": [eq]},
        {"id": "sat", "name": "Saturation", "voice": voice(gain_db=-3.0), "zones": piano,
         "fx": [{"type": "saturation", "drive_db": 9.0, "ref_db": -14.0, "bias": 0.12, "mix": 0.8}]},
        {"id": "comp", "name": "Compressor", "voice": voice(gain_db=0.0), "zones": piano,
         "fx": [{"type": "compressor", "threshold_db": -24.0, "ratio": 3.0, "attack_ms": 8.0, "release_ms": 90.0, "knee_db": 6.0, "makeup_db": 2.0}]},
        {"id": "chorus", "name": "Chorus", "voice": voice(), "zones": piano, "fx": [{"type": "chorus", "rate_hz": 0.6, "depth_ms": 3.0, "mix": 0.5, "voices": 3}]},
        {"id": "delay", "name": "Delay", "voice": voice(), "zones": piano, "fx": [{"type": "delay", "time_ms": 331, "feedback": 0.45, "mix": 0.35}]},
        {"id": "width", "name": "Width", "voice": voice(), "zones": piano, "fx": [{"type": "width", "width": 1.6, "bass_mono_hz": 150}]},
        {"id": "trem", "name": "Tremolo", "voice": voice(), "zones": piano, "fx": [{"type": "tremolo", "rate_hz": 5.2, "depth": 0.6, "pan": 0.7}]},
        {"id": "tape", "name": "Tape", "voice": voice(), "zones": piano,
         "fx": [{"type": "tape", "wow_cents": 12.0, "wow_hz": 0.8, "flutter_cents": 5.0, "flutter_hz": 8.0, "drift_cents": 0.0, "mix": 0.7}]},
        {"id": "room", "name": "Reverb", "voice": voice(), "zones": piano, "reverb_ir": "ir/room.wav", "fx": [rv]},
        {"id": "roomwidth", "name": "Reverb then width", "voice": voice(), "zones": piano, "reverb_ir": "ir/room.wav",
         "fx": [rv, {"type": "width", "width": 0.6, "bass_mono_hz": 120}]},
        {"id": "chain", "name": "A whole chain", "voice": voice(gain_db=-4.0), "zones": piano, "reverb_ir": "ir/room.wav", "output_db": 1.5,
         "fx": [eq, {"type": "saturation", "drive_db": 6.0, "ref_db": -12.0}, {"type": "compressor", "threshold_db": -22.0, "ratio": 2.5},
                {"type": "chorus", "mix": 0.3}, {"type": "delay", "time_ms": 260, "feedback": 0.3, "mix": 0.2}, rv]},
        {"id": "stackdry", "name": "Stack without effects", "voice": voice(gain_db=-1.0, highpass_hz=40, lowpass_hz=9000), "stack": [
            {"patch": "dry", "transpose": 0, "gain_db": 0.0}, {"patch": "mono", "transpose": -12, "gain_db": -4.0}], "fx": []},
        {"id": "stack", "name": "Stack", "voice": voice(gain_db=-1.0, highpass_hz=40), "stack": [
            {"patch": "dry", "transpose": 0, "gain_db": 0.0}, {"patch": "mono", "transpose": -12, "gain_db": -4.0}],
         "fx": [{"type": "compressor", "threshold_db": -26.0, "ratio": 2.0}]},
    ]
    for p in patches:
        p.setdefault("zones", [])
        if p.get("stack"):
            p["zones"] = []
    return {"format": "catchy-instrument/1", "name": "Test instrument", "default_patch": "dry", "patches": patches, "parts": []}


class Rig:
    """A temporary web root with the player's files, a test instrument and a headless Chromium to run the worklet in."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="catchy-player-test-")
        web = Path(self.tmp)
        os.symlink(ROOT / "player", web / "player")
        (web / "harness.html").write_text(HARNESS, encoding="utf-8")
        self.inst_dir = web / "inst"
        self.manifest = build_fixture(self.inst_dir)
        (self.inst_dir / "instrument.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        handler = functools.partial(Quiet, directory=self.tmp)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        self.page = self.browser.new_page()
        self.page.on("pageerror", lambda e: print("page error:", e))
        self.page.goto(f"http://127.0.0.1:{self.port}/harness.html")
        self.page.wait_for_function("window.ready === true")
        self.reference = Engine(Instrument(self.manifest), self.inst_dir, sr=SR)

    def close(self):
        self.browser.close()
        self.pw.stop()
        self.server.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def python(self, patch, notes, tail_s=1.0):
        audio, _ = self.reference.render(notes, patch=patch, tail_s=tail_s, peak_limit=1e9)
        return audio

    def browser_render(self, patch, notes, seconds, extra=None):
        events = list(extra or [])
        for n in notes:
            start = int(round(n.time * SR))
            events.append({"type": "on", "key": n.key, "vel": n.vel, "frame": start})
            events.append({"type": "off", "key": n.key, "frame": start + max(int(n.dur * SR), 1)})
        out = self.page.evaluate("([u, p, e, s, sr]) => window.run(u, p, e, s, sr)",
                                 [f"http://127.0.0.1:{self.port}/inst/instrument.json", patch, events, seconds, SR])
        chans = [np.frombuffer(base64.b64decode(c), dtype=np.float32) for c in out]
        return np.stack(chans, axis=1)


def compare(ref, got, max_lag=0):
    """Relative error of the browser render against the reference, after the best alignment within max_lag samples."""
    n = min(len(ref), len(got))
    best = None
    for lag in range(-max_lag, max_lag + 1):
        a = ref[max(0, -lag):n - max(0, lag)]
        b = got[max(0, lag):n - max(0, -lag)]
        m = min(len(a), len(b))
        err = float(np.sqrt(np.mean((a[:m] - b[:m]) ** 2)) / (np.sqrt(np.mean(a[:m] ** 2)) + 1e-12))
        if best is None or err < best[0]:
            best = (err, lag)
    return best


def phrase():
    """Chords and runs over the whole range, soft and hard, some notes held and some short."""
    notes = []
    for i, k in enumerate((48, 52, 55, 60, 64, 67, 72, 76)):
        notes.append(Note(0.05 + i * 0.22, 0.9, k, 60 + 8 * i))
    for i, k in enumerate((50, 57, 62, 69, 74, 79)):
        notes.append(Note(2.0 + i * 0.15, 0.4, k, 110))
    notes.append(Note(3.2, 1.2, 40, 90))
    notes.append(Note(3.2, 1.2, 47, 90))
    return notes


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class EngineAgainstReferenceTests(unittest.TestCase):
    rig = None

    @classmethod
    def setUpClass(cls):
        try:
            cls.rig = Rig()
        except Exception as exc:      # no Chromium here
            raise unittest.SkipTest(f"headless Chromium is not available: {exc}")

    @classmethod
    def tearDownClass(cls):
        if cls.rig:
            cls.rig.close()

    def check(self, patch, notes, tail=1.0, tol=1e-3, lag=0):
        ref = self.rig.python(patch, notes, tail)
        got = self.rig.browser_render(patch, notes, ref.shape[0] / SR)
        err, at = compare(ref, got, lag)
        print(f"  {patch}: error {err:.2e} (lag {at})", flush=True)
        self.assertLess(err, tol, (patch, err, at))
        return ref, got

    def test_dry_voices_match(self):
        self.check("dry", phrase(), tol=2e-4)

    def test_tone_filters_and_decay_match(self):
        self.check("filtered", phrase(), tol=2e-4)

    def test_round_robins_take_turns_in_the_same_order(self):
        notes = [Note(0.1 + i * 0.4, 0.3, 60 + (i % 3), 100) for i in range(9)]
        self.check("rr", notes, tol=2e-4)

    def test_loops_sustain_and_fade_like_the_reference(self):
        notes = [Note(0.1, 3.4, 60, 100), Note(1.0, 4.0, 67, 80), Note(2.2, 0.5, 55, 120)]
        self.check("loop", notes, tail=1.0, tol=2e-4)

    def test_one_shots_start_offsets_and_chokes_match(self):
        notes = [Note(0.0, 0.02, 36, 110), Note(0.5, 0.05, 37, 90), Note(1.0, 0.05, 46, 100), Note(1.3, 0.05, 42, 100),
                 Note(1.9, 0.05, 46, 100), Note(2.5, 0.05, 42, 80)]
        self.check("kit", notes, tail=1.0, tol=2e-4)

    def test_a_mono_patch_cuts_the_last_note(self):
        notes = [Note(0.1, 1.0, 36, 100), Note(0.5, 0.8, 43, 100), Note(1.0, 0.3, 40, 90), Note(1.8, 0.6, 31, 110)]
        self.check("mono", notes, tol=2e-4)

    def test_eq_matches(self):
        self.check("eq", phrase(), tol=1e-4)

    def test_width_and_tremolo_match(self):
        self.check("width", phrase(), tol=1e-4)
        self.check("trem", phrase(), tol=1e-4)

    def test_chorus_and_delay_match(self):
        self.check("chorus", phrase(), tol=1e-3)
        self.check("delay", phrase(), tail=2.5, tol=1e-3)

    def test_tape_matches_without_drift(self):
        self.check("tape", phrase(), tol=2e-3)

    def test_saturation_matches_within_the_filter_differences(self):
        self.check("sat", phrase(), tol=3e-3, lag=12)

    def test_compressor_follows_the_reference(self):
        self.check("comp", phrase(), tol=0.05, lag=6)

    def test_reverb_matches(self):
        self.check("room", phrase(), tail=1.6, tol=1e-3)
        self.check("roomwidth", phrase(), tail=1.6, tol=1e-3)

    def test_a_whole_chain_matches(self):
        self.check("chain", phrase(), tail=2.0, tol=0.01, lag=16)

    def knobs(self, patch, notes, seconds, **knobs):
        """The same notes with live knobs set before they play: attack, release, decay in seconds, tune in cents."""
        extra = [{"type": "param", "name": n, "value": v, "frame": 0} for n, v in knobs.items()]
        return self.rig.browser_render(patch, notes, seconds, extra=extra)[:, 0]

    @staticmethod
    def level(x, a, b):
        seg = x[int(a * SR):int(b * SR)]
        return float(np.sqrt(np.mean(seg ** 2)))

    @staticmethod
    def centroid(x, a, b):
        seg = x[int(a * SR):int(b * SR)] * np.hanning(int(b * SR) - int(a * SR))
        mag = np.abs(np.fft.rfft(seg, 1 << 16))
        freq = np.fft.rfftfreq(1 << 16, 1 / SR)
        return float((mag * freq).sum() / (mag.sum() + 1e-12))

    def test_the_live_envelope_and_tune_knobs_change_the_notes_played_after_them(self):
        notes = [Note(0.1, 1.0, 60, 100)]
        base = self.knobs("loop", notes, 3.0)
        # attack: a slow rise leaves the first moments much quieter, and the note still arrives
        slow = self.knobs("loop", notes, 3.0, attack=0.45)
        self.assertLess(self.level(slow, 0.1, 0.25), 0.35 * self.level(base, 0.1, 0.25))
        self.assertGreater(self.level(slow, 0.7, 1.0), 0.5 * self.level(base, 0.7, 1.0))
        # release: the tail after the key goes up is far longer with a long release
        long_tail = self.knobs("loop", notes, 3.0, release=1.6)
        self.assertGreater(self.level(long_tail, 1.5, 2.0), 20 * self.level(base, 1.5, 2.0) + 1e-6)
        short_tail = self.knobs("loop", notes, 3.0, release=0.01)
        self.assertLess(self.level(short_tail, 1.25, 1.6), self.level(base, 1.25, 1.6) + 1e-9)
        # decay: a held note fades while the key is down
        faded = self.knobs("loop", notes, 3.0, decay=0.25)
        self.assertLess(self.level(faded, 0.8, 1.1), 0.5 * self.level(base, 0.8, 1.1))
        # tune: an octave up in cents doubles the pitch, a semitone moves it a little
        up = self.knobs("loop", notes, 3.0, tune=1200)
        ratio = self.centroid(up, 0.3, 0.8) / self.centroid(base, 0.3, 0.8)
        self.assertTrue(1.7 < ratio < 2.3, ratio)
        small = self.knobs("loop", notes, 3.0, tune=100)
        ratio = self.centroid(small, 0.3, 0.8) / self.centroid(base, 0.3, 0.8)
        self.assertTrue(1.03 < ratio < 1.09, ratio)
        # a stack passes the knobs to every layer
        stack = self.knobs("stackdry", notes, 3.0, tune=1200)
        plain = self.knobs("stackdry", notes, 3.0)
        self.assertGreater(self.centroid(stack, 0.3, 0.8), 1.5 * self.centroid(plain, 0.3, 0.8))

    def rack(self, **settings):
        got = self.rig.page.evaluate("([s, sec, sr]) => window.rack(s, sec, sr)", [settings, 4.0, SR])
        dec = lambda c: np.frombuffer(base64.b64decode(c), dtype=np.float32)
        n = int(4.0 * SR)
        inp = np.stack([dec(c) for c in got["input"]], axis=1)
        inp = np.vstack([inp, np.zeros((n - len(inp), 2), dtype=np.float32)])
        return inp, np.stack([dec(c) for c in got["out"]], axis=1)

    def test_every_rack_control_changes_the_sound_and_the_plain_rack_does_not(self):
        rms = lambda x, a, b: float(np.sqrt(np.mean(x[int(a * SR):int(b * SR)] ** 2)) + 1e-12)
        inp, plain = self.rack()
        self.assertLess(float(np.sqrt(np.mean((plain - inp) ** 2)) / np.sqrt(np.mean(inp ** 2))), 1.5e-2)          # untouched, the rack leaves the sound alone
        base_c = self.centroid(plain[:, 0], 0.3, 1.2)
        # tone tilts the brightness both ways, the cutoff closes the top
        self.assertGreater(self.centroid(self.rack(tone=1)[1][:, 0], 0.3, 1.2), 1.12 * base_c)
        self.assertLess(self.centroid(self.rack(tone=-1)[1][:, 0], 0.3, 1.2), 0.9 * base_c)
        self.assertLess(self.centroid(self.rack(cutoff=700)[1][:, 0], 0.3, 1.2), 0.6 * base_c)
        # drive adds harmonics without a jump in level
        driven = self.rack(drive=1)[1]
        self.assertGreater(self.centroid(driven[:, 0], 0.3, 1.2), 1.05 * base_c)
        self.assertTrue(0.4 < rms(driven, 0.3, 1.2) / rms(plain, 0.3, 1.2) < 1.6)
        # tremolo swells the volume at its rate
        def swing(x):
            w = int(0.02 * SR); seg = np.abs(x[int(0.3 * SR):int(1.3 * SR), 0]); k = len(seg) // w
            env = seg[:k * w].reshape(k, w).max(axis=1)
            return float(env.std() / env.mean())
        self.assertLess(swing(plain), 0.03)
        self.assertGreater(swing(self.rack(trem=1, trate=5)[1]), 0.15)
        # vibrato smears the upper harmonics (880 Hz here)
        def peak(x):
            seg = x[int(0.3 * SR):int(1.3 * SR), 0] * np.hanning(int(1.0 * SR)); mag = np.abs(np.fft.rfft(seg, 1 << 17)); f = np.fft.rfftfreq(1 << 17, 1 / SR)
            return float(mag[(f > 860) & (f < 900)].max())
        self.assertLess(peak(self.rack(vib=1, vrate=5)[1]), 0.7 * peak(plain))
        # chorus, delay and reverb change the sound, and the last two leave a tail after the notes stop
        self.assertGreater(float(np.sqrt(np.mean((self.rack(chorus=1)[1] - plain) ** 2)) / rms(plain, 0.3, 1.2)), 0.2)
        tail = lambda x, a, b: float(np.sqrt(np.mean(x[int(a * SR):int(b * SR)] ** 2)))
        echoes = self.rack(delay=0.7, dtime=250, dfb=0.4)[1]
        self.assertGreater(tail(echoes, 1.7, 2.6), 0.05 * rms(plain, 0.3, 1.2))
        self.assertLess(tail(plain, 1.7, 2.6), 1e-4)
        big = self.rack(reverb=0.6, rsize=2.5)[1]
        small = self.rack(reverb=0.6, rsize=0.5)[1]
        self.assertGreater(tail(big, 1.7, 2.6), 0.03 * rms(plain, 0.3, 1.2))
        self.assertGreater(tail(big, 2.5, 3.9), 3 * tail(small, 2.5, 3.9))
        # width: mono at the left end, the same as it came in in the middle, wider at the right
        side = lambda x: float(np.sqrt(np.mean((x[int(0.3 * SR):int(1.3 * SR), 0] - x[int(0.3 * SR):int(1.3 * SR), 1]) ** 2)))
        self.assertLess(side(self.rack(width=0)[1]), 1e-3 * side(inp))
        self.assertTrue(0.97 < side(plain) / side(inp) < 1.03)
        self.assertTrue(1.8 < side(self.rack(width=2)[1]) / side(inp) < 2.2)

    def test_every_kind_of_instrument_has_a_big_set_of_its_own(self):
        got = self.rig.page.evaluate("""() => {
          const F = CatchyFx, out = {};
          for (const [k, sets] of Object.entries(F.SETS)) out[k] = sets.flatMap(([title, ids]) => ids);
          return { sets: out, known: Object.keys(F.CONTROLS),
            kinds: [['Bass', 'Finger Bass'], ['Rhodes', 'Dream Rhodes'], ['Keys', 'Grand'], ['Strings', 'Cellos'], ['Winds', 'Alto Sax'], ['Guitar', 'Banjo'],
                    ['Mallets and Bells', 'Marimba'], ['Drums', 'Afrobeats Kit'], ['Live Drums', 'Live Kit'], ['808', '808 Sub']].map(([g, n]) => F.kindOf(g, n)) };
        }""")
        self.assertEqual(got["kinds"], ["bass", "rhodes", "keys", "strings", "winds", "guitar", "mallets", "drums", "drums", "bass"])
        for kind, ids in got["sets"].items():
            self.assertGreaterEqual(len(ids), 9, kind)                     # a producer has something to tweak on every instrument
            self.assertEqual(len(ids), len(set(ids)), kind)
            for i in ids:
                self.assertIn(i, got["known"], (kind, i))
        shared = set.intersection(*[set(v) for v in got["sets"].values()])
        self.assertIn("reverb", shared)
        self.assertGreaterEqual(len({tuple(v) for v in got["sets"].values()}), len(got["sets"]))   # and no two kinds are the same
        self.assertIn("decay", got["sets"]["bass"]); self.assertIn("vib", got["sets"]["strings"]); self.assertIn("trem", got["sets"]["rhodes"])

    def test_a_stack_patch_matches(self):
        self.check("stackdry", phrase(), tail=1.0, tol=2e-4)
        self.check("stack", phrase(), tail=1.0, tol=0.05, lag=6)


    def test_live_notes_reach_the_speakers_and_die_away_after_the_release(self):
        got = self.rig.page.evaluate("([u, p]) => window.live(u, p, 60, 100)", [f"http://127.0.0.1:{self.rig.port}/inst/instrument.json", "room"])
        print("  live:", got, flush=True)
        self.assertLess(got["silent"], 1e-6)
        self.assertGreater(got["heard"], 0.01)
        self.assertLess(got["after"], 1e-3)


def make_pack(folder):
    """A small pack in `folder`: the test instrument as one set, and a four-bar song with two stems."""
    folder = Path(folder)
    inst = folder / "instruments" / "test"
    manifest = build_fixture(inst)
    manifest.update({"id": "test", "name": "Test instrument", "genre": "Test",
                     "listed": [{"id": "dry", "name": "Test: Dry piano", "group": "Keys", "note": "Plain samples."},
                                {"id": "room", "name": "Test: Reverb piano", "group": "Keys", "note": "With a room."}]})
    (inst / "instrument.json").write_text(json.dumps(manifest), encoding="utf-8")
    song = folder / "songs" / "demo"
    (song / "stems").mkdir(parents=True)
    t = np.arange(int(8.4 * SR)) / SR
    bass = (0.3 * np.sin(2 * np.pi * 55 * t)).astype(np.float32)
    hat = (0.1 * np.random.default_rng(3).standard_normal(len(t)) * (np.sin(2 * np.pi * 4 * t) > 0.5)).astype(np.float32)
    for name, x in (("bass", bass), ("hat", hat), ("master", bass + hat)):
        path = song / ("master.ogg" if name == "master" else f"stems/{name}.ogg")
        sf.write(path, np.stack([x, x], axis=1), SR, format="OGG", subtype="VORBIS")
    sheet = {"format": "catchy-player-pack/1", "kind": "song", "id": "demo", "title": "Demo song", "genre": "Test", "bpm": 120.0, "key": "A minor",
             "bars": 4, "seconds": 8.4,
             "sections": [{"name": "verse", "bars": 2, "first_bar": 1, "start_s": 0.0, "chords": ["Am", "F"]},
                          {"name": "hook", "bars": 2, "first_bar": 3, "start_s": 4.0, "chords": ["C", "G"]}],
             "tracks": [{"key": "bass", "name": "Bass", "patch": "dry", "midi_channel": 1, "file": "stems/bass.ogg"},
                        {"key": "hat", "name": "Hats", "patch": "none.none", "midi_channel": 2, "file": "stems/hat.ogg"}],
             "master": "master.ogg", "stems_gain_db": 3.0, "midi": None}
    (song / "song.json").write_text(json.dumps(sheet), encoding="utf-8")


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class PlayerScreensTests(unittest.TestCase):
    """The player page itself, in headless Chromium: opened from a server, and opened from a folder."""

    @classmethod
    def setUpClass(cls):
        import serve
        import build_pack
        cls.tmp = tempfile.mkdtemp(prefix="catchy-player-ui-")
        make_pack(cls.tmp)
        cls.copy = tempfile.mkdtemp(prefix="catchy-player-app-")          # the page with its pack beside it, as downloaded
        for name in ("index.html", "player.css", "app.js", "visuals.js", "icons.js", "fx.js", "art.js"):
            shutil.copy(ROOT / "player" / name, cls.copy)
        shutil.copytree(ROOT / "player" / "engine", Path(cls.copy) / "engine")
        shutil.copytree(Path(cls.tmp) / "instruments", Path(cls.copy) / "instruments")
        shutil.copytree(Path(cls.tmp) / "songs", Path(cls.copy) / "songs")
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(serve.Handler, pack=cls.tmp))
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        try:
            cls.pw = sync_playwright().start()
            cls.browser = cls.pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as exc:
            raise unittest.SkipTest(f"headless Chromium is not available: {exc}")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        shutil.rmtree(cls.copy, ignore_errors=True)

    def open(self):
        page = self.browser.new_page(viewport={"width": 1280, "height": 800})
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        return page

    def started(self, page):
        page.wait_for_selector("#tabs:not([hidden])", timeout=20000)
        page.wait_for_function("document.querySelector('#load').hidden === true && document.querySelector('#now-name').textContent === 'Dry piano'", timeout=30000)

    def test_from_a_server_play_notes_with_the_keys_and_with_midi(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        self.assertIn("1 song and 1 instrument set", page.inner_text("#start-state"))
        page.click("#start-btn")
        self.started(page)
        self.assertEqual(page.eval_on_selector_all("#patch-list .srow", "e => e.map(b => b.dataset.patch)"), ["dry", "room"])
        # a click on the on-screen C4 plays it and lights the key
        box = page.locator('.key[data-key="60"]').bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 10)
        page.mouse.down()
        page.wait_for_timeout(500)
        self.assertEqual(page.inner_text("#last-note").split()[0], "C4")
        self.assertIn("down", page.get_attribute('.key[data-key="60"]', "class"))
        self.assertGreater(float(page.evaluate("document.querySelector('#meter').style.width").rstrip("%")), 1.0)
        page.mouse.up()
        self.assertNotIn("down", page.get_attribute('.key[data-key="60"]', "class"))
        # MIDI messages: a note on and off, and the sustain pedal
        page.evaluate("CatchyApp.onMidi({ data: [0x90, 64, 101] })")
        self.assertEqual(page.inner_text("#last-note").split(), ["E4", "101"])
        page.evaluate("CatchyApp.onMidi({ data: [0x80, 64, 0] })")
        page.evaluate("CatchyApp.onMidi({ data: [0xB0, 64, 127] })")
        self.assertTrue(page.evaluate("CatchyApp.state.sustain"))
        page.evaluate("CatchyApp.onMidi({ data: [0xB0, 64, 0] })")
        self.assertFalse(page.evaluate("CatchyApp.state.sustain"))
        # transpose moves what sounds, and the note-off still releases the right key
        page.evaluate("() => { const t = document.querySelector('#tr'); t.value = 5; t.dispatchEvent(new Event('input')); }")
        page.evaluate("CatchyApp.onMidi({ data: [0x90, 60, 90] })")
        self.assertEqual(page.inner_text("#last-note").split()[0], "F4")
        page.evaluate("CatchyApp.onMidi({ data: [0x80, 60, 0] })")
        self.assertNotIn("down", page.get_attribute('.key[data-key="65"]', "class"))
        # picking another sound loads it (the one with a reverb needs its impulse response)
        page.click('#patch-list button[data-patch="room"]')
        page.wait_for_function("document.querySelector('#load').hidden === true && document.querySelector('#now-name').textContent === 'Reverb'", timeout=30000)
        self.assertEqual(self.errors, [])

    def test_from_a_server_play_a_song_with_the_mixer(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        page.click("#start-btn")
        self.started(page)
        page.click("#tab-songs")
        page.click("#song-list button[data-song='demo']")
        page.wait_for_function("!document.querySelector('#t-play').disabled", timeout=30000)
        self.assertEqual(page.eval_on_selector_all("#timeline .sec", "e => e.length"), 2)
        self.assertEqual(page.eval_on_selector_all("#chart .bar", "e => e.map(b => b.textContent)"), ["Am", "F", "C", "G"])
        # the stems and the master decode to the same length, so they stay in step
        lengths = page.evaluate("CatchyApp.state.S.bufs.map(b => b.length).concat([CatchyApp.state.S.master.length])")
        self.assertEqual(len(set(lengths)), 1, lengths)
        page.click("#t-play")
        page.wait_for_timeout(1500)
        pos = page.evaluate("CatchyApp.state.S.playing ? 1 : 0")
        self.assertEqual(pos, 1)
        self.assertRegex(page.inner_text("#t-time"), r"^0:0[1-2] / 0:08$")
        self.assertIn("now-bar", page.get_attribute("#chart .bar:nth-of-type(1)", "class") or "")
        # stems: muting a part closes its gain; solo silences the rest
        page.click("#mode-stems")
        page.click("#mixer .lane:nth-child(1) .mini.m")
        page.wait_for_timeout(300)
        gains = page.evaluate("CatchyApp.state.S.tracks.map(t => t.gain.gain.value)")
        self.assertLess(gains[0], 0.01)
        self.assertGreater(gains[1], 0.9)
        self.assertIn("off", page.get_attribute("#mixer .lane:nth-child(1)", "class"))          # a silenced lane is shown dimmed
        self.assertNotIn("off", page.get_attribute("#mixer .lane:nth-child(2)", "class"))
        # every part is a coloured lane with its category and name, and a click on its waveform jumps there
        self.assertEqual(page.eval_on_selector_all("#mixer .lane .lane-cat", "e => e.length"), 2)
        self.assertTrue(page.inner_text("#mixer .lane:nth-child(1) .lane-name").strip())
        self.assertTrue(page.eval_on_selector("#mixer .lane:nth-child(1) .lane-wave", "e => getComputedStyle(e).backgroundColor !== 'rgba(0, 0, 0, 0)'"))
        wave = page.locator("#mixer .lane:nth-child(1) .lane-wave").bounding_box()
        page.mouse.click(wave["x"] + wave["width"] * 0.5, wave["y"] + wave["height"] / 2)
        page.wait_for_timeout(250)
        self.assertRegex(page.inner_text("#t-time"), r"^0:0[3-5] / 0:08$")
        self.assertRegex(page.eval_on_selector("#mixer", "e => e.style.getPropertyValue('--prog')"), r"^\d+(\.\d+)?%$")
        page.click("#mixer .lane:nth-child(1) .mini.m")
        page.click("#mixer .lane:nth-child(2) .mini.s")
        page.wait_for_timeout(300)
        gains = page.evaluate("CatchyApp.state.S.tracks.map(t => t.gain.gain.value)")
        self.assertLess(gains[0], 0.01)
        self.assertGreater(gains[1], 0.9)
        # the part whose sound the pack has can be played by hand: its stem is muted and its patch loads
        page.click("#mixer .lane:nth-child(1) .playme")
        page.wait_for_function("CatchyApp.state.current && CatchyApp.state.current.patchId === 'dry'", timeout=20000)
        self.assertEqual(page.get_attribute("#mixer .lane:nth-child(1) .mini.m", "aria-pressed"), "true")
        # loop the section: playback stays inside it
        page.click("#mixer .lane:nth-child(2) .mini.s")
        page.evaluate("CatchyApp.seek(3.0)")
        page.check("#loop-on")
        page.wait_for_timeout(2600)
        where = page.evaluate("(() => { const s = CatchyApp.state.S; return s.offset + (CatchyApp.state.ctx.currentTime - s.startedAt); })()")
        self.assertGreater(where, 4.0)                     # the clock ran past the loop end ...
        self.assertLess(page.evaluate("document.querySelector('#t-time').textContent.split(' / ')[0].replace('0:', '') * 1"), 4.01)   # ... the position did not
        page.click("#t-stop")
        self.assertEqual(self.errors, [])

    def test_from_a_folder_the_page_asks_for_the_pack(self):
        page = self.open()
        page.goto(f"file://{self.copy}/index.html")
        page.wait_for_function("!document.querySelector('#folder-btn').hidden")
        self.assertTrue(page.is_hidden("#start-btn"))
        page.set_input_files("#folder-input", self.copy)
        self.started(page)
        page.click("#tab-songs")
        page.click("#song-list button[data-song='demo']")
        page.wait_for_function("!document.querySelector('#t-play').disabled", timeout=30000)
        page.click("#t-play")
        page.wait_for_timeout(800)
        self.assertTrue(page.evaluate("CatchyApp.state.S.playing"))
        self.assertEqual(self.errors, [])

    def test_browser_lists_the_instruments_and_songs_and_opens_them(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        page.click("#start-btn")
        self.started(page)
        page.click("#tab-browser")
        self.assertEqual(page.eval_on_selector_all("#b-grid .card", "e => e.length"), 1)          # one card for the one group of the one set
        self.assertEqual(page.eval_on_selector_all("#bl-items .srow", "e => e.length"), 2)        # its two sounds are listed on the right, with a star each
        self.assertEqual(page.eval_on_selector_all("#bl-items .fav-btn", "e => e.length"), 2)
        self.assertEqual(page.eval_on_selector_all("#b-songs .card", "e => e.length"), 1)
        self.assertIn("1 instruments", page.inner_text("#b-count"))
        page.fill("#b-search", "zzzz")                                 # nothing matches: the screen says so
        self.assertEqual(page.eval_on_selector_all("#b-grid .card", "e => e.length"), 0)
        self.assertIn("No instrument matches", page.inner_text("#b-grid"))
        self.assertIn("No song matches", page.inner_text("#b-songs"))
        page.fill("#b-search", "")
        # the chips filter: only the kinds of sound this pack has are offered, and a chosen chip can be clicked off again
        page.click("#f-type")
        self.assertEqual(page.eval_on_selector_all("#b-chips .chip", "e => e.map(b => b.textContent)"), ["Keys"])
        page.click('#b-chips .chip[data-chip="Keys"]')
        self.assertEqual(page.eval_on_selector_all("#b-grid .card", "e => e.length"), 1)
        self.assertEqual(page.get_attribute('#b-chips .chip[data-chip="Keys"]', "aria-pressed"), "true")
        page.click('#b-chips .chip[data-chip="Keys"]')
        self.assertEqual(page.get_attribute('#b-chips .chip[data-chip="Keys"]', "aria-pressed"), "false")
        # a star keeps a sound, and "only favourites" shows just those
        page.click("#bl-items li >> nth=1 >> .fav-btn")
        page.click("#b-fav")
        self.assertEqual(page.eval_on_selector_all("#bl-items .srow", "e => e.map(b => b.dataset.open)"), ["room"])
        page.click("#b-fav")
        # the list view and the hidden list
        page.click("#b-view-list")
        self.assertTrue(page.evaluate("document.querySelector('#b-grid').classList.contains('list')"))
        page.click("#b-hide")
        self.assertTrue(page.is_hidden("#b-list"))
        page.click("#b-hide")
        # a song card opens the Songs screen on that song
        page.click("#b-tab-song")
        page.click("#b-songs .card")
        page.wait_for_function("!document.querySelector('#t-play').disabled", timeout=30000)
        self.assertTrue(page.is_visible("#screen-songs"))
        # a sound in the list opens on the Play screen and loads
        page.click("#tab-browser")
        page.click("#b-tab-inst")
        page.click('#bl-items .srow[data-open="room"]')
        page.wait_for_selector("#screen-play:not([hidden])")
        page.wait_for_function("document.querySelector('#load').hidden === true && document.querySelector('#now-name').textContent === 'Reverb'", timeout=30000)
        # the Play list searches and filters to favourites too
        page.fill("#p-search", "dry")
        self.assertEqual(page.eval_on_selector_all("#patch-list .srow", "e => e.map(b => b.dataset.patch)"), ["dry"])
        page.fill("#p-search", "")
        page.click("#p-fav")
        self.assertEqual(page.eval_on_selector_all("#patch-list .srow", "e => e.map(b => b.dataset.patch)"), ["room"])
        self.assertEqual(self.errors, [])

    def test_keys_that_have_names_say_them(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        page.click("#start-btn")
        self.started(page)
        self.assertEqual(page.eval_on_selector_all("#keys .key.named", "e => e.map(k => k.dataset.key)"), ["69", "71"])
        self.assertEqual(page.get_attribute('#keys .key[data-key="71"]', "title"), "Hold up")
        self.assertIn("Take you back", page.get_attribute('#keys .key[data-key="69"]', "aria-label"))
        box = page.locator('#keys .key[data-key="69"]').bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 6)
        self.assertEqual(page.inner_text("#last-note"), "Take you back \u00b7 Em \u00b7 70 BPM")
        box = page.locator('#keys .key[data-key="64"]').bounding_box()               # a key with no name shows the note and the velocity
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 6)
        self.assertRegex(page.inner_text("#last-note"), r"^E4\s+\d+$")
        self.assertEqual(self.errors, [])

    def test_vocals_get_their_own_controls(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        got = page.evaluate("""() => { const F = CatchyFx;
          return { kind: F.kindOf('Vocals', 'Vocals: Hooks'), type: F.typeOf('Vocals', 'Vocals: Adlibs'), types: F.TYPES,
                   ids: F.SETS.vocals.flatMap(([t, ids]) => ids) }; }""")
        self.assertEqual((got["kind"], got["type"]), ("vocals", "Vocals"))
        self.assertIn("Vocals", got["types"])
        self.assertNotIn("release", got["ids"])                          # vocals play to their end
        self.assertIn("decay", got["ids"]); self.assertIn("trem", got["ids"]); self.assertGreaterEqual(len(got["ids"]), 9)

    def test_the_dynamics_dots_and_the_steppers_move_the_values_the_player_reads(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        page.click("#start-btn")
        self.started(page)
        page.focus("#dots")                                             # dynamics
        page.keyboard.press("ArrowUp")
        self.assertEqual(page.input_value("#vel"), "91")
        self.assertEqual(page.get_attribute("#dots", "aria-valuenow"), "91")
        self.assertEqual(page.inner_text("#dyn-val"), "91")
        page.dblclick("#dots")                                          # a double click puts it back
        self.assertEqual(page.input_value("#vel"), "90")
        box = page.locator("#dots").bounding_box()                      # the far right of the dots is the hardest
        page.mouse.click(box["x"] + box["width"] - 1, box["y"] + box["height"] / 2)
        self.assertEqual(page.input_value("#vel"), "127")
        page.mouse.click(box["x"] + 1, box["y"] + box["height"] / 2)
        self.assertEqual(page.input_value("#vel"), "20")
        page.click("#oct-up")                                           # octave, which the computer keyboard (Z and X) also moves
        self.assertEqual(page.input_value("#oct"), "1")
        self.assertEqual(page.inner_text("#oct-read"), "+1")
        for _ in range(6):
            page.click("#oct-down")
        self.assertEqual(page.input_value("#oct"), "-3")                # the bottom of the range, and it stops there
        page.click("#tr-up"); page.click("#tr-up")
        self.assertEqual(page.input_value("#tr"), "2")
        self.assertEqual(page.inner_text("#tr-read"), "+2 st")
        self.assertEqual(self.errors, [])

    def test_the_sound_controls_follow_the_instrument_and_are_kept_for_each_sound(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        page.click("#start-btn")
        self.started(page)
        labels = page.eval_on_selector_all("#knobs .k-cap", "e => e.map(x => x.textContent)")
        groups = page.eval_on_selector_all("#knobs .rg-title", "e => e.map(x => x.textContent)")
        self.assertGreaterEqual(len(labels), 9)                         # not just three: envelope, tone, motion and space
        self.assertEqual(groups, ["Envelope", "Tone", "Motion", "Space"])
        for need in ("Attack", "Release", "Tone", "Drive", "Reverb", "Size", "Delay"):
            self.assertIn(need, labels)
        reverb = page.locator("#knobs .knob", has=page.locator(".k-cap", has_text="Reverb")).first
        self.assertEqual(reverb.locator(".k-read").inner_text(), "0%")
        reverb.focus()
        for _ in range(10):
            page.keyboard.press("ArrowUp")
        self.assertEqual(reverb.locator(".k-read").inner_text(), "10%")
        # the knob is remembered for this sound when the player is opened again, and the other sound has its own
        page.click('#patch-list button[data-patch="room"]')
        page.wait_for_function("document.querySelector('#load').hidden === true && document.querySelector('#now-name').textContent === 'Reverb'", timeout=30000)
        other = page.locator("#knobs .knob", has=page.locator(".k-cap", has_text="Reverb")).first
        self.assertEqual(other.locator(".k-read").inner_text(), "0%")
        page.click('#patch-list button[data-patch="dry"]')
        page.wait_for_function("document.querySelector('#load').hidden === true && document.querySelector('#now-name').textContent === 'Dry piano'", timeout=30000)
        again = page.locator("#knobs .knob", has=page.locator(".k-cap", has_text="Reverb")).first
        self.assertEqual(again.locator(".k-read").inner_text(), "10%")
        page.click("#fx-reset")                                         # and Reset puts everything back where the sound was built
        self.assertEqual(again.locator(".k-read").inner_text(), "0%")
        self.assertEqual(self.errors, [])

    def test_photos_follow_the_sound(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("window.CatchyVisuals !== undefined")
        got = page.evaluate("""['piano.wurlitzer Piano: Wurlitzer', 'mallets.sun_pan Mallets and Bells: Sunny Pan', 'strings.cellos Strings: Cellos',
            'bass.upright Bass: Upright', 'piano.grand Piano: Grand', 'rhodes.dream Rhodes: Dream Rhodes', 'nothing at all'].map((t) => CatchyVisuals.slotFor(t))""")
        self.assertEqual(got, ["wurlitzer", "steelpan", "cello", "double-bass", "grand-piano", "rhodes", None])
        # a song keeps the same picture, whichever time it is asked
        a, b = page.evaluate("[0, 1].map(() => new CatchyVisuals.Photos().forSong('golden-hour-accra', 'Afrobeat'))")
        self.assertEqual(a, b)

    def test_the_icons_are_thin_functional_ones_and_never_stand_for_an_instrument(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("window.CatchyIcons !== undefined")
        self.assertEqual(page.evaluate("document.querySelectorAll('[data-icon]').length"), 0)       # every placeholder became a drawing
        for sel in ("#midi-btn", "#credits-btn", "#t-play", "#t-stop", "#folder-btn", "#b-fav", "#b-view-grid", "#b-view-list", "#f-collapse", "#p-fav"):
            self.assertEqual(page.eval_on_selector_all(sel + " svg.ic", "e => e.length"), 1, sel)
        # the set is the functions of the app; nothing in it draws a piano, a drum or a violin
        names = page.evaluate("Object.keys(CatchyIcons.ICONS)")
        for needed in ("search", "star", "starfill", "grid", "list", "gear", "volume", "info", "plus", "close", "play", "stop", "loop", "keys", "midi"):
            self.assertIn(needed, names)
        for banned in ("piano", "rhodes", "drum", "violin", "bass", "guitar", "horn", "organ", "mallets", "flute", "synth"):
            self.assertNotIn(banned, names)
        self.assertFalse(page.evaluate("'familyOf' in CatchyIcons"))
        self.assertEqual(self.errors, [])

    def test_credits_name_the_photos_the_fonts_and_the_sound_sources(self):
        page = self.open()
        page.goto(f"http://127.0.0.1:{self.port}/")
        page.wait_for_function("document.querySelector('#start-state').textContent.startsWith('Found')")
        page.click("#start-btn")
        self.started(page)
        page.click("#credits-btn")
        page.wait_for_function("!document.querySelector('#credits-samples').textContent.startsWith('Reading')")
        text = page.inner_text("#credits-body").lower()                 # the headings are set in capitals by the style sheet
        for word in ("Photos", "Fonts", "Sound sources", "SIL Open Font License"):
            self.assertIn(word.lower(), text)
        self.assertEqual(self.errors, [])

    def test_a_folder_without_a_pack_is_explained(self):
        page = self.open()
        empty = tempfile.mkdtemp(prefix="catchy-empty-")
        try:
            Path(empty, "readme.txt").write_text("nothing here", encoding="utf-8")
            page.goto(f"file://{self.copy}/index.html")
            page.wait_for_function("!document.querySelector('#folder-btn').hidden")
            page.set_input_files("#folder-input", empty)
            page.wait_for_selector("#start-error:not([hidden])")
            self.assertIn("no songs or instruments", page.inner_text("#start-error"))
        finally:
            shutil.rmtree(empty, ignore_errors=True)


class PackagingTests(unittest.TestCase):
    """library.py (what a pack folder holds) and package.py (the zips people download)."""

    @classmethod
    def setUpClass(cls):
        cls.pack = tempfile.mkdtemp(prefix="catchy-pack-")
        make_pack(cls.pack)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.pack, ignore_errors=True)

    def test_the_library_lists_songs_and_instrument_sets(self):
        import library
        lib = library.scan_library(self.pack)
        self.assertEqual([s["id"] for s in lib["songs"]], ["demo"])
        self.assertEqual([i["id"] for i in lib["instruments"]], ["test"])
        self.assertEqual([p["id"] for p in lib["instruments"][0]["patches"]], ["dry", "room"])

    def test_the_zips_stay_under_the_limit_and_add_up_to_the_whole_player(self):
        import zipfile
        import subprocess
        out = tempfile.mkdtemp(prefix="catchy-zips-")
        inst = sum(f.stat().st_size for f in Path(self.pack, "instruments").rglob("*") if f.is_file())
        biggest_photo = max([f.stat().st_size for f in Path(ROOT, "player", "photos").glob("*") if f.is_file()] or [0])
        limit = max(inst, biggest_photo) + 10_000 + 256 * 1024     # the instrument set fits a zip alone, but not next to the app
        try:
            subprocess.run([sys.executable, "-I", str(ROOT / "player" / "package.py"), "--pack", self.pack, "--out", out,
                            "--max-mib", str(limit / 1048576)], check=True, capture_output=True)
            zips = sorted(Path(out).glob("*.zip"))
            self.assertGreaterEqual(len(zips), 2, "the small limit should force more than one zip")
            names = set()
            for z in zips:
                self.assertLessEqual(z.stat().st_size, limit)
                with zipfile.ZipFile(z) as zf:
                    for info in zf.infolist():
                        self.assertTrue(info.filename.startswith("Catchy-Player/"), info.filename)
                        names.add(info.filename)
                        if info.filename.endswith(".command"):
                            self.assertEqual((info.external_attr >> 16) & 0o111, 0o111, "the Mac launcher must be executable")
            for need in ("index.html", "app.js", "visuals.js", "icons.js", "fx.js", "art.js", "fonts/inter.woff2", "fonts/LICENSE-inter.txt", "photos/credits.json", "serve.py", "library.py", "engine/worklet-src.js", "START-HERE.txt",
                         "start-windows.bat", "songs/demo/song.json", "songs/demo/master.ogg", "instruments/test/instrument.json"):
                self.assertIn("Catchy-Player/" + need, names)
            self.assertTrue(any(n.endswith("/index.html") for n in zipfile.ZipFile(zips[0]).namelist()), "the first zip holds the app")
        finally:
            shutil.rmtree(out, ignore_errors=True)


class WorkletSourceTests(unittest.TestCase):
    def test_the_worklet_source_string_is_up_to_date(self):
        import make_worklet_src
        self.assertEqual((ROOT / "player" / "engine" / "worklet-src.js").read_text(encoding="utf-8"), make_worklet_src.build())


if __name__ == "__main__":
    unittest.main()
