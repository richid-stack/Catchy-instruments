/* Catchy Player: the controls a producer reaches for, and the effects rack behind them.
 *
 * Every knob here changes the sound for real. Two kinds:
 *   voice controls (attack, release, decay, tune) go into the sampler, so they shape the notes played after the turn;
 *   rack controls (tone, cutoff, drive, tremolo, vibrato, chorus, delay, reverb, width) are an effects chain after the patch.
 * Which knobs an instrument shows depends on its kind: strings get attack and vibrato, drums get tune and decay, a Rhodes gets tremolo ...
 * Some knobs are shared by many kinds (reverb, delay, tone), some belong to one or two.
 * Everything is off at its default position, so a sound plays as it was built until a knob is turned.
 */
(function (root) {
  "use strict";
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  // ------------------------------------------------------------------------------------------ kinds of sound
  const norm = (s) => String(s || "").toLowerCase();
  const TYPES = ["Keys", "Bass", "Guitar", "Strings", "Winds and horns", "Mallets and bells", "Drums and percussion", "Vocals"];
  const TYPE_WORDS = [
    ["Vocals", /vocal|vox|voice|choir|adlib/], ["Drums and percussion", /drum|perc|conga|shek|agogo/], ["Bass", /808|bass/], ["Guitar", /guitar|banjo|ganjo/], ["Strings", /string|violin|cello|viola|harp/],
    ["Winds and horns", /wind|horn|brass|flute|sax|trumpet|trombone|clarinet/], ["Mallets and bells", /mallet|bell|vibe|marimba|kalimba|steel|xylo|glock/],
    ["Keys", /key|piano|rhodes|organ|wurl|clav/],
  ];
  function typeOf(group, name) {
    for (const text of [norm(group), norm(name)]) for (const [type, re] of TYPE_WORDS) if (re.test(text)) return type;
    return "Other";
  }
  const KIND_OF_TYPE = { "Keys": "keys", "Bass": "bass", "Guitar": "guitar", "Strings": "strings", "Winds and horns": "winds", "Mallets and bells": "mallets", "Drums and percussion": "drums", "Vocals": "vocals", "Other": "keys" };
  function kindOf(group, name) {
    if (/rhodes|wurl|pianet|clav|e[ _-]?piano/.test(norm(group) + " " + norm(name))) return "rhodes";
    return KIND_OF_TYPE[typeOf(group, name)];
  }

  // ------------------------------------------------------------------------------------------ the controls
  // A knob turns a position from 0 to 100; `map` turns the position into the value the sound uses.
  const lin = (lo, hi) => ({ to: (p) => lo + (hi - lo) * p / 100, from: (v) => 100 * (v - lo) / (hi - lo) });
  const exp = (lo, hi) => ({ to: (p) => lo * Math.pow(hi / lo, p / 100), from: (v) => 100 * Math.log(v / lo) / Math.log(hi / lo) });
  const secs = (v) => (v >= 1 ? v.toFixed(2) + " s" : Math.round(v * 1000) + " ms");
  const pct = (v) => Math.round(v * 100) + "%";
  const signed = (v) => (v > 0 ? "+" : "") + Math.round(v * 100);
  const hz = (v) => (v >= 1000 ? (v / 1000).toFixed(1) + "k" : Math.round(v) + " Hz");

  const CONTROLS = {
    // into the sampler
    attack:  { label: "Attack",  voice: "attack",  map: exp(0.003, 2), def: (v) => (v && v.attack_s) || 0, fmt: secs, tip: "How slowly the sound fades in. Longer is softer." },
    release: { label: "Release", voice: "release", map: exp(0.02, 6), def: (v) => (v && v.release_s !== undefined ? v.release_s : 0.1), fmt: secs, tip: "How long the sound rings after you let go of the key." },
    decay:   { label: "Decay",   voice: "decay",   map: exp(0.1, 10), offAtMax: true, def: (v) => (v && v.decay_s) || 0, fmt: (v) => (v > 0 ? secs(v) : "off"), tip: "Shortens the ring of a held note. Turn right for the sound as it was built." },
    tune:    { label: "Tune",    voice: "tune",    map: lin(-100, 100), centered: true, def: () => 0, fmt: (v) => (v > 0 ? "+" : "") + Math.round(v) + " ct", tip: "Fine tuning in cents (a hundredth of a semitone)." },
    // the rack
    tone:    { label: "Tone",    fx: "tone",    map: lin(-1, 1), centered: true, def: () => 0, fmt: signed, tip: "Darker to the left, brighter to the right." },
    cutoff:  { label: "Cutoff",  fx: "cutoff",  map: exp(150, 20000), def: () => 20000, fmt: hz, tip: "A low-pass filter: it closes the top of the sound as you turn it left." },
    drive:   { label: "Drive",   fx: "drive",   map: lin(0, 1), def: () => 0, fmt: pct, tip: "Warm saturation, from a little glow to a lot of grit." },
    trem:    { label: "Tremolo", fx: "trem",    map: lin(0, 1), def: () => 0, fmt: pct, tip: "The volume swells in and out, like a stage Rhodes." },
    trate:   { label: "Rate",    fx: "trate",   map: exp(0.5, 12), def: () => 4.5, fmt: (v) => v.toFixed(1) + " Hz", tip: "How fast the tremolo swells." },
    vib:     { label: "Vibrato", fx: "vib",     map: lin(0, 1), def: () => 0, fmt: pct, tip: "The pitch wavers a little, like a bowed string or a breath." },
    vrate:   { label: "Rate",    fx: "vrate",   map: exp(2, 9), def: () => 5.2, fmt: (v) => v.toFixed(1) + " Hz", tip: "How fast the vibrato wavers." },
    chorus:  { label: "Chorus",  fx: "chorus",  map: lin(0, 1), def: () => 0, fmt: pct, tip: "Two slightly detuned copies: wider and shimmering." },
    delay:   { label: "Delay",   fx: "delay",   map: lin(0, 1), def: () => 0, fmt: pct, tip: "Echoes that bounce from ear to ear." },
    dtime:   { label: "Time",    fx: "dtime",   map: exp(60, 900), def: () => 300, fmt: (v) => Math.round(v) + " ms", tip: "The gap between the echoes." },
    dfb:     { label: "Repeats", fx: "dfb",     map: lin(0, 0.85), def: () => 0.35, fmt: (v) => pct(v / 0.85), tip: "How many echoes you hear." },
    reverb:  { label: "Reverb",  fx: "reverb",  map: lin(0, 1), def: () => 0, fmt: pct, tip: "Space around the sound, added to the room it already has." },
    rsize:   { label: "Size",    fx: "rsize",   map: exp(0.4, 6), def: () => 1.8, fmt: secs, tip: "How long the reverb tail lasts." },
    width:   { label: "Width",   fx: "width",   map: lin(0, 2), centered: true, def: () => 1, fmt: pct, tip: "Narrower to the left (towards mono), wider to the right." },
  };

  // what each kind of instrument shows: groups of knobs, the ones that matter for it first
  const SETS = {
    keys:    [["Envelope", ["attack", "release"]], ["Tone", ["tone", "drive", "tune"]], ["Motion", ["chorus", "trem", "trate"]], ["Space", ["delay", "dtime", "reverb", "rsize"]]],
    rhodes:  [["Envelope", ["attack", "release"]], ["Tone", ["tone", "drive", "tune"]], ["Tremolo", ["trem", "trate", "chorus"]], ["Space", ["delay", "dtime", "reverb", "rsize"]]],
    bass:    [["Envelope", ["attack", "decay", "release"]], ["Tone", ["tune", "drive", "cutoff", "tone"]], ["Space", ["width", "reverb", "rsize"]]],
    guitar:  [["Envelope", ["attack", "release"]], ["Tone", ["tone", "drive"]], ["Motion", ["chorus", "vib", "vrate"]], ["Space", ["delay", "dtime", "dfb", "reverb", "rsize"]]],
    strings: [["Envelope", ["attack", "release"]], ["Tone", ["tone", "cutoff"]], ["Motion", ["vib", "vrate", "chorus", "width"]], ["Space", ["delay", "reverb", "rsize"]]],
    winds:   [["Envelope", ["attack", "release"]], ["Tone", ["tone", "cutoff", "drive"]], ["Motion", ["vib", "vrate"]], ["Space", ["delay", "dtime", "reverb", "rsize"]]],
    mallets: [["Envelope", ["decay", "release"]], ["Tone", ["tone", "tune", "drive"]], ["Motion", ["chorus", "trem", "trate"]], ["Space", ["delay", "dtime", "dfb", "reverb", "rsize"]]],
    // vocals play to their end, so there is no release; a short decay fades a long hook out, Tremolo chops it into a stutter
    vocals:  [["Envelope", ["attack", "decay"]], ["Tone", ["tone", "cutoff", "drive", "tune"]], ["Motion", ["chorus", "trem", "trate"]], ["Space", ["delay", "dtime", "reverb", "rsize"]]],
    drums:   [["Envelope", ["attack", "decay", "release"]], ["Tone", ["tune", "tone", "drive", "cutoff"]], ["Space", ["reverb", "rsize", "delay", "width"]]],
  };
  const setFor = (kind) => SETS[kind] || SETS.keys;

  const valueOf = (c, pos) => (c.offAtMax && pos >= 99.5 ? 0 : c.map.to(pos));
  const defaultPos = (c, voice) => {
    const d = c.def(voice);
    return c.offAtMax && !d ? 100 : clamp(c.map.from(Math.max(d, c.map.to(0))), 0, 100);
  };

  // ------------------------------------------------------------------------------------------ a reverb tail made on the spot
  // Noise that dies away, darker as it goes (high frequencies fade first); a few early reflections at the start.
  function makeIR(ctx, decay) {
    const sr = ctx.sampleRate, len = Math.floor(sr * clamp(decay * 1.15, 0.3, 7));
    const buf = ctx.createBuffer(2, len, sr);
    let seed = 1234567;
    const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296 * 2 - 1; };
    for (let c = 0; c < 2; c++) {
      const d = buf.getChannelData(c);
      let lp = 0;
      for (let i = 0; i < len; i++) {
        const t = i / sr;
        const env = Math.exp(-6.9 * t / decay);                              // 60 dB down after `decay` seconds
        const a = 0.12 + 0.85 * Math.min(1, t / (decay * 0.9));              // the filter closes as the tail goes on
        lp = a * lp + (1 - a) * rnd();
        d[i] = lp * env * (t < 0.008 ? t / 0.008 : 1);
      }
      for (const [ms, g] of [[11, 0.5], [19, 0.38], [29, 0.3], [43, 0.2]]) d[Math.floor(sr * (ms + c * 3) / 1000)] += g * (c ? -1 : 1);
    }
    return buf;
  }

  // ------------------------------------------------------------------------------------------ the rack
  class Rack {
    constructor(ctx) {
      const c = this.ctx = ctx;
      const g = (v) => { const n = c.createGain(); n.gain.value = v === undefined ? 1 : v; return n; };
      const mono = (n) => { n.channelCount = 1; n.channelCountMode = "explicit"; return n; };
      const osc = (f) => { const o = c.createOscillator(); o.frequency.value = f; o.start(); return o; };
      this.input = g(); this.output = g();
      this.input.channelCount = 2; this.input.channelCountMode = "explicit";

      // vibrato: a short delay whose length wavers, fully wet when it is on
      this.vDry = g(1); this.vWet = g(0);
      this.vDelay = c.createDelay(0.05); this.vDelay.delayTime.value = 0.008;
      this.vLfo = osc(5.2); this.vDepth = g(0); this.vLfo.connect(this.vDepth); this.vDepth.connect(this.vDelay.delayTime);
      const vSum = g();
      this.input.connect(this.vDry); this.vDry.connect(vSum); this.input.connect(this.vDelay); this.vDelay.connect(this.vWet); this.vWet.connect(vSum);

      // tone: a tilt (low shelf one way, high shelf the other), then the low-pass
      this.lo = c.createBiquadFilter(); this.lo.type = "lowshelf"; this.lo.frequency.value = 220;
      this.hi = c.createBiquadFilter(); this.hi.type = "highshelf"; this.hi.frequency.value = 3200;
      this.lp = c.createBiquadFilter(); this.lp.type = "lowpass"; this.lp.frequency.value = 20000; this.lp.Q.value = 0.7;
      vSum.connect(this.lo); this.lo.connect(this.hi); this.hi.connect(this.lp);

      // drive: dry and saturated, mixed
      this.dDry = g(1); this.dPre = g(1); this.shaper = c.createWaveShaper(); this.shaper.oversample = "2x"; this.dWet = g(0);
      this.dMake = g(1);
      const dSum = g();
      this.lp.connect(this.dDry); this.dDry.connect(dSum);
      this.lp.connect(this.dPre); this.dPre.connect(this.shaper); this.shaper.connect(this.dWet); this.dWet.connect(dSum);
      dSum.connect(this.dMake);

      // tremolo: the volume follows a slow wave
      this.tGain = g(1); this.tLfo = osc(4.5); this.tDepth = g(0); this.tLfo.connect(this.tDepth); this.tDepth.connect(this.tGain.gain);
      this.dMake.connect(this.tGain);

      // chorus: two detuned copies, one on each side
      const cSum = g(); this.cDry = g(1); this.cWet = g(0);
      this.tGain.connect(this.cDry); this.cDry.connect(cSum);
      [[0.55, 0.018, -0.7], [0.78, 0.024, 0.7]].forEach(([rate, base, pan]) => {
        const d = c.createDelay(0.06); d.delayTime.value = base;
        const l = osc(rate), depth = g(0.004); l.connect(depth); depth.connect(d.delayTime);
        const p = c.createStereoPanner(); p.pan.value = pan;
        this.tGain.connect(mono(g())).connect(d); d.connect(p); p.connect(this.cWet);
      });
      this.cWet.connect(cSum);

      // delay: echoes that bounce left and right, each darker
      const eSum = g(); this.eWet = g(0); this.fb = 0.35;
      cSum.connect(eSum);
      const dIn = mono(g()); cSum.connect(dIn);
      this.dL = c.createDelay(2); this.dR = c.createDelay(2); this.dL.delayTime.value = this.dR.delayTime.value = 0.3;
      const f1 = g(0.35), f2 = g(0.35); this.f1 = f1; this.f2 = f2;
      const dampA = c.createBiquadFilter(), dampB = c.createBiquadFilter();
      for (const f of [dampA, dampB]) { f.type = "lowpass"; f.frequency.value = 3600; }
      dIn.connect(this.dL); this.dL.connect(dampA); dampA.connect(f1); f1.connect(this.dR); this.dR.connect(dampB); dampB.connect(f2); f2.connect(this.dL);
      const merge = c.createChannelMerger(2); this.dL.connect(merge, 0, 0); this.dR.connect(merge, 0, 1);
      merge.connect(this.eWet); this.eWet.connect(eSum);

      // reverb: a convolver with a tail of its own
      const rSum = g(); this.rDry = g(1); this.rWet = g(0);
      this.conv = c.createConvolver(); this.conv.buffer = makeIR(c, 1.8); this.irDecay = 1.8;
      eSum.connect(this.rDry); this.rDry.connect(rSum); eSum.connect(this.conv); this.conv.connect(this.rWet); this.rWet.connect(rSum);

      // width: mid and side
      const split = c.createChannelSplitter(2), merge2 = c.createChannelMerger(2);
      rSum.connect(split);
      const mid = g(), side = g();
      const gm1 = g(0.5), gm2 = g(0.5), gs1 = g(0.5), gs2 = g(-0.5);
      split.connect(gm1, 0); split.connect(gm2, 1); split.connect(gs1, 0); split.connect(gs2, 1);
      gm1.connect(mid); gm2.connect(mid); gs1.connect(side); gs2.connect(side);
      this.sideL = g(1); this.sideR = g(-1);
      mid.connect(merge2, 0, 0); mid.connect(merge2, 0, 1);
      side.connect(this.sideL); side.connect(this.sideR); this.sideL.connect(merge2, 0, 0); this.sideR.connect(merge2, 0, 1);
      merge2.connect(this.output);

      this.vals = {};
      this.irTimer = 0;
      this.vibe = { depth: 0, rate: 5.2 };
      this.set("drive", 0);
    }
    _t(param, v) { param.setTargetAtTime(v, this.ctx.currentTime, 0.02); }
    _vibrato() {
      const on = this.vibe.depth > 0.001;
      const cents = this.vibe.depth * 38, f = this.vibe.rate;
      this._t(this.vDepth.gain, on ? (Math.pow(2, cents / 1200) - 1) / (2 * Math.PI * f) : 0);   // the wobble in seconds that gives that many cents
      this._t(this.vWet.gain, on ? 1 : 0); this._t(this.vDry.gain, on ? 0 : 1);
      this._t(this.vLfo.frequency, f);
    }
    /** Set one rack control by its fx name, in the units of CONTROLS. */
    set(name, v) {
      this.vals[name] = v;
      switch (name) {
        case "tone": this._t(this.hi.gain, 7 * v); this._t(this.lo.gain, -4 * v); break;
        case "cutoff": this._t(this.lp.frequency, v); break;
        case "drive": {
          const k = 1 + 9 * v * v;
          const curve = new Float32Array(1024);
          for (let i = 0; i < curve.length; i++) { const x = i / 512 - 1; curve[i] = Math.tanh(k * x) / Math.tanh(k); }
          this.shaper.curve = curve;
          // the saturated copy is brought back to the loudness of the plain sound (measured on a typical sample level), so Drive adds grit and not volume
          let rin = 0, rout = 0;
          for (let i = 0; i < 256; i++) { const x = 0.3 * Math.sin(2 * Math.PI * i / 256); rin += x * x; const y = Math.tanh(k * x) / Math.tanh(k); rout += y * y; }
          const make = Math.sqrt(rin / rout);
          this._t(this.dWet.gain, v * make); this._t(this.dDry.gain, 1 - v); this._t(this.dMake.gain, 1);
          break;
        }
        case "trem": this._t(this.tDepth.gain, v * 0.5); this._t(this.tGain.gain, 1 - v * 0.5); break;
        case "trate": this._t(this.tLfo.frequency, v); break;
        case "vib": this.vibe.depth = v; this._vibrato(); break;
        case "vrate": this.vibe.rate = v; this._vibrato(); break;
        case "chorus": this._t(this.cWet.gain, v * 0.8); this._t(this.cDry.gain, 1 - v * 0.25); break;
        case "delay": this._t(this.eWet.gain, v * 0.8); break;
        case "dtime": this._t(this.dL.delayTime, v / 1000); this._t(this.dR.delayTime, v / 1000); break;
        case "dfb": this._t(this.f1.gain, v); this._t(this.f2.gain, v); break;
        case "reverb": this._t(this.rWet.gain, v * 1.1); this._t(this.rDry.gain, 1 - v * 0.2); break;
        case "rsize": {                                                    // a new tail is made when the knob rests, not at every step of the turn
          clearTimeout(this.irTimer);
          if (Math.abs(v - this.irDecay) < 0.01) break;
          this.irTimer = setTimeout(() => { if (this.conv) { this.irDecay = v; this.conv.buffer = makeIR(this.ctx, v); } }, 160);
          break;
        }
        case "width": this._t(this.sideL.gain, v); this._t(this.sideR.gain, -v); break;
        default: break;
      }
    }
    /** Back to the plain sound. */
    reset() { for (const c of Object.values(CONTROLS)) if (c.fx) this.set(c.fx, c.def()); }
    dispose() { clearTimeout(this.irTimer); try { this.vLfo.stop(); this.tLfo.stop(); } catch (e) { /* stopped */ } this.input.disconnect(); this.output.disconnect(); }
  }

  root.CatchyFx = { Rack, CONTROLS, SETS, setFor, kindOf, typeOf, TYPES, valueOf, defaultPos, makeIR };
})(window);
