/* Catchy Player: the pictures. Instrument photos, the live waveform and spectrum, song waveforms and the rotary knobs.
 * Nothing here makes sound; it only draws what the engine's analyser and the decoded audio really contain.
 */
(function (root) {
  "use strict";

  // ------------------------------------------------------------------------------------------ which photo goes with which sound
  // The first rule that matches the sound's set, patch id, name and group wins, so the specific words come first.
  const RULES = [
    [/wurl/i, "wurlitzer"], [/pianet/i, "pianet"], [/clav/i, "clavinet"], [/organ|hammond|b3/i, "organ"],
    [/rhodes|electric[ _-]?grand|e[ _-]?piano|vinyl[ _-]?keys|bell[ _-]?keys|pump[ _-]?keys/i, "rhodes"],
    [/felt[ _-]?grand|\bgrand\b|dream[ _-]?piano|lofi|bounce/i, "grand-piano"],
    [/upright[ _-]?piano|dark[ _-]?piano|\bfelt\b/i, "upright-piano"], [/upright/i, "double-bass"], [/piano/i, "upright-piano"],
    [/vibe/i, "vibraphone"], [/marimba|highlife|xylo/i, "marimba"], [/steel|sun[ _-]?pan|\bpan\b/i, "steelpan"],
    [/bell|glock|chime|celesta/i, "bells"], [/kalimba|mbira/i, "kalimba"], [/log[ _-]?drum|logdrum/i, "log-drum"],
    [/flute|clarinet|winds?\b|cloud|ghost/i, "flute"], [/sax/i, "saxophone"], [/trombone/i, "trombone"], [/trumpet|horn|brass|section/i, "trumpet"],
    [/harp/i, "harp"], [/cello/i, "cello"], [/double[ _-]?bass|upright[ _-]?bass|strings?:? ?basses|\bbasses\b/i, "double-bass"],
    [/violin|viola|strings?|pad|ensemble|pizz|stac|trem/i, "violin"],
    [/ganjo|banjo|acoustic/i, "acoustic-guitar"], [/archtop|jazz/i, "archtop"], [/nylon|classical/i, "nylon-guitar"],
    [/electric[ _-]?guitar|\bclean\b|chop/i, "electric-guitar"], [/guitar|\bmic\b/i, "nylon-guitar"],
    [/bass|sub|808/i, "bass-guitar"], [/drum[ _-]?machine|909|tr-?808|trap|drill/i, "drum-machine"],
    [/conga/i, "conga"], [/talking/i, "talking-drum"], [/djembe/i, "djembe"], [/shek|shaker/i, "shekere"], [/agogo|cowbell/i, "agogo"],
    [/drum|kit|live|kick|snare|hat|perc/i, "drum-kit"], [/synth|lead|arp/i, "synth"],
  ];
  // slots that have no photo of their own borrow one
  const BORROW = { conga: "djembe", "talking-drum": "djembe", clavinet: "rhodes", pianet: "rhodes" };
  // a genre's picture for songs and for sets that name no instrument
  const GENRE_SLOT = { afrobeat: "nylon-guitar", amapiano: "log-drum", "r&b": "rhodes", rnb: "rhodes", trap: "drum-machine", drill: "drum-machine", shared: "violin" };

  const SONG_POOL = {
    afrobeat: ["nylon-guitar", "agogo", "shekere", "marimba", "kalimba", "djembe"], amapiano: ["log-drum", "synth", "drum-machine", "steelpan"],
    "r&b": ["rhodes", "wurlitzer", "vibraphone", "grand-piano", "electric-guitar"], rnb: ["rhodes", "wurlitzer", "vibraphone", "grand-piano"],
    trap: ["drum-machine", "synth", "bass-guitar"], drill: ["drum-machine", "bass-guitar", "synth"], shared: ["studio", "violin", "harp"],
  };
  function slotFor(text) {
    for (const [re, slot] of RULES) if (re.test(text || "")) return slot;
    return null;
  }

  class Photos {
    constructor() { this.credits = {}; this.ready = this.load(); }
    async load() {
      try {
        const r = await fetch("photos/credits.json", { cache: "no-store" });
        if (r.ok) this.credits = await r.json();
      } catch (e) { /* no photos next to this page: the screens draw colour instead */ }
    }
    has() { return Object.keys(this.credits).length > 0; }
    resolve(slot) {
      if (slot && this.credits[slot]) return slot;
      if (slot && BORROW[slot] && this.credits[BORROW[slot]]) return BORROW[slot];
      return this.credits.studio ? "studio" : null;
    }
    url(slot) { const s = this.resolve(slot); return s ? "photos/" + s + ".jpg" : null; }
    credit(slot) { const s = this.resolve(slot); return s ? this.credits[s] : null; }
    forSound(...parts) { return slotFor(parts.filter(Boolean).join(" ")) || null; }
    forGenre(g) { return GENRE_SLOT[String(g || "").toLowerCase().replace(/\s/g, "")] || null; }
    // a song keeps the same picture every time: the genre's pool, picked by the song's id
    forSong(id, genre) {
      const pool = SONG_POOL[String(genre || "").toLowerCase().replace(/\s/g, "")];
      if (!pool) return this.forGenre(genre);
      let n = 0; for (const ch of String(id)) n = (n * 31 + ch.charCodeAt(0)) >>> 0;
      return pool[n % pool.length];
    }
  }

  // The picture under a card or a hero: two layers that cross-fade, so changing sound does not flash.
  // `instant` skips the fade: cards that are drawn again on every keystroke of a search must not flicker.
  function setPhoto(box, url, slotName, instant) {
    if (box.dataset.photo === (url || "")) return;
    box.dataset.photo = url || "";
    const old = box.querySelector(".ph.show");
    const layer = document.createElement("div");
    layer.className = "ph";
    if (url) layer.style.backgroundImage = `url("${url}")`;
    else layer.classList.add("plain");
    layer.dataset.slot = slotName || "";
    if (instant) { layer.style.transition = "none"; layer.classList.add("show"); box.prepend(layer); if (old) old.remove(); return; }
    box.prepend(layer);
    void layer.offsetWidth;
    layer.classList.add("show");
    if (old) { old.classList.remove("show"); setTimeout(() => old.remove(), 700); }
  }

  // ------------------------------------------------------------------------------------------ canvas helpers
  function fit(canvas) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(canvas.clientWidth * dpr)), h = Math.max(1, Math.round(canvas.clientHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    return { w, h, dpr };
  }
  function watchSize(canvas, redraw) {
    if (typeof ResizeObserver === "undefined") return;
    new ResizeObserver(() => redraw()).observe(canvas);
  }

  // ------------------------------------------------------------------------------------------ the live scope: spectrum and waveform
  class Scope {
    constructor(canvas, analyser) {
      this.c = canvas; this.an = analyser;
      this.time = new Float32Array(analyser.fftSize);
      this.freq = new Uint8Array(analyser.frequencyBinCount);
      this.bands = new Float32Array(72); this.peaks = new Float32Array(72);
      this.level = 0;
      const sr = analyser.context.sampleRate, bins = analyser.frequencyBinCount;
      this.edges = [];
      const lo = 38, hi = Math.min(14000, sr / 2 - 1);
      for (let i = 0; i <= this.bands.length; i++) this.edges.push(Math.min(bins - 1, Math.round(lo * Math.pow(hi / lo, i / this.bands.length) / (sr / 2) * bins)));
      watchSize(canvas, () => this.draw());
    }
    draw() {
      const { w, h, dpr } = fit(this.c);
      const g = this.c.getContext("2d");
      g.clearRect(0, 0, w, h);
      this.an.getByteFrequencyData(this.freq);
      this.an.getFloatTimeDomainData(this.time);
      let rms = 0;
      for (let i = 0; i < this.time.length; i++) rms += this.time[i] * this.time[i];
      this.level = Math.sqrt(rms / this.time.length);

      // spectrum: bars from the bottom, a small cap that falls slowly
      const n = this.bands.length, gap = 2 * dpr, bw = (w - gap * (n - 1)) / n;
      const grad = g.createLinearGradient(0, h, 0, h * 0.25);
      grad.addColorStop(0, "rgba(226,115,150,0.0)"); grad.addColorStop(0.25, "rgba(226,115,150,0.55)"); grad.addColorStop(1, "rgba(232,163,61,0.95)");
      for (let i = 0; i < n; i++) {
        let m = 0;
        for (let k = this.edges[i]; k <= Math.max(this.edges[i], this.edges[i + 1] - 1); k++) m = Math.max(m, this.freq[k]);
        const v = Math.pow(m / 255, 1.6);
        this.bands[i] = Math.max(v, this.bands[i] * 0.86);
        this.peaks[i] = Math.max(this.bands[i], this.peaks[i] - 0.006);
        const bh = this.bands[i] * h * 0.62;
        const x = i * (bw + gap);
        g.fillStyle = grad;
        if (bh > 1) g.fillRect(x, h - bh, bw, bh);
        if (this.peaks[i] > 0.02) { g.fillStyle = "rgba(255,238,220,0.75)"; g.fillRect(x, h - this.peaks[i] * h * 0.62 - 3 * dpr, bw, 2 * dpr); }
      }

      // waveform: one line through the middle of the picture; flat when nothing plays
      const mid = h * 0.42, amp = h * 0.34;
      g.lineWidth = 2 * dpr; g.lineJoin = "round"; g.lineCap = "round";
      const live = Math.min(1, 0.16 + this.level * 28);            // a faint line at rest, bright while it sounds
      g.shadowColor = "rgba(242,143,176,0.9)"; g.shadowBlur = 14 * dpr * live;
      g.strokeStyle = `rgba(255,244,236,${(0.95 * live).toFixed(3)})`;
      g.beginPath();
      const step = Math.max(1, Math.floor(this.time.length / (w / (2 * dpr))));
      for (let i = 0, x = 0; i < this.time.length; i += step, x += 1) {
        const px = (i / this.time.length) * w, py = mid - Math.max(-1, Math.min(1, this.time[i] * 2.4)) * amp;
        if (i === 0) g.moveTo(px, py); else g.lineTo(px, py);
      }
      g.stroke();
      g.shadowBlur = 0;
      return this.level;
    }
  }

  // ------------------------------------------------------------------------------------------ waveforms of a decoded file
  function peaksOf(buffer, bins) {
    const out = new Float32Array(bins * 2);
    const chans = [];
    for (let c = 0; c < buffer.numberOfChannels; c++) chans.push(buffer.getChannelData(c));
    const n = buffer.length, step = n / bins;
    for (let b = 0; b < bins; b++) {
      const s = Math.floor(b * step), e = Math.min(n, Math.floor((b + 1) * step));
      const stride = Math.max(1, Math.floor((e - s) / 48));
      let mn = 0, mx = 0;
      for (const d of chans) for (let i = s; i < e; i += stride) { const v = d[i]; if (v < mn) mn = v; if (v > mx) mx = v; }
      out[b * 2] = mn; out[b * 2 + 1] = mx;
    }
    return out;
  }

  // Bars that mirror around the middle. `fill` is a colour or a function (ctx, w, h) giving a gradient.
  function drawPeaks(canvas, peaks, fill, opts) {
    opts = opts || {};
    const { w, h, dpr } = fit(canvas);
    const g = canvas.getContext("2d");
    g.clearRect(0, 0, w, h);
    const barW = (opts.barWidth || 3) * dpr, gap = (opts.gap === undefined ? 1.5 : opts.gap) * dpr;
    const cols = Math.max(1, Math.floor(w / (barW + gap)));
    const bins = peaks.length / 2, mid = h / 2;
    g.fillStyle = typeof fill === "function" ? fill(g, w, h) : fill;
    const gain = opts.gain || 1;
    for (let c = 0; c < cols; c++) {
      const a = Math.floor(c / cols * bins), b = Math.max(a + 1, Math.floor((c + 1) / cols * bins));
      let mn = 0, mx = 0;
      for (let i = a; i < b && i < bins; i++) { if (peaks[i * 2] < mn) mn = peaks[i * 2]; if (peaks[i * 2 + 1] > mx) mx = peaks[i * 2 + 1]; }
      const amp = Math.min(1, Math.max(-mn, mx) * gain);
      const bh = Math.max(2 * dpr, amp * h * 0.94);
      const x = c * (barW + gap), y = mid - bh / 2, r = Math.min(barW / 2, bh / 2);
      g.beginPath();
      if (g.roundRect) g.roundRect(x, y, barW, bh, r); else g.rect(x, y, barW, bh);
      g.fill();
    }
  }

  // ------------------------------------------------------------------------------------------ rotary knob on top of a range input
  // The input stays the truth (the rest of the app reads it); the knob draws it and turns it.
  const KA0 = 135, KA1 = 405;                      // the arc runs from 7:30 to 4:30 o'clock, in degrees clockwise from 12
  const polar = (cx, cy, r, deg) => { const a = (deg - 90) * Math.PI / 180; return [cx + r * Math.cos(a), cy + r * Math.sin(a)]; };
  function arc(cx, cy, r, d0, d1) {
    const [x0, y0] = polar(cx, cy, r, d0), [x1, y1] = polar(cx, cy, r, d1);
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${d1 - d0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  }

  let knobSeq = 0;
  function makeKnob(input, label, opts) {
    opts = opts || {};
    const min = +input.min, max = +input.max, step = +input.step || 1, def = opts.def !== undefined ? opts.def : +input.value;
    const NS = "http://www.w3.org/2000/svg", S = 64, C = S / 2;
    const el = document.createElement("div");
    el.className = "knob"; el.tabIndex = 0; el.setAttribute("role", "slider");
    if (opts.tip) el.title = opts.tip;
    const gid = "kb" + (++knobSeq);
    el.setAttribute("aria-label", opts.aria || label); el.setAttribute("aria-valuemin", min); el.setAttribute("aria-valuemax", max);
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${S} ${S}`); svg.setAttribute("width", S); svg.setAttribute("height", S); svg.setAttribute("aria-hidden", "true");
    svg.innerHTML =
      `<defs><radialGradient id="${gid}" cx=".4" cy=".3" r=".95"><stop offset="0" stop-color="#34343b"/><stop offset=".6" stop-color="#222227"/><stop offset="1" stop-color="#17171a"/></radialGradient></defs>` +
      `<path d="${arc(C, C, 28, KA0, KA1)}" fill="none" stroke="#42424b" stroke-width="2.4" stroke-linecap="round"/>` +
      `<path class="k-val" d="" fill="none" stroke="#F28FB0" stroke-width="2.8" stroke-linecap="round"/>` +
      `<circle cx="${C}" cy="${C}" r="21" fill="url(#${gid})" stroke="#0b0b0d" stroke-width="1"/>` +
      `<circle cx="${C}" cy="${C}" r="20.2" fill="none" stroke="rgba(255,255,255,.08)"/>` +
      `<line class="k-ptr" x1="${C}" y1="${C - 8}" x2="${C}" y2="${C - 18}" stroke="#F2F2F4" stroke-width="2.2" stroke-linecap="round"/>`;
    const val = document.createElement("div"); val.className = "k-read";
    const cap = document.createElement("div"); cap.className = "k-cap"; cap.textContent = label;
    el.append(svg, val, cap);
    const valPath = svg.querySelector(".k-val"), ptr = svg.querySelector(".k-ptr");
    const fmt = opts.fmt || ((v) => String(v));
    const frac = () => (+input.value - min) / (max - min);
    function paint() {
      const f = Math.max(0, Math.min(1, frac())), a = KA0 + f * (KA1 - KA0);
      const from = opts.centered ? KA0 + 0.5 * (KA1 - KA0) : KA0;
      const lo = Math.min(from, a), hi = Math.max(from, a);
      valPath.setAttribute("d", hi - lo < 0.5 ? "" : arc(C, C, 28, lo, hi));
      ptr.setAttribute("transform", `rotate(${a - 270} ${C} ${C})`);
      val.textContent = fmt(+input.value);
      el.setAttribute("aria-valuenow", input.value); el.setAttribute("aria-valuetext", fmt(+input.value));
    }
    function set(v) {
      v = Math.max(min, Math.min(max, Math.round(v / step) * step));
      if (v === +input.value) return;
      input.value = v;
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    let drag = null;
    el.addEventListener("pointerdown", (e) => {
      drag = { y: e.clientY, v: +input.value };
      try { el.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      el.classList.add("turning"); el.focus(); e.preventDefault();
    });
    el.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const range = max - min, speed = e.shiftKey ? 600 : 200;
      set(drag.v + ((drag.y - e.clientY) / speed) * range);
    });
    const end = () => { drag = null; el.classList.remove("turning"); };
    el.addEventListener("pointerup", end); el.addEventListener("pointercancel", end);
    el.addEventListener("wheel", (e) => { e.preventDefault(); set(+input.value + (e.deltaY < 0 ? 1 : -1) * step * (e.shiftKey ? 1 : Math.max(1, Math.round((max - min) / 40)))); }, { passive: false });
    el.addEventListener("dblclick", () => set(def));
    el.addEventListener("keydown", (e) => {
      const big = Math.max(step, Math.round((max - min) / 10));
      const k = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step, PageUp: big, PageDown: -big }[e.key];
      if (k !== undefined) { set(+input.value + k); e.preventDefault(); e.stopPropagation(); }
      else if (e.key === "Home") { set(min); e.preventDefault(); } else if (e.key === "End") { set(max); e.preventDefault(); }
    });
    input.addEventListener("input", paint);
    paint();
    return el;
  }

  root.CatchyVisuals = { Photos, slotFor, setPhoto, Scope, peaksOf, drawPeaks, makeKnob, fit, watchSize };
})(window);
