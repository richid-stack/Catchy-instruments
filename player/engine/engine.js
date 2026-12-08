/* Catchy Instruments player: the main-thread side of the sampler engine.
 *
 * Loads an instrument pack (a manifest of patches plus the sample files it points at), decodes the samples, hands them to
 * the AudioWorklet in worklet.js and wires each patch's graph:
 *
 *   voices (worklet: voices, tone filters, effects up to the reverb) -> reverb (ConvolverNode) -> effects after the reverb
 *   (worklet) -> output level
 *
 * A stack patch (bass finger + sub, the horn section) plays the same notes through several other patches, each transposed and
 * gained, into one bus with its own filters and effects.
 *
 * A classic script (not a module) so the player also works when index.html is opened straight from a folder.
 */
(function (root) {
  "use strict";

  const dbToLin = (db) => Math.pow(10, db / 20);

  function splitFx(fx) {
    const list = fx || [];
    const i = list.findIndex((f) => f.type === "reverb");
    if (i < 0) return { pre: list, reverb: null, post: [] };
    return { pre: list.slice(0, i), reverb: list[i], post: list.slice(i + 1).filter((f) => f.type !== "reverb") };
  }

  // what a live voice control is set to when the patch is left as it was built
  function voiceDefault(v, name) {
    v = v || {};
    if (name === "attack") return v.attack_s || 0;
    if (name === "release") return v.release_s !== undefined ? v.release_s : 0.1;
    if (name === "decay") return v.decay_s || 0;
    return 0;
  }

  class Engine {
    /** ctx: an AudioContext or OfflineAudioContext. */
    constructor(ctx) {
      this.ctx = ctx;
      this.limiter = null;
    }

    async init(workletSource) {
      const src = workletSource || root.CATCHY_WORKLET_SRC;
      if (!src) throw new Error("worklet source missing");
      // A blob: address works from a server; a page opened from a folder has no origin, and Chrome then refuses a blob for a
      // worklet, so the same code goes in as a data: address.
      const blob = URL.createObjectURL(new Blob([src], { type: "text/javascript" }));
      try {
        await this.ctx.audioWorklet.addModule(blob);
      } catch (err) {
        const bytes = new TextEncoder().encode(src);
        let bin = "";
        for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
        await this.ctx.audioWorklet.addModule("data:text/javascript;base64," + btoa(bin));
      } finally {
        URL.revokeObjectURL(blob);
      }
    }

    /** The master bus of a live player: a level control and a safety limiter in front of the speakers. */
    createMaster() {
      const ctx = this.ctx;
      const gain = ctx.createGain();
      const limiter = ctx.createDynamicsCompressor();
      limiter.threshold.value = -3; limiter.knee.value = 0; limiter.ratio.value = 20;
      limiter.attack.value = 0.002; limiter.release.value = 0.15;
      gain.connect(limiter); limiter.connect(ctx.destination);
      this.master = gain;
      return gain;
    }

    /**
     * Load an instrument pack.
     * manifest: the parsed instrument.json; read(path) -> Promise<ArrayBuffer> for a file of the pack (paths are relative to
     * the manifest, with `dir` in front when given).
     */
    loadInstrument(manifest, read, dir) {
      return new Instrument(this, manifest, read, dir || "");
    }
  }

  class Instrument {
    constructor(engine, manifest, read, dir) {
      this.engine = engine;
      this.manifest = manifest;
      this.name = manifest.name || "";
      this.read = (p) => read(dir + p);
      this.patches = new Map();
      for (const p of manifest.patches) this.patches.set(p.id, p);
    }

    /** A playable instance of a patch. Pass { events } (offline rendering) to schedule notes by frame instead of live. */
    async createPatch(patchId, opts) {
      opts = opts || {};
      const def = this.patches.get(patchId);
      if (!def) throw new Error("no patch " + patchId);
      const ctx = this.engine.ctx;
      const { pre, reverb, post } = splitFx(def.fx);
      let head, play;
      const subs = [];
      if (def.stack && def.stack.length) {
        const sum = ctx.createGain();
        const layers = [];
        for (const layer of def.stack) {
          const inst = await this.createPatch(layer.patch, { onProgress: opts.onProgress, events: layerEvents(opts.events, layer.transpose || 0) });
          const g = ctx.createGain();
          g.gain.value = dbToLin(layer.gain_db || 0);
          inst.output.connect(g); g.connect(sum);
          layers.push({ inst, shift: layer.transpose || 0 });
          subs.push(inst);
        }
        head = new AudioWorkletNode(ctx, "catchy-fx", {
          numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [2], channelCount: 2, channelCountMode: "explicit",
          processorOptions: { gain_db: def.voice.gain_db || 0, highpass_hz: def.voice.highpass_hz, lowpass_hz: def.voice.lowpass_hz, fx: pre },
        });
        sum.connect(head);
        play = {
          on: (key, vel) => { for (const l of layers) if (key + l.shift >= 0 && key + l.shift <= 127) l.inst.noteOn(key + l.shift, vel); },
          off: (key) => { for (const l of layers) l.inst.noteOff(key + l.shift); },
          pedal: (on) => layers.forEach((l) => l.inst.pedal(on)),
          kill: () => layers.forEach((l) => l.inst.allOff()),
          param: (name, value) => layers.forEach((l) => l.inst.setParam(name, value)),
        };
      } else {
        const options = { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2],
          processorOptions: { voice: def.voice, zones: def.zones, bus: { fx: pre, highpass_hz: def.voice.highpass_hz, lowpass_hz: def.voice.lowpass_hz } } };
        const samples = await this.decodeZones(def.zones, opts.onProgress);
        if (opts.events) {
          options.processorOptions.samples = samples;
          options.processorOptions.events = opts.events;
        }
        head = new AudioWorkletNode(ctx, "catchy-voices", options);
        if (!opts.events) {
          for (const [id, s] of Object.entries(samples)) head.port.postMessage({ type: "sample", id, sr: s.sr, ch: s.ch }, s.ch.map((c) => c.buffer));
        }
        play = {
          on: (key, vel, frame) => head.port.postMessage({ type: "on", key, vel, frame }),
          off: (key, frame) => head.port.postMessage({ type: "off", key, frame }),
          pedal: (on, frame) => head.port.postMessage({ type: "pedal", on, frame }),
          kill: () => head.port.postMessage({ type: "kill" }),
          param: (name, value) => head.port.postMessage({ type: "param", name, value: value === null ? voiceDefault(def.voice, name) : value }),
        };
      }
      let tail = head;
      const nodes = [head];
      if (reverb) {
        if (!def.reverb_ir) throw new Error(`patch ${patchId} has a reverb but the pack has no impulse response for it`);
        const ir = await ctx.decodeAudioData(await this.read(def.reverb_ir));
        const mono = ctx.createGain();
        mono.channelCount = 1; mono.channelCountMode = "explicit"; mono.channelInterpretation = "speakers";
        const conv = ctx.createConvolver();
        conv.normalize = false;
        conv.buffer = ir;
        const wet = ctx.createGain();
        wet.gain.value = reverb.mix !== undefined ? reverb.mix : 0.5;
        const sum = ctx.createGain();
        head.connect(sum); head.connect(mono); mono.connect(conv); conv.connect(wet); wet.connect(sum);
        tail = sum;
        nodes.push(mono, conv, wet, sum);
      }
      if (post.length) {
        const fxn = new AudioWorkletNode(ctx, "catchy-fx", {
          numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [2], channelCount: 2, channelCountMode: "explicit",
          processorOptions: { fx: post },
        });
        tail.connect(fxn);
        tail = fxn; nodes.push(fxn);
      }
      const out = ctx.createGain();
      out.gain.value = dbToLin(def.output_db || 0);
      tail.connect(out);
      return {
        id: patchId, name: def.name, output: out, def,
        noteOn: (key, vel, frame) => play.on(key, vel, frame),
        noteOff: (key, frame) => play.off(key, frame),
        pedal: (on, frame) => play.pedal(on, frame),
        allOff: () => play.kill(),
        /** A live voice control: "attack", "release" and "decay" in seconds, "tune" in cents; null puts the control back to how the patch was built. */
        setParam: (name, value) => play.param(name, value),
        dispose: () => { play.kill(); out.disconnect(); nodes.forEach((n) => n.disconnect()); subs.forEach((s) => s.dispose()); },
      };
    }

    /** Decode every sample file the zones use: { path: { sr, ch: [Float32Array, ...] } } at the context's rate. */
    async decodeZones(zones, onProgress) {
      const paths = [...new Set(zones.map((z) => z.s))];
      const out = {};
      let next = 0, done = 0;
      const ctx = this.engine.ctx;
      const worker = async () => {
        while (next < paths.length) {
          const path = paths[next++];
          const buf = await ctx.decodeAudioData(await this.read(path));
          const ch = [];
          for (let c = 0; c < Math.min(buf.numberOfChannels, 2); c++) ch.push(buf.getChannelData(c).slice());
          out[path] = { sr: buf.sampleRate, ch };
          if (onProgress) onProgress(++done, paths.length);
        }
      };
      await Promise.all(Array.from({ length: Math.min(6, paths.length) }, worker));
      return out;
    }
  }

  function layerEvents(events, shift) {
    if (!events) return undefined;
    return events.filter((e) => e.type !== "on" && e.type !== "off" || (e.key + shift >= 0 && e.key + shift <= 127))
      .map((e) => (e.key === undefined ? e : Object.assign({}, e, { key: e.key + shift })));
  }

  /** Render events through one patch offline (tests and previews). events: [{ type: "on"|"off", key, vel, frame }]. */
  async function renderOffline(manifest, read, patchId, events, seconds, sampleRate) {
    const frames = Math.ceil(seconds * sampleRate);
    const ctx = new OfflineAudioContext(2, frames, sampleRate);
    const engine = new Engine(ctx);
    await engine.init();
    const inst = engine.loadInstrument(manifest, read);
    const patch = await inst.createPatch(patchId, { events });
    patch.output.connect(ctx.destination);
    const buf = await ctx.startRendering();
    return [buf.getChannelData(0), buf.getChannelData(1)];
  }

  root.Catchy = { Engine, Instrument, renderOffline, splitFx, dbToLin };
})(typeof window !== "undefined" ? window : globalThis);
