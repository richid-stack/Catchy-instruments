/* Catchy Instruments: the sampler engine as an AudioWorklet.
 *
 * A port of audio-engine/sampler (the Python reference): the same zone choice (key and velocity ranges, round robins,
 * borrowing the nearest sampled key), the same voice (cubic read, attack, raised-cosine release, decay, baked loops,
 * one-shots, mono cuts, choke groups) and the same effects (eq, saturation, compressor, chorus, delay, width, tremolo,
 * tape). Reverb is not here: the player runs it as a ConvolverNode with the impulse response the pack builder made.
 *
 * Two processors:
 *   catchy-voices  voices of one patch, then its tone filters and effects
 *   catchy-fx      only the filters and effects (a stack patch's layers, and what comes after the reverb)
 */
"use strict";

const TWO_PI = Math.PI * 2;
const dbToLin = (db) => Math.pow(10, db / 20);

// ------------------------------------------------------------------------------------------------ filters
function biquadCoefs(kind, freq, sr, gainDb = 0, q = 0.707, slope = 1) {
  const f0 = Math.min(freq, 0.49 * sr);
  const w0 = (TWO_PI * f0) / sr;
  const cw = Math.cos(w0), sw = Math.sin(w0);
  const A = Math.pow(10, gainDb / 40);
  let alpha;
  if (kind === "lp" || kind === "hp" || kind === "peak" || kind === "notch") alpha = sw / (2 * q);
  else alpha = (sw / 2) * Math.sqrt(Math.max((A + 1 / A) * (1 / slope - 1) + 2, 0));
  let b, a;
  if (kind === "lp") { b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]; a = [1 + alpha, -2 * cw, 1 - alpha]; }
  else if (kind === "hp") { b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]; a = [1 + alpha, -2 * cw, 1 - alpha]; }
  else if (kind === "notch") { b = [1, -2 * cw, 1]; a = [1 + alpha, -2 * cw, 1 - alpha]; }
  else if (kind === "peak") { b = [1 + alpha * A, -2 * cw, 1 - alpha * A]; a = [1 + alpha / A, -2 * cw, 1 - alpha / A]; }
  else {
    const s = 2 * Math.sqrt(A) * alpha;
    if (kind === "low_shelf") {
      b = [A * ((A + 1) - (A - 1) * cw + s), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - s)];
      a = [(A + 1) + (A - 1) * cw + s, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - s];
    } else {
      b = [A * ((A + 1) + (A - 1) * cw + s), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - s)];
      a = [(A + 1) - (A - 1) * cw + s, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - s];
    }
  }
  return [b[0] / a[0], b[1] / a[0], b[2] / a[0], a[1] / a[0], a[2] / a[0]];
}

class Biquad {   // direct form II transposed, as scipy's sosfilt
  constructor(c) { this.b0 = c[0]; this.b1 = c[1]; this.b2 = c[2]; this.a1 = c[3]; this.a2 = c[4]; this.z1 = 0; this.z2 = 0; }
  run(x) {
    const y = this.b0 * x + this.z1;
    this.z1 = this.b1 * x - this.a1 * y + this.z2;
    this.z2 = this.b2 * x - this.a2 * y;
    return y;
  }
}

// ------------------------------------------------------------------------------------------------ effects
// Each effect processes the left and right arrays in place over n samples and remembers its state between blocks.
class EqFx {
  constructor(p, sr) {
    this.l = p.bands.map((b) => new Biquad(biquadCoefs(b.type, b.freq, sr, b.gain_db || 0, b.q || 0.707, b.slope || 1)));
    this.r = p.bands.map((b) => new Biquad(biquadCoefs(b.type, b.freq, sr, b.gain_db || 0, b.q || 0.707, b.slope || 1)));
  }
  process(L, R, n) {
    const ls = this.l, rs = this.r;
    for (let i = 0; i < n; i++) {
      let x = L[i], y = R[i];
      for (let k = 0; k < ls.length; k++) { x = ls[k].run(x); y = rs[k].run(y); }
      L[i] = x; R[i] = y;
    }
  }
}

// 4x oversampling kernels for the saturation: Hann-windowed sinc, 33 taps at the oversampled rate
const OS_TAPS = 33, OS_HALF = 16;
const OS_DOWN = (() => {
  const h = new Float64Array(OS_TAPS);
  let sum = 0;
  for (let k = 0; k < OS_TAPS; k++) {
    const m = k - OS_HALF;
    const sinc = m === 0 ? 1 : Math.sin((Math.PI * m) / 4) / ((Math.PI * m) / 4);
    h[k] = sinc * 0.5 * (1 + Math.cos((Math.PI * m) / (OS_HALF + 1)));
    sum += h[k];
  }
  for (let k = 0; k < OS_TAPS; k++) h[k] /= sum;
  return h;
})();
const OS_UP = OS_DOWN.map((v) => v * 4);

class SaturationFx {
  constructor(p, sr) {
    this.drive = dbToLin(p.drive_db !== undefined ? p.drive_db : 6);
    this.ref = dbToLin(p.ref_db !== undefined ? p.ref_db : -12);
    this.bias = p.bias || 0;
    this.mix = p.mix !== undefined ? p.mix : 1;
    this.tb = Math.tanh(this.bias);
    this.norm = 1 / (this.drive * (1 - this.tb * this.tb));
    this.xh = [new Float64Array(9), new Float64Array(9)];       // the last 9 inputs
    this.yh = [new Float64Array(OS_TAPS), new Float64Array(OS_TAPS)];  // the last 33 oversampled outputs
    this.hp = this.bias ? [new Biquad(biquadCoefs("hp", 20, sr)), new Biquad(biquadCoefs("hp", 20, sr))] : null;
    this.dry = [new Float64Array(8), new Float64Array(8)];       // the dry signal, delayed to line up with the oversampled path
    this.dpos = 0;
  }
  process(L, R, n) {
    const chans = [L, R], { drive, ref, bias, mix, tb, norm } = this;
    for (let c = 0; c < 2; c++) {
      const x = chans[c], xh = this.xh[c], yh = this.yh[c], dry = this.dry[c];
      let dp = this.dpos;
      for (let i = 0; i < n; i++) {
        const xi = x[i];
        for (let k = 8; k > 0; k--) xh[k] = xh[k - 1];
        xh[0] = xi / ref;
        let o = 0;
        for (let p = 0; p < 4; p++) {
          let u = 0;
          for (let k = p, j = 0; k < OS_TAPS; k += 4, j++) u += OS_UP[k] * xh[j];
          const y = (Math.tanh(drive * u + bias) - tb) * norm;
          for (let k = OS_TAPS - 1; k > 0; k--) yh[k] = yh[k - 1];
          yh[0] = y;
          if (p === 0) {   // keep every fourth value, the one on the input's own beat: 16 + 16 taps of delay is exactly 8 samples
            o = 0;
            for (let k = 0; k < OS_TAPS; k++) o += OS_DOWN[k] * yh[k];
          }
        }
        if (this.hp) o = this.hp[c].run(o);
        const d = dry[dp];
        dry[dp] = xi;
        dp = (dp + 1) & 7;
        x[i] = (1 - mix) * d + mix * ref * o;
      }
      if (c === 1) this.dpos = dp;
    }
  }
}

class ChorusFx {
  constructor(p, sr) {
    this.sr = sr;
    this.rate = p.rate_hz !== undefined ? p.rate_hz : 0.35;
    this.depth = ((p.depth_ms !== undefined ? p.depth_ms : 3) * sr) / 1000;
    this.base = ((p.delay_ms !== undefined ? p.delay_ms : 14) * sr) / 1000;
    this.mix = p.mix !== undefined ? p.mix : 0.4;
    this.voices = p.voices !== undefined ? p.voices : 2;
    this.size = 1 << 14; this.mask = this.size - 1;
    this.buf = [new Float32Array(this.size), new Float32Array(this.size)];
    this.n = 0;
  }
  process(L, R, n) {
    const chans = [L, R], { sr, rate, depth, base, mix, voices, mask } = this;
    const inv = 1 / Math.sqrt(voices), norm = 1 / Math.sqrt(1 + mix * mix);
    for (let i = 0; i < n; i++) {
      const t = (this.n + i) / sr, idx = this.n + i;
      for (let c = 0; c < 2; c++) {
        const buf = this.buf[c];
        buf[idx & mask] = chans[c][i];
        let wet = 0;
        for (let v = 0; v < voices; v++) {
          const phase = TWO_PI * (rate * (1 + 0.11 * v) * t + v / voices + 0.5 * c);
          const pos = idx - (base * (1 + 0.18 * v) + depth * Math.sin(phase));
          const i0 = Math.floor(pos), f = pos - i0;
          wet += (buf[i0 & mask] * (1 - f) + buf[(i0 + 1) & mask] * f) * inv;
        }
        chans[c][i] = (chans[c][i] + mix * wet) * norm;
      }
    }
    this.n += n;
  }
}

class DelayFx {   // echoes that bounce between the ears, each repeat darker
  constructor(p, sr) {
    this.d = Math.max(Math.round(((p.time_ms !== undefined ? p.time_ms : 430) * sr) / 1000), 1);
    this.fb = p.feedback !== undefined ? p.feedback : 0.35;
    this.mix = p.mix !== undefined ? p.mix : 0.25;
    this.pp = p.pingpong === undefined ? true : !!p.pingpong;
    const hp = p.highpass_hz !== undefined ? p.highpass_hz : 180, lp = p.lowpass_hz !== undefined ? p.lowpass_hz : 3200;
    this.f = [0, 1].map(() => [new Biquad(biquadCoefs("hp", hp, sr)), new Biquad(biquadCoefs("lp", lp, sr))]);
    this.fbuf = [new Float32Array(this.d), new Float32Array(this.d)];
    this.pos = 0;
  }
  process(L, R, n) {
    const { d, fb, mix, pp, fbuf } = this;
    let pos = this.pos;
    for (let i = 0; i < n; i++) {
      const xl = L[i], xr = R[i];
      const oL = this.f[0][1].run(this.f[0][0].run(fbuf[0][pos]));
      const oR = this.f[1][1].run(this.f[1][0].run(fbuf[1][pos]));
      if (pp) { const m = 0.5 * (xl + xr); fbuf[0][pos] = m + fb * oR; fbuf[1][pos] = fb * oL; }
      else { fbuf[0][pos] = xl + fb * oL; fbuf[1][pos] = xr + fb * oR; }
      pos = pos + 1 === d ? 0 : pos + 1;
      L[i] = xl + mix * oL; R[i] = xr + mix * oR;
    }
    this.pos = pos;
  }
}

class WidthFx {
  constructor(p, sr) {
    this.w = p.width !== undefined ? p.width : 1;
    this.hp = p.bass_mono_hz ? [new Biquad(biquadCoefs("hp", p.bass_mono_hz, sr)), new Biquad(biquadCoefs("hp", p.bass_mono_hz, sr))] : null;
  }
  process(L, R, n) {
    for (let i = 0; i < n; i++) {
      const m = 0.5 * (L[i] + R[i]);
      let s = 0.5 * (L[i] - R[i]) * this.w;
      if (this.hp) s = this.hp[1].run(this.hp[0].run(s));
      L[i] = m + s; R[i] = m - s;
    }
  }
}

class CompressorFx {   // the reference's stereo-linked glue compressor, run causally: the gain follows the level of the last 6 ms
  constructor(p, sr) {
    this.thr = p.threshold_db !== undefined ? p.threshold_db : -18;
    this.ratio = p.ratio !== undefined ? p.ratio : 2;
    this.knee = p.knee_db !== undefined ? p.knee_db : 6;
    this.makeup = p.makeup_db || 0;
    this.hop = Math.max(Math.floor(0.0015 * sr), 8);
    this.atk = Math.exp(-this.hop / ((sr * (p.attack_ms !== undefined ? p.attack_ms : 15)) / 1000));
    this.rel = Math.exp(-this.hop / ((sr * (p.release_ms !== undefined ? p.release_ms : 120)) / 1000));
    this.hist = [0, 0, 0, 0];
    this.acc = 0; this.cnt = 0; this.cur = 0;
    this.gFrom = dbToLin(this.makeup); this.gTo = this.gFrom;
  }
  process(L, R, n) {
    const hop = this.hop;
    for (let i = 0; i < n; i++) {
      const g = this.gFrom + ((this.gTo - this.gFrom) * this.cnt) / hop;
      const xl = L[i], xr = R[i];
      this.acc += xl * xl + xr * xr;
      L[i] = xl * g; R[i] = xr * g;
      if (++this.cnt === hop) {
        this.cnt = 0;
        this.hist.shift(); this.hist.push(this.acc / (hop * 2)); this.acc = 0;
        const ms = (this.hist[0] + this.hist[1] + this.hist[2] + this.hist[3]) / 4;
        const lvl = 20 * Math.log10(Math.max(Math.sqrt(ms), 1e-6));
        const over = lvl - this.thr, knee = this.knee;
        let red;
        if (knee > 0) red = over <= -knee / 2 ? 0 : over >= knee / 2 ? over : ((over + knee / 2) ** 2) / (2 * knee);
        else red = Math.max(over, 0);
        const target = red * (1 - 1 / this.ratio);
        const c = target > this.cur ? this.atk : this.rel;
        this.cur = c * this.cur + (1 - c) * target;
        this.gFrom = this.gTo;
        this.gTo = dbToLin(-this.cur + this.makeup);
      }
    }
  }
}

class TremoloFx {
  constructor(p, sr) {
    this.sr = sr; this.rate = p.rate_hz !== undefined ? p.rate_hz : 4.5;
    this.depth = p.depth !== undefined ? p.depth : 0.4; this.pan = p.pan || 0; this.n = 0;
  }
  process(L, R, n) {
    for (let i = 0; i < n; i++) {
      const lfo = Math.sin((TWO_PI * this.rate * (this.n + i)) / this.sr);
      L[i] *= 1 - this.depth * 0.5 * (1 - lfo);
      R[i] *= 1 - this.depth * 0.5 * (1 - (1 - 2 * this.pan) * lfo);
    }
    this.n += n;
  }
}

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

class TapeFx {   // pitch drift of a worn tape machine: a delay line whose length swings; both ears share it
  constructor(p, sr) {
    this.sr = sr;
    const wowC = p.wow_cents !== undefined ? p.wow_cents : 8, wowHz = p.wow_hz !== undefined ? p.wow_hz : 0.55;
    const flutC = p.flutter_cents !== undefined ? p.flutter_cents : 3, flutHz = p.flutter_hz !== undefined ? p.flutter_hz : 7;
    const driftC = p.drift_cents !== undefined ? p.drift_cents : 4;
    this.mix = p.mix !== undefined ? p.mix : 1;
    const k = Math.log(2) / 1200;
    this.wowHz = wowHz; this.flutHz = flutHz;
    this.aWow = (k * wowC) / (TWO_PI * wowHz);
    this.aFlut = (k * flutC) / (TWO_PI * flutHz);
    this.aDrift = (k * driftC) / (TWO_PI * 0.7);
    this.base = this.aWow + this.aFlut + 3 * this.aDrift + 0.001;
    this.rng = mulberry32(p.seed !== undefined ? p.seed : 11);
    this.lp = new Biquad(biquadCoefs("lp", 0.7, sr, 0, 0.6));
    // the std of the filtered noise, from the filter's own impulse response, so that the drift has the size it is given
    const probe = new Biquad(biquadCoefs("lp", 0.7, sr, 0, 0.6));
    let e = 0, y = probe.run(1);
    for (let i = 0; i < Math.ceil(sr * 30); i++) { e += y * y; y = probe.run(0); }
    this.noiseStd = Math.sqrt(e);
    this.size = 1 << 15; this.mask = this.size - 1;
    this.buf = [new Float32Array(this.size), new Float32Array(this.size)];
    this.n = 0;
  }
  gauss() {
    let u = 0; while (u === 0) u = this.rng();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(TWO_PI * this.rng());
  }
  process(L, R, n) {
    const { sr, mask, mix } = this;
    for (let i = 0; i < n; i++) {
      const idx = this.n + i, t = idx / sr;
      const noise = Math.max(-3, Math.min(3, this.lp.run(this.gauss()) / this.noiseStd));
      const tau = (this.base + this.aWow * Math.sin(TWO_PI * this.wowHz * t) + this.aFlut * Math.sin(TWO_PI * this.flutHz * t + 1.1)
        + this.aDrift * noise) * sr;
      const pos = idx - tau, i0 = Math.floor(pos), f = pos - i0;
      this.buf[0][idx & mask] = L[i]; this.buf[1][idx & mask] = R[i];
      for (let c = 0; c < 2; c++) {
        const w = this.buf[c][i0 & mask] * (1 - f) + this.buf[c][(i0 + 1) & mask] * f;
        const x = c === 0 ? L[i] : R[i];
        (c === 0 ? L : R)[i] = (1 - mix) * x + mix * w;
      }
    }
    this.n += n;
  }
}

function makeFx(def, sr) {
  switch (def.type) {
    case "eq": return new EqFx(def, sr);
    case "saturation": return new SaturationFx(def, sr);
    case "chorus": return new ChorusFx(def, sr);
    case "delay": return new DelayFx(def, sr);
    case "width": return new WidthFx(def, sr);
    case "compressor": return new CompressorFx(def, sr);
    case "tremolo": return new TremoloFx(def, sr);
    case "tape": return new TapeFx(def, sr);
    default: return null;     // reverb runs as a ConvolverNode, the limiter is not ported
  }
}

// The patch's one-pole tone filters (or a stack's gain and filters), then its effect chain.
class Bus {
  constructor(opts, sr) {
    this.gain = opts.gain_db ? dbToLin(opts.gain_db) : 1;
    const pole = (hz) => Math.exp((-TWO_PI * hz) / sr);
    this.hpA = opts.highpass_hz ? pole(opts.highpass_hz) : 0;
    this.lpA = opts.lowpass_hz ? pole(opts.lowpass_hz) : 0;
    this.hpS = [0, 0]; this.lpS = [0, 0];
    this.chain = (opts.fx || []).map((d) => makeFx(d, sr)).filter(Boolean);
  }
  process(L, R, n) {
    const chans = [L, R];
    if (this.gain !== 1) for (let c = 0; c < 2; c++) for (let i = 0; i < n; i++) chans[c][i] *= this.gain;
    if (this.hpA) {   // x minus its one-pole low-pass
      const a = this.hpA;
      for (let c = 0; c < 2; c++) {
        let s = this.hpS[c];
        for (let i = 0; i < n; i++) { const x = chans[c][i]; s = (1 - a) * x + a * s; chans[c][i] = x - s; }
        this.hpS[c] = s;
      }
    }
    if (this.lpA) {
      const a = this.lpA;
      for (let c = 0; c < 2; c++) {
        let s = this.lpS[c];
        for (let i = 0; i < n; i++) { s = (1 - a) * chans[c][i] + a * s; chans[c][i] = s; }
        this.lpS[c] = s;
      }
    }
    for (const fx of this.chain) fx.process(L, R, n);
  }
}

// ------------------------------------------------------------------------------------------------ zones and voices
const MAX_VOICES = 96;

class PatchZones {   // the reference's Patch.pick: which zones sound for a key and a velocity
  constructor(zones, extend) {
    this.zones = zones;
    this.extend = extend;
    this.byKey = new Map();
    for (const z of zones) for (let k = z.lk; k <= z.hk; k++) { if (!this.byKey.has(k)) this.byKey.set(k, []); this.byKey.get(k).push(z); }
    this.counters = new Map();
  }
  pick(key, vel) {
    let cands = this.byKey.get(key);
    if (!cands) {
      if (!this.byKey.size) return [];
      let near = null;
      for (const k of this.byKey.keys()) if (near === null || Math.abs(k - key) < Math.abs(near - key)) near = k;
      if (Math.abs(near - key) > this.extend) return [];
      cands = this.byKey.get(near);
    }
    let hit = cands.filter((z) => z.lv <= vel && vel <= z.hv);
    if (!hit.length) {
      const gap = (z) => (vel < z.lv ? z.lv - vel : vel - z.hv);
      const best = Math.min(...cands.map(gap));
      hit = cands.filter((z) => gap(z) === best);
    }
    const groups = new Map();
    for (const z of hit) {
      const g = `${z.lk},${z.hk},${z.lv},${z.hv}`;
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(z);
    }
    let bestG = null, bestScore = null;
    for (const [g, zs] of groups) {
      const score = [Math.abs(key - zs[0].root), zs[0].hv - zs[0].lv];
      if (bestScore === null || score[0] < bestScore[0] || (score[0] === bestScore[0] && score[1] < bestScore[1])) { bestG = g; bestScore = score; }
    }
    const members = groups.get(bestG);
    const rr = members.filter((z) => z.rr).sort((a, b) => a.rr[0] - b.rr[0]);
    if (rr.length) {
      const idx = (this.counters.get(bestG) || 0) % rr.length;
      this.counters.set(bestG, (this.counters.get(bestG) || 0) + 1);
      return [rr[idx]];
    }
    return members;
  }
}

class VoiceEngine {
  constructor(opts, sr) {
    this.sr = sr;
    this.v = opts.voice;
    this.samples = new Map();
    this.pz = new PatchZones(opts.zones, Math.floor(this.v.extend_semitones !== undefined ? this.v.extend_semitones : 12));
    this.voices = [];
    this.pedal = false;
    this.relN = Math.max(Math.floor((this.v.release_s !== undefined ? this.v.release_s : 0.1) * sr), 1);
    this.tune = 1;                                  // a live fine tune, as a pitch ratio
  }
  // A producer's knob while the sound is held: it reaches the notes played after it (a sounding note keeps the envelope it began with).
  setParam(name, value) {
    if (name === "attack") this.v.attack_s = Math.max(0, value);
    else if (name === "release") { this.v.release_s = Math.max(0.005, value); this.relN = Math.max(Math.floor(this.v.release_s * this.sr), 1); }
    else if (name === "decay") this.v.decay_s = value > 0 ? value : 0;
    else if (name === "tune") this.tune = Math.pow(2, value / 1200);
  }
  addSample(id, srcRate, channels, loops) {
    // one entry per sample id: the audio at the context's rate, and, for each looped zone, the baked loop
    this.samples.set(id, { ch: channels, len: channels[0].length, loops: loops || new Map() });
  }
  bakeLoop(sample, zone) {
    // the reference's bake_loop: [loop_start, loop_end) with its end cross-faded into the audio before the start
    const key = `${zone.loop[0]},${zone.loop[1]},${zone.loop[2]}`;
    let baked = sample.loops.get(key);
    if (baked) return baked;
    const sr = this.sr;
    const ls = Math.floor(zone.loop[0] * sr), le0 = Math.floor(zone.loop[1] * sr), xf0 = Math.floor(zone.loop[2] * sr);
    const le = Math.min(le0, sample.len);
    if (le - ls < 8) { sample.loops.set(key, null); return null; }
    const xf = Math.min(xf0, ls, (le - ls) >> 1);
    const ch = sample.ch.map((x) => {
      const out = new Float32Array(le);
      out.set(x.subarray(0, le));
      for (let i = 0; i < xf; i++) {
        const t = i / xf;
        out[le - xf + i] = x[le - xf + i] * (1 - t) + x[ls - xf + i] * t;
      }
      return out;
    });
    baked = { ch, ls, le, loopLen: le - ls };
    sample.loops.set(key, baked);
    return baked;
  }
  noteOn(key, vel, tag, frame, live) {
    const v = this.v;
    // a mono patch: a later note ends the sounding one. Notes scheduled on the same frame count as one chord (as in the
    // reference); notes played live always cut the last one.
    if (v.mono) this.releaseAll(Math.max(Math.floor((v.mono_release_s !== undefined ? v.mono_release_s : 0.04) * this.sr), 1), (o) => live || o.born < frame);
    const zones = this.pz.pick(key, vel);
    const sr = this.sr;
    for (const z of zones) {
      const smp = this.samples.get(z.s);
      if (!smp) continue;
      const ratio = Math.pow(2, (key - z.root) / 12) * this.tune;
      const start = (z.st || 0) * sr;
      let ch = smp.ch, len = smp.len, loop = null;
      if (z.loop) {
        const b = this.bakeLoop(smp, z);
        if (b) { ch = b.ch; len = b.le; loop = b; }
      }
      const oneshot = !!z.os;
      let avail = Math.floor((len - 4 - start) / ratio);
      if (loop) avail = Infinity;
      if (avail <= 8) continue;
      const curve = -v.dynamic_range_db * Math.pow(1 - vel / 127, v.velocity_curve);
      const db = Math.max(-80, Math.min(40, v.gain_db + (z.g || 0) + curve - (z.rl || 0)));
      const endF = loop ? 0 : Math.min(Math.floor((oneshot ? 0.01 : 0.02) * sr), Math.floor(avail / 4));
      const voice = {
        key, tag, z, born: frame, L: ch[0], R: ch[1] || ch[0], len, loop, ratio, start, gain: dbToLin(db), age: 0, avail, endF,
        attackN: Math.floor(v.attack_s * sr), relN: oneshot ? 1 : this.relN, relIdx: -1, oneshot, pedalHold: false,
        dec: 1, decMul: v.decay_s ? Math.exp(-1 / (sr * v.decay_s)) : 0,
        loopDecay: loop && v.loop_decay_s ? v.loop_decay_s : 0, chokeN: 0, chokeIdx: 0, dead: false,
      };
      if (z.grp !== undefined && z.grp !== null) {   // a later voice of group g cuts the voices that say off_by g
        const fade = Math.max(Math.floor((v.choke_s !== undefined ? v.choke_s : 0.02) * sr), 1);
        for (const o of this.voices) if (o.z.off_by === z.grp && !o.dead && o.chokeN === 0) { o.chokeN = fade; o.chokeIdx = 0; }
      }
      this.voices.push(voice);
    }
    if (this.voices.length > MAX_VOICES) {
      let oldest = 0;
      for (let i = 1; i < this.voices.length; i++) if (this.voices[i].age > this.voices[oldest].age) oldest = i;
      this.voices[oldest].chokeN = 64; this.voices[oldest].chokeIdx = 0;
    }
  }
  startRelease(o, relN) {
    if (o.relIdx >= 0 || o.oneshot) return;
    o.relIdx = 0;
    if (relN) o.relN = relN;
  }
  noteOff(key) {
    for (const o of this.voices) {
      if (o.key !== key || o.relIdx >= 0 || o.oneshot || o.dead) continue;
      if (this.pedal) o.pedalHold = true; else this.startRelease(o);
    }
  }
  releaseAll(relN, which) { for (const o of this.voices) if (!o.dead && (!which || which(o))) this.startRelease(o, relN); }
  setPedal(on) {
    this.pedal = on;
    if (!on) for (const o of this.voices) if (o.pedalHold) { o.pedalHold = false; this.startRelease(o); }
  }
  killAll() { this.voices.length = 0; this.pedal = false; }
  render(L, R, a, b) {
    const sr = this.sr;
    for (const o of this.voices) {
      const { L: sL, R: sR, loop, ratio, start, gain, avail, endF, attackN, decMul, loopDecay } = o;
      const len = o.len, ls = loop ? loop.ls : 0, le = loop ? loop.le : 0, ll = loop ? loop.loopLen : 0;
      for (let i = a; i < b; i++) {
        const k = o.age;
        if (k >= avail) { o.dead = true; break; }
        let e;
        if (o.relIdx >= 0) {
          if (o.relIdx >= o.relN) { o.dead = true; break; }
          e = 0.5 * (1 + Math.cos((Math.PI * o.relIdx) / o.relN));
          o.relIdx++;
        } else e = attackN > 1 && k < attackN ? k / (attackN - 1) : 1;
        if (decMul) { e *= o.dec; o.dec *= decMul; }
        if (o.chokeN) {
          if (o.chokeIdx >= o.chokeN) { o.dead = true; break; }
          e *= 1 - o.chokeIdx / Math.max(o.chokeN - 1, 1);
          o.chokeIdx++;
        }
        const pos = start + k * ratio;
        let p = pos;
        if (loop) {
          if (loopDecay && pos > le) e *= Math.exp(-(pos - le) / sr / loopDecay);
          if (p >= le) p = ls + ((p - ls) % ll);
        } else if (endF) {
          const rem = avail - k;
          if (rem <= endF) e *= endF > 1 ? (rem - 1) / (endF - 1) : 0;
        }
        const i1 = Math.floor(p), f = p - i1;
        let i0 = i1 - 1, i2 = i1 + 1, i3 = i1 + 2, j1 = i1;
        if (loop) {
          if (i2 >= le) i2 = ls + ((i2 - ls) % ll);
          if (i3 >= le) i3 = ls + ((i3 - ls) % ll);
          if (i0 < 0) i0 = 0;
        } else {
          if (i0 < 0) i0 = 0;
          if (j1 > len - 1) j1 = len - 1;
          if (i2 > len - 1) i2 = len - 1;
          if (i3 > len - 1) i3 = len - 1;
        }
        const g = e * gain;
        let p0 = sL[i0], p1 = sL[j1], p2 = sL[i2], p3 = sL[i3];
        L[i] += g * (p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0))));
        if (sR === sL) R[i] += g * (p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0))));
        else {
          p0 = sR[i0]; p1 = sR[j1]; p2 = sR[i2]; p3 = sR[i3];
          R[i] += g * (p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0))));
        }
        o.age++;
      }
    }
    if (this.voices.some((o) => o.dead)) this.voices = this.voices.filter((o) => !o.dead);
  }
}

// ------------------------------------------------------------------------------------------------ processors
class VoicesProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super(options);
    const o = options.processorOptions;
    this.engine = new VoiceEngine(o, sampleRate);
    this.bus = new Bus(o.bus || {}, sampleRate);
    this.events = (o.events || []).slice().sort((x, y) => x.frame - y.frame);
    for (const [id, s] of Object.entries(o.samples || {})) this.engine.addSample(id, s.sr, s.ch);
    this.port.onmessage = (e) => this.message(e.data);
  }
  message(m) {
    if (m.type === "sample") this.engine.addSample(m.id, m.sr, m.ch);
    else if (m.type === "param" && m.frame === undefined) this.engine.setParam(m.name, m.value);
    else if (m.type === "on" || m.type === "off" || m.type === "pedal" || m.type === "kill" || m.type === "param") {
      if (m.frame === undefined) { m.frame = currentFrame; m.live = true; }
      let i = this.events.length;
      while (i > 0 && this.events[i - 1].frame > m.frame) i--;
      this.events.splice(i, 0, m);
    }
  }
  apply(e) {
    if (e.type === "on") this.engine.noteOn(e.key, e.vel, e.tag, e.frame, !!e.live);
    else if (e.type === "off") this.engine.noteOff(e.key);
    else if (e.type === "pedal") this.engine.setPedal(!!e.on);
    else if (e.type === "kill") this.engine.killAll();
    else if (e.type === "param") this.engine.setParam(e.name, e.value);       // a knob turned at a given frame (offline renders)
  }
  process(inputs, outputs) {
    const out = outputs[0];
    const L = out[0], R = out[1] || out[0], n = L.length;
    L.fill(0); if (R !== L) R.fill(0);
    let at = 0;
    while (at < n) {
      while (this.events.length && this.events[0].frame <= currentFrame + at) this.apply(this.events.shift());
      let end = n;
      if (this.events.length && this.events[0].frame < currentFrame + n) end = this.events[0].frame - currentFrame;
      if (end > at) this.engine.render(L, R, at, end);
      at = end;
    }
    this.bus.process(L, R, n);
    return true;
  }
}

class FxProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super(options);
    this.bus = new Bus(options.processorOptions || {}, sampleRate);
  }
  process(inputs, outputs) {
    const inp = inputs[0], out = outputs[0];
    const L = out[0], R = out[1] || out[0], n = L.length;
    if (!inp.length) { L.fill(0); if (R !== L) R.fill(0); return true; }
    L.set(inp[0]); R.set(inp[1] || inp[0]);
    this.bus.process(L, R, n);
    return true;
  }
}

registerProcessor("catchy-voices", VoicesProcessor);
registerProcessor("catchy-fx", FxProcessor);
