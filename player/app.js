/* Catchy Player: the screens. Play (instruments on a MIDI keyboard) and Songs (the library songs with a mixer).
 * The sound comes from engine/ (the sampler engine as an AudioWorklet); this file is the interface and the pack reading.
 */
(function () {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const noteName = (k) => NOTE_NAMES[k % 12] + (Math.floor(k / 12) - 1);
  const isBlack = (k) => [1, 3, 6, 8, 10].includes(k % 12);
  const dbToLin = (db) => Math.pow(10, db / 20);
  const fmtTime = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const store = {
    get(k, d) { try { const v = localStorage.getItem("catchy." + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("catchy." + k, JSON.stringify(v)); } catch (e) { /* storage can be off */ } },
  };
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== false && v !== null && v !== undefined) e.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined) e.append(kid.nodeType ? kid : document.createTextNode(kid));
    return e;
  }

  // The icons are for functions only (search, star, view ...). An instrument is shown by its picture, never by a symbol.
  const IC = window.CatchyIcons;
  const icon = (name, size) => IC.el(name, size);
  // sliders draw their filled part up to the thumb: the style sheet reads --p
  const fillRange = (el) => el.style.setProperty("--p", (100 * (el.value - el.min) / ((el.max - el.min) || 1)).toFixed(1) + "%");

  // ------------------------------------------------------------------------------------------ pack sources
  class HttpSource {
    constructor(base) { this.base = base || ""; }
    async read(path) {
      const r = await fetch(this.base + path);
      if (!r.ok) throw new Error(`${path}: ${r.status}`);
      return r.arrayBuffer();
    }
    async json(path) { return JSON.parse(new TextDecoder().decode(await this.read(path))); }
    async library() {
      try {
        const r = await fetch(this.base + "library.json", { cache: "no-store" });
        return r.ok ? await r.json() : null;
      } catch (e) { return null; }
    }
  }

  class FolderSource {
    constructor(fileList) {
      const entries = [...fileList].map((f) => [f.webkitRelativePath || f.name, f]);
      // the folder may be the pack itself or one above it: find where songs/ and instruments/ start
      let prefix = null;
      for (const [p] of entries) {
        const m = p.match(/^(.*?)(songs|instruments)\/[^/]+\/(song|instrument)\.json$/);
        if (m) { prefix = m[1]; break; }
      }
      this.files = new Map();
      for (const [p, f] of entries) if (prefix === null || p.startsWith(prefix)) this.files.set(prefix === null ? p : p.slice(prefix.length), f);
    }
    async read(path) {
      const f = this.files.get(path);
      if (!f) throw new Error(`${path} is not in the folder`);
      return f.arrayBuffer();
    }
    async json(path) { return JSON.parse(new TextDecoder().decode(await this.read(path))); }
    async library() {
      const lib = { songs: [], instruments: [] };
      for (const path of [...this.files.keys()].sort()) {
        let m = path.match(/^songs\/([^/]+)\/song\.json$/);
        if (m) {
          const s = await this.json(path);
          lib.songs.push({ id: s.id, title: s.title, genre: s.genre, bpm: s.bpm, key: s.key, seconds: s.seconds, path });
        }
        m = path.match(/^instruments\/([^/]+)\/instrument\.json$/);
        if (m) {
          const i = await this.json(path);
          lib.instruments.push({ id: i.id, name: i.name, genre: i.genre, path, patches: i.listed || [] });
        }
      }
      return lib;
    }
  }

  // ------------------------------------------------------------------------------------------ state
  const V = window.CatchyVisuals;
  const photos = new V.Photos();
  const STEM_COLOURS = ["#E27396", "#E8A33D", "#8F7CF0", "#4FC3A9", "#6FA8DC", "#F0845C"];
  let scope = null;
  let source = null, library = { songs: [], instruments: [] };
  let ctx = null, engine = null, master = null, instBus = null, songBus = null, masterAnalyser = null;
  const instruments = new Map();            // set id -> { entry, inst (Instrument), dir }
  const patchCache = new Map();             // "set/patch" -> { patch, used }
  let current = null;                       // { key, setId, patchId, patch, def, inst }
  let loadToken = 0;
  let screen = "start";
  const held = new Map();                   // input id -> sounding key
  const down = new Map();                   // sounding key -> count, for the on-screen keys
  let sustain = false;

  // ------------------------------------------------------------------------------------------ start
  async function boot() {
    $("#folder-input").addEventListener("change", onFolder);
    $("#start-btn").addEventListener("click", startFromServer);
    const desktop = window.catchyDesktop || null;       // the desktop app: sounds come from its sounds folder, nothing to pick
    if (desktop) {
      $("#import-btn").addEventListener("click", () => desktop.importZips());
      $("#sounds-btn").addEventListener("click", () => desktop.openSounds());
      $("#add-sounds-btn").hidden = false;               // the menu bar hides itself, so the way to add sounds is also on the header
      $("#add-sounds-btn").addEventListener("click", () => desktop.importZips());
    }
    if (location.protocol !== "file:") {
      const lib = await new HttpSource("").library();
      if (lib && (lib.songs.length || lib.instruments.length)) {
        source = new HttpSource("");
        library = lib;
        if (desktop) { await startFromServer(); if (!$("#screen-start").hidden) $("#start-btn").hidden = false; return; }
        $("#start-state").textContent = `Found ${lib.songs.length} song${lib.songs.length === 1 ? "" : "s"} and ${lib.instruments.length} instrument set${lib.instruments.length === 1 ? "" : "s"}.`;
        $("#start-btn").hidden = false;
        $("#folder-btn").hidden = false; $("#folder-btn").classList.remove("primary");
        return;
      }
    }
    if (desktop) {
      $("#start-state").textContent = "There are no sounds yet. Add the sound zips you were sent, or put the songs and instruments folders in the sounds folder.";
      $("#import-btn").hidden = false; $("#sounds-btn").hidden = false;
      return;
    }
    $("#start-state").textContent = location.protocol === "file:"
      ? "This page was opened from a folder, so it needs you to show it where your songs and instruments are."
      : "No pack found next to this page. Pick the pack folder.";
    $("#folder-btn").hidden = false;
    $("#start-help").hidden = false;
  }

  async function onFolder(e) {
    const files = e.target.files;
    if (!files || !files.length) return;
    $("#start-error").hidden = true;
    $("#start-state").textContent = "Reading the folder…";
    try {
      const src = new FolderSource(files);
      const lib = await src.library();
      if (!lib.songs.length && !lib.instruments.length) throw new Error("There are no songs or instruments in that folder. Pick the folder that contains the songs and instruments folders.");
      source = src; library = lib;
      await startApp();
    } catch (err) {
      showStartError(err);
    }
  }

  async function startFromServer() {
    try { await startApp(); } catch (err) { showStartError(err); }
  }

  function showStartError(err) {
    $("#start-state").textContent = "Something went wrong.";
    $("#start-error").textContent = String(err && err.message ? err.message : err);
    $("#start-error").hidden = false;
    console.error(err);
  }

  async function startApp() {
    ctx = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: "interactive" });
    engine = new Catchy.Engine(ctx);
    await engine.init();
    master = engine.createMaster();
    masterAnalyser = ctx.createAnalyser(); masterAnalyser.fftSize = 2048; masterAnalyser.smoothingTimeConstant = 0.72;
    master.connect(masterAnalyser);
    instBus = ctx.createGain(); instBus.connect(master);
    rack = new Fx.Rack(ctx); rack.output.connect(instBus);          // the effects after every patch
    songBus = ctx.createGain(); songBus.connect(master);
    setMasterVolume(store.get("vol", 80));
    await ctx.resume();
    $("#screen-start").hidden = true;
    $("#tabs").hidden = false; $("#status").hidden = false;
    await Promise.race([photos.ready, new Promise((r) => setTimeout(r, 1500))]);     // the photo list is small; never hold the start for it
    scope = new V.Scope($("#scope"), masterAnalyser);
    buildDeck();
    buildKeys();
    buildInstrumentList();
    buildSongList();
    buildBrowser();
    buildCredits();
    bindUi();
    showScreen(library.instruments.length ? "play" : "songs");
    requestAnimationFrame(frame);
    if (ctx.state !== "running") document.addEventListener("pointerdown", () => ctx.resume(), { once: true });
  }

  function setMasterVolume(v) {
    $("#master-vol").value = v; fillRange($("#master-vol"));
    master.gain.value = Math.pow(v / 100, 2) * 1.2;
    store.set("vol", v);
  }

  function showScreen(name) {
    screen = name;
    for (const s of ["browser", "play", "songs"]) {
      $("#screen-" + s).hidden = s !== name;
      const t = $("#tab-" + s);
      t.setAttribute("aria-selected", String(s === name));
    }
    if (name === "browser") renderBrowser();             // what is playing and what is starred may have changed since it was last open
    if (name === "songs" && S) requestAnimationFrame(drawSongWaves);
  }

  // ------------------------------------------------------------------------------------------ pictures
  const cleanTitle = (t) => String(t || "").replace(/^File:/, "").replace(/\.(jpe?g|png)$/i, "").replace(/\s*\(\d{4}-\d{2}-\d{2}[^)]*\)\s*/g, " ").replace(/_/g, " ").trim();
  const cleanAuthor = (a) => {
    a = String(a || "").replace(/\bUnknown author\b(\s*Unknown author)*/gi, "Unknown author").replace(/\s+/g, " ").trim();
    return a.length > 48 ? a.slice(0, 46) + "…" : a;
  };
  function creditLine(slot) {
    const c = photos.credit(slot);
    if (!c) return "";
    const title = cleanTitle(c.title);
    return `Photo by ${cleanAuthor(c.author) || "unknown author"}, ${c.licence}: ${title.length > 70 ? title.slice(0, 68) + "…" : title}`;
  }
  // a voice is not shown by a photograph of a person: vocals get a painted picture
  const isVocal = (p) => Fx.typeOf(p.group, p.name) === "Vocals";
  function slotOfPatch(entry, p) { if (isVocal(p)) return null; return photos.forSound(p.id, p.name, p.group) || photos.forSound(entry.id, entry.name) || photos.forGenre(entry.genre); }
  function thumbFor(box, entry, p) {
    const slot = slotOfPatch(entry, p);
    if (slot) V.setPhoto(box, photos.url(slot), slot, true); else artThumb(box, entry.id + "/" + p.id, entry.genre, "silk");
    return box;
  }
  function slotOfSet(entry) {
    const first = entry.patches && entry.patches[0];
    return (first && photos.forSound(first.id, first.name, first.group)) || photos.forSound(entry.id, entry.name) || photos.forGenre(entry.genre);
  }
  function withPhoto(box, slot) { V.setPhoto(box, photos.url(slot), slot); return box; }
  // a painted square for a thing that has no photograph (the set, the song, a part of a song)
  function artThumb(box, seed, genre, style) { V.setPhoto(box, Art.url(seed, { genre, style: style || "silk", w: 160, h: 160 }), "art:" + seed, true); return box; }

  // ------------------------------------------------------------------------------------------ the deck: dynamics, octave, transpose
  const Fx = window.CatchyFx, Art = window.CatchyArt;
  let rack = null;
  const bump = (el, d) => { el.value = clamp(+el.value + d, +el.min, +el.max); el.dispatchEvent(new Event("input", { bubbles: true })); };
  function paintDeck() {
    const v = +$("#vel").value, pct = (100 * (v - 20) / 107).toFixed(1) + "%";
    $("#dots").style.setProperty("--pct", pct); $("#dots").setAttribute("aria-valuenow", v);
    $("#dyn-val").textContent = v;
    const o = +$("#oct").value, t = +$("#tr").value;
    $("#oct-read").textContent = (o > 0 ? "+" : "") + o;
    $("#tr-read").textContent = (t > 0 ? "+" : "") + t + " st";
  }
  function buildDeck() {
    const dots = $("#dots"), vel = $("#vel");
    const fromX = (e) => { const r = dots.getBoundingClientRect(); vel.value = Math.round(20 + 107 * clamp((e.clientX - r.left) / r.width, 0, 1)); vel.dispatchEvent(new Event("input", { bubbles: true })); };
    let dragging = false;
    dots.addEventListener("pointerdown", (e) => { dragging = true; try { dots.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ } fromX(e); e.preventDefault(); });
    dots.addEventListener("pointermove", (e) => { if (dragging) fromX(e); });
    dots.addEventListener("pointerup", () => { dragging = false; }); dots.addEventListener("pointercancel", () => { dragging = false; });
    dots.addEventListener("keydown", (e) => {
      const d = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageUp: 10, PageDown: -10 }[e.key];
      if (d !== undefined) { bump(vel, d); e.preventDefault(); e.stopPropagation(); }
    });
    dots.addEventListener("dblclick", () => { vel.value = 90; vel.dispatchEvent(new Event("input", { bubbles: true })); });
    $("#oct-up").addEventListener("click", () => bump($("#oct"), 1)); $("#oct-down").addEventListener("click", () => bump($("#oct"), -1));
    $("#tr-up").addEventListener("click", () => bump($("#tr"), 1)); $("#tr-down").addEventListener("click", () => bump($("#tr"), -1));
    for (const id of ["#vel", "#oct", "#tr"]) $(id).addEventListener("input", paintDeck);
    paintDeck();
  }

  // ------------------------------------------------------------------------------------------ the sound controls (the rack)
  // The knobs depend on the kind of instrument (see fx.js). A knob's position is kept for each sound, on this computer.
  const fxSaved = store.get("fx", {});
  let controls = [];                                   // the knobs on screen: { id, c, input, defPos }
  function applyControl(ctl, pos) {
    const c = ctl.c, atDefault = Math.round(pos) === Math.round(ctl.defPos);
    if (c.fx) rack.set(c.fx, atDefault ? c.def() : Fx.valueOf(c, pos));
    else if (current) current.patch.setParam(c.voice, atDefault ? null : Fx.valueOf(c, pos));
  }
  function buildControls() {
    const box = $("#knobs");
    box.textContent = "";
    controls = [];
    if (!current) return;
    const group = ((current.entry.patches.find((p) => p.id === current.patchId)) || {}).group;
    const kind = Fx.kindOf(group, current.def.name);
    const saved = fxSaved[current.key] || {};
    rack.reset();
    for (const [title, ids] of Fx.setFor(kind)) {
      const row = h("div", { class: "rg-knobs" });
      for (const id of ids) {
        const c = Fx.CONTROLS[id];
        const defPos = Fx.defaultPos(c, current.def.voice);
        const input = h("input", { type: "range", min: "0", max: "100", step: "1", value: String(Math.round(saved[id] !== undefined ? saved[id] : defPos)), class: "ghost", "aria-hidden": "true", tabindex: "-1" });
        const ctl = { id, c, input, defPos };
        controls.push(ctl);
        row.append(V.makeKnob(input, c.label, { def: Math.round(defPos), centered: !!c.centered, fmt: (p) => c.fmt(Fx.valueOf(c, p)), tip: c.tip, aria: `${c.label}: ${c.tip}` }));
        input.addEventListener("input", () => {
          applyControl(ctl, +input.value);
          const m = fxSaved[current.key] || (fxSaved[current.key] = {});
          if (Math.round(+input.value) === Math.round(defPos)) delete m[id]; else m[id] = +input.value;
          if (!Object.keys(m).length) delete fxSaved[current.key];
          store.set("fx", fxSaved);
        });
        applyControl(ctl, +input.value);               // a sound comes back as it was left
      }
      box.append(h("div", { class: "rack-group" }, h("div", { class: "rg-title" }, title), row));
    }
  }
  function resetControls() {
    for (const ctl of controls) { ctl.input.value = Math.round(ctl.defPos); ctl.input.dispatchEvent(new Event("input", { bubbles: true })); }
  }

  // ------------------------------------------------------------------------------------------ favourites and sound types
  const norm = (s) => String(s || "").toLowerCase();
  const favs = new Set(store.get("fav", []));
  const favKey = (setId, patchId) => setId + "/" + patchId;
  const isFav = (setId, patchId) => favs.has(favKey(setId, patchId));
  function toggleFav(setId, patchId) {
    const k = favKey(setId, patchId);
    if (favs.has(k)) favs.delete(k); else favs.add(k);
    store.set("fav", [...favs]);
    renderBrowser();
    renderPatchList();
  }
  // a star that belongs to a row in a list
  function favButton(setId, patchId) {
    const on = isFav(setId, patchId);
    return h("button", { type: "button", class: "icon-btn fav-btn" + (on ? " fav" : ""), "aria-pressed": String(on), title: on ? "Remove from favourites" : "Add to favourites",
      "aria-label": on ? "Remove from favourites" : "Add to favourites", onclick: (ev) => { ev.stopPropagation(); toggleFav(setId, patchId); } }, icon(on ? "starfill" : "star"));
  }
  const shortName = (n) => String(n || "").replace(/^[^:]*: /, "");
  // a sound in a list: the photo of its instrument, the name, a star
  function soundRow(entry, p, attrs, onclick) {
    const thumb = h("span", { class: "thumb" });
    thumbFor(thumb, entry, p);
    const row = h("button", Object.assign({ type: "button", class: "srow", onclick }, attrs), thumb, h("span", { class: "nm" }, shortName(p.name)));
    if (current && current.setId === entry.id && current.patchId === p.id) row.setAttribute("aria-current", "true");
    return h("li", {}, row, favButton(entry.id, p.id));
  }

  // The kinds of sound the Browser filters by (fx.js reads them from the group a set lists a sound under).
  const TYPES = Fx.TYPES, typeOf = Fx.typeOf;

  // ------------------------------------------------------------------------------------------ Browser
  // Cards are the instruments inside the sets (Rhodes, Strings, 808 ...) with a picture each; the list on the right holds the sounds of the chosen card.
  const bs = { tab: "inst", by: "genre", genres: new Set(), types: new Set(), q: "", favOnly: false, view: store.get("bview", "grid"), list: store.get("blist", true), sel: null, shut: false, cards: [] };
  function buildBrowser() {
    bs.cards = [];
    for (const entry of library.instruments) {
      const byGroup = new Map();
      for (const p of entry.patches) { const g = p.group || entry.name; if (!byGroup.has(g)) byGroup.set(g, []); byGroup.get(g).push(p); }
      for (const [group, patches] of byGroup) {
        bs.cards.push({ key: entry.id + "/" + group, entry, group, patches, type: typeOf(group, patches[0].name), slot: slotOfPatch(entry, patches[0]) });
      }
    }
    const on = (id, type, fn) => { const el = $(id); if (!el.dataset.bound) { el.dataset.bound = "1"; el.addEventListener(type, fn); } };
    on("#b-search", "input", (e) => { bs.q = norm(e.target.value).trim(); renderBrowser(); });
    on("#b-fav", "click", () => { bs.favOnly = !bs.favOnly; renderBrowser(); });
    on("#b-view-grid", "click", () => { bs.view = "grid"; store.set("bview", "grid"); renderBrowser(); });
    on("#b-view-list", "click", () => { bs.view = "list"; store.set("bview", "list"); renderBrowser(); });
    on("#b-tab-inst", "click", () => { bs.tab = "inst"; renderBrowser(); });
    on("#b-tab-song", "click", () => { bs.tab = "song"; bs.by = "genre"; renderBrowser(); });
    on("#f-genre", "click", () => { bs.by = "genre"; renderBrowser(); });
    on("#f-type", "click", () => { bs.by = "type"; renderBrowser(); });
    on("#f-collapse", "click", () => { bs.shut = !bs.shut; renderBrowser(); });
    on("#b-hide", "click", () => { bs.list = !bs.list; store.set("blist", bs.list); renderBrowser(); });
  }

  const cardMatches = (c, skip) => {
    if (skip !== "genre" && bs.genres.size && !bs.genres.has(c.entry.genre)) return false;
    if (skip !== "type" && bs.types.size && !bs.types.has(c.type)) return false;
    if (bs.favOnly && !c.patches.some((p) => isFav(c.entry.id, p.id))) return false;
    return !bs.q || norm([c.group, c.entry.genre, c.type, ...c.patches.map((p) => p.name)].join(" ")).includes(bs.q);
  };
  const songMatches = (s, skip) => (skip === "genre" || !bs.genres.size || bs.genres.has(s.genre)) && (!bs.q || norm([s.title, s.genre, s.key].join(" ")).includes(bs.q));

  function renderBrowser() {
    const insts = bs.tab === "inst";
    const cards = bs.cards.filter((c) => cardMatches(c));
    const songs = library.songs.filter((s) => songMatches(s));
    if (!insts && bs.by === "type") bs.by = "genre";
    // header controls
    $("#b-tab-inst").setAttribute("aria-selected", String(insts)); $("#b-tab-song").setAttribute("aria-selected", String(!insts));
    $("#b-fav").hidden = !insts; $("#b-fav").setAttribute("aria-pressed", String(bs.favOnly));
    $("#b-view-grid").setAttribute("aria-pressed", String(bs.view === "grid")); $("#b-view-list").setAttribute("aria-pressed", String(bs.view === "list"));
    $("#f-type").hidden = !insts; $("#f-type").previousElementSibling.hidden = !insts;
    $("#f-genre").setAttribute("aria-pressed", String(bs.by === "genre")); $("#f-type").setAttribute("aria-pressed", String(bs.by === "type"));
    $("#f-genre").classList.toggle("has", bs.genres.size > 0); $("#f-type").classList.toggle("has", bs.types.size > 0);      // a dot says a filter is on while the other row shows
    $("#f-collapse").setAttribute("aria-expanded", String(!bs.shut)); $("#f-collapse").replaceChildren(icon(bs.shut ? "chevdown" : "chevup"));
    $("#f-collapse").setAttribute("aria-label", bs.shut ? "Show the filters" : "Hide the filters");
    renderChips();
    // the two card lists
    const grid = $("#b-grid"), sg = $("#b-songs");
    grid.hidden = !insts; sg.hidden = insts;
    for (const box of [grid, sg]) box.classList.toggle("list", bs.view === "list");
    grid.textContent = ""; sg.textContent = "";
    if (bs.sel === null || !cards.some((c) => c.key === bs.sel)) {                      // the list on the right follows the playing instrument, else the first card
      const playing = current && cards.find((c) => c.entry.id === current.setId && c.patches.some((p) => p.id === current.patchId));
      bs.sel = (playing || cards[0] || { key: null }).key;
    }
    for (const c of cards) {
      const art = h("span", { class: "art" });
      V.setPhoto(art, Art.url(c.key, { genre: c.entry.genre, style: Art.styleOf(c.type), w: 360, h: 170 }), "art:" + c.key, true);
      const card = h("button", { type: "button", class: "card", "data-card": c.key, "aria-pressed": String(c.key === bs.sel),
        onclick: () => { bs.sel = c.key; renderBrowserSelection(); }, ondblclick: () => openSet(c.entry, c.patches[0].id) },
        art, h("span", { class: "c-cap" }, h("span", { class: "c-name" }, c.group), h("span", { class: "c-sub" }, `${c.entry.genre ? c.entry.genre + " · " : ""}${c.patches.length} ${c.patches.length === 1 ? "sound" : "sounds"}`)));
      grid.append(card);
    }
    if (!cards.length) grid.append(h("p", { class: "empty" }, !library.instruments.length ? "This pack has no instruments." : "No instrument matches that search."));
    for (const s of songs) {
      const art = h("span", { class: "art" });
      V.setPhoto(art, photos.url(photos.forSong(s.id, s.genre)), photos.forSong(s.id, s.genre), true);
      sg.append(h("button", { type: "button", class: "card", onclick: () => { showScreen("songs"); openSong(s); } }, art,
        h("span", { class: "c-cap" }, h("span", { class: "c-name" }, s.title), h("span", { class: "c-sub" }, `${s.genre} · ${Math.round(s.bpm)} bpm · ${s.key} · ${fmtTime(s.seconds)}`))));
    }
    if (!songs.length) sg.append(h("p", { class: "empty" }, library.songs.length ? "No song matches that search." : "This pack has no songs."));
    renderBrowserList();
    // footer
    const count = $("#b-count"), sounds = cards.reduce((n, c) => n + c.patches.length, 0);
    if (insts) count.replaceChildren(h("b", {}, String(cards.length)), cards.length === bs.cards.length ? ` instruments · ${sounds} sounds` : ` of ${bs.cards.length} instruments · ${sounds} sounds`);
    else count.replaceChildren(h("b", {}, String(songs.length)), songs.length === library.songs.length ? (songs.length === 1 ? " song" : " songs") : ` of ${library.songs.length} songs`);
    $("#b-hide").hidden = !insts;
    $("#b-hide").textContent = bs.list ? "Hide the sound list" : "Show the sound list";
    $("#b-hide").setAttribute("aria-pressed", String(!bs.list));
    $("#b-body").classList.toggle("nolist", !insts || !bs.list);
  }

  // the chips of the filter that is showing: a chip that would leave nothing (with the other filter as it is) is greyed out
  function renderChips() {
    const box = $("#b-chips");
    box.textContent = "";
    box.classList.toggle("shut", bs.shut);
    const insts = bs.tab === "inst", genre = bs.by === "genre";
    const names = genre ? [...new Set(insts ? library.instruments.map((e) => e.genre).filter(Boolean) : library.songs.map((s) => s.genre).filter(Boolean))]
      : TYPES.filter((t) => bs.cards.some((c) => c.type === t));
    const chosen = genre ? bs.genres : bs.types;
    const howMany = (n) => insts ? bs.cards.filter((c) => cardMatches(c, genre ? "genre" : "type") && (genre ? c.entry.genre : c.type) === n).length
      : library.songs.filter((s) => songMatches(s, "genre") && s.genre === n).length;
    for (const n of names) {
      const k = howMany(n);
      box.append(h("button", { type: "button", class: "chip" + (k || chosen.has(n) ? "" : " off"), "aria-pressed": String(chosen.has(n)), "data-chip": n,
        onclick: () => { if (chosen.has(n)) chosen.delete(n); else chosen.add(n); renderBrowser(); } }, n));
    }
  }

  // choosing a card only moves the highlight and the list, so the pictures are not drawn again
  function renderBrowserSelection() {
    for (const b of document.querySelectorAll("#b-grid .card")) b.setAttribute("aria-pressed", String(b.dataset.card === bs.sel));
    renderBrowserList();
  }
  function renderBrowserList() {
    const c = bs.cards.find((x) => x.key === bs.sel);
    const ul = $("#bl-items");
    ul.textContent = "";
    if (!c) { $("#bl-title").textContent = "Choose an instrument"; return; }
    const entry = c.entry;
    let ps = c.patches;
    if (bs.favOnly) ps = ps.filter((p) => isFav(entry.id, p.id));
    else if (bs.q && ps.some((p) => norm(p.name).includes(bs.q)) && !norm(c.group).includes(bs.q)) ps = ps.filter((p) => norm(p.name).includes(bs.q));
    $("#bl-title").replaceChildren(c.group, entry.genre ? h("small", {}, entry.genre) : null);
    for (const p of ps) {
      ul.append(soundRow(entry, p, { "data-open": p.id }, () => openSet(entry, p.id)));
    }
  }

  function openSet(entry, patchId) {
    const last = store.get("patch", null);
    const first = entry.patches.find((p) => p.id === (patchId || last)) || entry.patches[0];
    $("#inst-select").value = entry.id; store.set("set", entry.id);
    clearRailFilter(first && first.id);
    renderPatchList();
    showScreen("play");
    if (first) selectPatch(entry.id, first.id);
  }

  // ------------------------------------------------------------------------------------------ credits
  function buildCredits() {
    $("#credits-btn").addEventListener("click", () => $("#credits").showModal());
    const body = $("#credits-body");
    body.textContent = "";
    const link = (url, text) => {
      url = typeof url === "string" ? url.replace(/^http:\/\/(creativecommons\.org|commons\.wikimedia\.org)/, "https://$1") : "";
      return url.startsWith("https://") ? h("a", { href: url, target: "_blank", rel: "noopener" }, text) : text;
    };
    body.append(h("h3", {}, "Photos"), h("p", {}, "Instrument photographs from Wikimedia Commons, used under the licence shown for each."));
    const entries = Object.entries(photos.credits);
    if (!entries.length) body.append(h("p", {}, "No photos are installed with this copy."));
    for (const [slot, c] of entries) {
      body.append(h("p", {}, link(c.page, cleanTitle(c.title)), ` — ${cleanAuthor(c.author) || "Unknown author"}, `, link(c.licence_url, c.licence)));
    }
    body.append(h("h3", {}, "Fonts"),
      h("p", {}, "Inter, Sora, JetBrains Mono and Barlow Condensed, under the SIL Open Font License 1.1. The licence texts are in the fonts folder."));
    const sources = h("div", { id: "credits-samples" });
    body.append(h("h3", {}, "Sound sources"), sources);
    let filled = false;                                  // the sample credits are read from the instruments the first time the window opens
    $("#credits-btn").addEventListener("click", () => { if (!filled) { filled = true; fillSampleCredits(sources); } });
  }
  async function fillSampleCredits(box) {
    box.append(h("p", {}, "Reading the sets…"));
    const packs = new Map();
    for (const e of library.instruments) {
      try { const m = await source.json(e.path); for (const c of m.credits || []) if (c && c.pack && !packs.has(c.pack)) packs.set(c.pack, c); } catch (err) { /* a set that cannot be read adds nothing */ }
    }
    box.textContent = "";
    if (!packs.size) { box.append(h("p", {}, "This copy does not list the sample packs behind its sounds.")); return; }
    box.append(h("p", {}, "The instruments are played from these sample packs, under the licence shown for each."));
    const who = (a) => /^yes: /.test(a || "") ? `credit: ${a.slice(5)}` : a === "yes" ? "credit required" : "";
    for (const [name, c] of [...packs].sort((a, b) => a[0].localeCompare(b[0]))) {
      const lic = String(c.license || "").split(" (")[0];
      box.append(h("p", {}, h("strong", {}, name.replace(/[-_]+/g, " ")), " — ", lic.length > 60 ? lic.slice(0, 58) + "…" : lic, who(c.attribution) ? `, ${who(c.attribution)}` : "",
        c.tier && c.tier !== "clean" ? h("span", { class: "tier", title: "Used here for private testing: check its licence before the sounds go anywhere public." }, "private") : null));
    }
  }

  // ------------------------------------------------------------------------------------------ Play: instruments
  const rail = { q: "", favOnly: false };
  function clearRailFilter(patchId) {                    // a sound opened from the Browser must not be hidden by what the rail is filtered to
    const entry = library.instruments.find((e) => e.id === $("#inst-select").value);
    const p = entry && entry.patches.find((x) => x.id === patchId);
    if (p && !railShows(entry, p)) { rail.q = ""; rail.favOnly = false; $("#p-search").value = ""; $("#p-fav").setAttribute("aria-pressed", "false"); }
  }
  const railShows = (entry, p) => (!rail.favOnly || isFav(entry.id, p.id)) && (!rail.q || norm([p.name, p.group, p.note].join(" ")).includes(rail.q));

  function buildInstrumentList() {
    const sel = $("#inst-select");
    sel.textContent = "";
    for (const e of library.instruments) sel.append(h("option", { value: e.id }, e.genre && !norm(e.name).includes(norm(e.genre)) ? `${e.name} (${e.genre})` : e.name));
    if (!library.instruments.length) {
      $("#patch-list").append(h("li", { class: "small" }, "This pack has no instruments. Use the Songs screen."));
      return;
    }
    const saved = store.get("set", null);
    if (saved && library.instruments.some((e) => e.id === saved)) sel.value = saved;
    sel.addEventListener("change", () => { store.set("set", sel.value); renderPatchList(); });
    $("#p-search").addEventListener("input", (e) => { rail.q = norm(e.target.value).trim(); renderPatchList(); });
    $("#p-fav").addEventListener("click", () => { rail.favOnly = !rail.favOnly; $("#p-fav").setAttribute("aria-pressed", String(rail.favOnly)); renderPatchList(); });
    renderPatchList();
    const last = store.get("patch", null);
    const entry = library.instruments.find((e) => e.id === sel.value);
    const first = last && entry.patches.some((p) => p.id === last) ? last : (entry.patches[0] && entry.patches[0].id);
    if (first) selectPatch(sel.value, first);
  }

  function renderPatchList() {
    const entry = library.instruments.find((e) => e.id === $("#inst-select").value);
    if (!entry) return;
    const ul = $("#patch-list");
    ul.textContent = "";
    let group = null, shown = 0;
    for (const p of entry.patches) {
      if (!railShows(entry, p)) continue;
      shown++;
      if (p.group && p.group !== group) { group = p.group; ul.append(h("li", { class: "group-label" }, group)); }
      ul.append(soundRow(entry, p, { "data-patch": p.id, title: p.note || null }, () => selectPatch(entry.id, p.id)));
    }
    if (!shown) ul.append(h("li", { class: "small empty" }, rail.favOnly ? "No favourites here yet. Star a sound to keep it handy." : "No sound matches that search."));
    V.setPhoto($("#rail-cover"), Art.url(entry.id, { genre: entry.genre, style: "silk", w: 600, h: 240 }), "cover:" + entry.id);
    const total = entry.patches.length;
    if (current && current.setId === entry.id) { const i = entry.patches.findIndex((p) => p.id === current.patchId); $("#now-group").textContent = `${(entry.patches[i] || {}).group || entry.name}  ·  ${i + 1} of ${total}`; }
    $("#p-count").replaceChildren(h("b", {}, String(shown)), shown === total ? (total === 1 ? " sound" : " sounds") : ` of ${total} sounds`);
  }

  async function getInstrument(setId) {
    let rec = instruments.get(setId);
    if (rec) return rec;
    const entry = library.instruments.find((e) => e.id === setId);
    const manifest = await source.json(entry.path);
    const dir = entry.path.replace(/instrument\.json$/, "");
    rec = { entry, manifest, inst: engine.loadInstrument(manifest, (p) => source.read(p), dir) };
    instruments.set(setId, rec);
    return rec;
  }

  async function selectPatch(setId, patchId) {
    const token = ++loadToken;
    const key = setId + "/" + patchId;
    const load = $("#load");
    try {
      const rec = await getInstrument(setId);
      const def = rec.inst.patches.get(patchId);
      if (current) { current.patch.allOff(); current.patch.output.disconnect(); }
      held.clear(); down.clear(); paintKeys();
      current = null;
      const listed = rec.entry.patches.find((p) => p.id === patchId) || {};
      $("#now-set-text").textContent = rec.manifest.name;
      $("#now-name").textContent = shortName(def.name || patchId);
      $("#now-note").textContent = def.note || "";
      const slot = slotOfPatch(rec.entry, { id: patchId, name: def.name, group: listed.group });
      // the big picture is painted for this sound; the photo of the real instrument sits in the corner, in the deck and in the lists
      V.setPhoto($("#hero-art"), Art.url(setId + "/" + patchId, { genre: rec.entry.genre, style: Art.styleOf(Fx.typeOf(listed.group, def.name)), w: 760, h: 320 }), "art:" + patchId);
      const me = { id: patchId, name: def.name, group: listed.group };
      thumbFor($("#hero-thumb"), rec.entry, me); thumbFor($("#deck-thumb"), rec.entry, me);
      $("#deck-set").textContent = rec.manifest.name; $("#deck-name").textContent = shortName(def.name || patchId);
      $("#photo-credit").textContent = slot ? creditLine(slot) : "";
      let cached = patchCache.get(key);
      if (!cached) {
        load.hidden = false; $("#load-fill").style.width = "0%"; $("#load-text").textContent = "Loading sounds…";
        const patch = await rec.inst.createPatch(patchId, {
          onProgress: (d, n) => { if (token === loadToken) { $("#load-fill").style.width = (100 * d / n) + "%"; $("#load-text").textContent = `Loading sounds ${d} of ${n}`; } },
        });
        cached = { patch };
        patchCache.set(key, cached);
        if (patchCache.size > 3) {                  // keep the three most recent patches in memory
          const oldest = [...patchCache.entries()].filter(([k]) => k !== key).sort((a, b) => a[1].used - b[1].used)[0];
          if (oldest) { oldest[1].patch.dispose(); patchCache.delete(oldest[0]); }
        }
      }
      cached.used = performance.now();
      if (token !== loadToken) return;               // another patch was picked while this one loaded
      load.hidden = true;
      cached.patch.output.connect(rack.input);
      current = { key, setId, patchId, patch: cached.patch, def, inst: rec.inst, entry: rec.entry };
      store.set("set", setId); store.set("patch", patchId);
      $("#inst-select").value = setId;
      renderPatchList();
      buildControls();
      paintRange();
    } catch (err) {
      load.hidden = false; $("#load-fill").style.width = "0%";
      $("#load-text").textContent = "Could not load: " + (err && err.message ? err.message : err);
      console.error(err);
    }
  }

  // the previous and next sound of the set, in the order the list shows them
  function stepPatch(dir) {
    const entry = library.instruments.find((e) => e.id === $("#inst-select").value);
    if (!entry) return;
    const list = entry.patches.filter((p) => railShows(entry, p));
    if (list.length < 2) return;
    const i = list.findIndex((p) => current && p.id === current.patchId);
    selectPatch(entry.id, list[(i + dir + list.length) % list.length].id);
  }

  // The keys a patch can play: its zones, and the extra semitones it stretches beyond them.
  function patchRange(def, inst) {
    let lo = 128, hi = -1;
    const add = (d, shift) => {
      const ext = (d.voice && d.voice.extend_semitones !== undefined) ? d.voice.extend_semitones : 12;
      for (const z of d.zones || []) { lo = Math.min(lo, z.lk - ext + shift); hi = Math.max(hi, z.hk + ext + shift); }
    };
    if (def.stack && def.stack.length) for (const l of def.stack) { const sub = inst.patches.get(l.patch); if (sub) add(sub, -(l.transpose || 0)); }
    else add(def, 0);
    return [lo, hi];
  }

  // ------------------------------------------------------------------------------------------ Play: keys
  const KEY_LO = 36, KEY_HI = 96;
  const keyEls = new Map();
  function buildKeys() {
    const box = $("#keys");
    box.textContent = "";
    const whites = [];
    for (let k = KEY_LO; k <= KEY_HI; k++) if (!isBlack(k)) whites.push(k);
    const ww = 100 / whites.length;
    whites.forEach((k, i) => {
      const e = h("button", { type: "button", class: "key white", "data-key": k, tabindex: "-1", "aria-label": noteName(k) }, k % 12 === 0 ? h("span", { class: "lbl" }, noteName(k)) : null);
      e.style.left = (i * ww) + "%"; e.style.width = ww + "%";
      keyEls.set(k, e); box.append(e);
    });
    let wi = -1;
    for (let k = KEY_LO; k <= KEY_HI; k++) {
      if (!isBlack(k)) { wi++; continue; }
      const e = h("button", { type: "button", class: "key black", "data-key": k, tabindex: "-1", "aria-label": noteName(k) });
      const bw = ww * 0.6;
      e.style.left = ((wi + 1) * ww - bw / 2) + "%"; e.style.width = bw + "%";
      keyEls.set(k, e); box.append(e);
    }
  }
  function paintKeys() {
    for (const [k, e] of keyEls) e.classList.toggle("down", (down.get(k) || 0) > 0);
  }
  // what a key plays, for the sounds whose keys are different things (a vocal's lyric, a drum): the player shows it and the key says it
  function keyName(k) { return (current && current.def && current.def.key_names && current.def.key_names[k]) || ""; }
  function paintRange() {
    if (!current) return;
    const [lo, hi] = patchRange(current.def, current.inst);
    for (const [k, e] of keyEls) {
      e.classList.toggle("out", k < lo || k > hi);
      const nm = keyName(k);
      e.classList.toggle("named", !!nm);
      e.title = nm || "";
      e.setAttribute("aria-label", nm ? `${noteName(k)}, ${nm}` : noteName(k));
    }
  }

  function velocity() { return +$("#vel").value; }
  function transpose() { return +$("#tr").value; }

  function noteOn(id, key, vel) {
    if (!current || held.has(id)) return;
    const k = clamp(key + transpose(), 0, 127);
    held.set(id, k);
    down.set(k, (down.get(k) || 0) + 1);
    current.patch.noteOn(k, vel);
    const nm = keyName(k);
    $("#last-note").textContent = nm ? nm : `${noteName(k)}  ${vel}`;
    paintKeys();
  }
  function noteOff(id) {
    if (!held.has(id)) return;
    const k = held.get(id);
    held.delete(id);
    down.set(k, Math.max((down.get(k) || 1) - 1, 0));
    if (current) current.patch.noteOff(k);
    paintKeys();
  }
  function allOff() {
    held.clear(); down.clear(); paintKeys();
    if (current) { current.patch.pedal(false); current.patch.allOff(); }
    sustain = false;
    $("#sustain-led").classList.remove("lit");
  }
  function setSustain(on) {
    if (sustain === on) return;
    sustain = on;
    $("#sustain-led").classList.toggle("lit", on);
    if (current) current.patch.pedal(on);
  }

  const KEYMAP = { KeyA: 0, KeyW: 1, KeyS: 2, KeyE: 3, KeyD: 4, KeyF: 5, KeyT: 6, KeyG: 7, KeyY: 8, KeyH: 9, KeyU: 10, KeyJ: 11, KeyK: 12, KeyO: 13, KeyL: 14, KeyP: 15, Semicolon: 16 };

  function bindKeys() {
    const box = $("#keys");
    let mouse = null, dragging = false;
    const keyAt = (e) => {
      const t = document.elementFromPoint(e.clientX, e.clientY);
      const b = t && t.closest ? t.closest(".key") : null;
      return b ? +b.dataset.key : null;
    };
    const press = (k) => { mouse = k; noteOn("mouse", k, velocity()); };
    const release = () => { if (mouse !== null) { noteOff("mouse"); mouse = null; } };
    box.addEventListener("pointerdown", (e) => {
      const k = keyAt(e);
      if (k === null) return;
      dragging = true;
      try { box.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      press(k);
      if (ctx && ctx.state !== "running") ctx.resume();
      e.preventDefault();
    });
    box.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const k = keyAt(e);
      if (k !== mouse) { release(); if (k !== null) press(k); }
    });
    const end = () => { dragging = false; release(); };
    box.addEventListener("pointerup", end);
    box.addEventListener("pointercancel", end);

    const typing = (t) => t && (t.tagName === "SELECT" || (t.tagName === "INPUT" && t.type !== "range" && t.type !== "checkbox"));
    document.addEventListener("keydown", (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return;
      if (screen === "play") {
        if (e.code in KEYMAP) {
          if (!e.repeat) noteOn("kbd:" + e.code, 60 + 12 * (+$("#oct").value) + KEYMAP[e.code], velocity());
          e.preventDefault();
        } else if (e.code === "KeyZ" || e.code === "KeyX") {
          const o = $("#oct"); o.value = clamp(+o.value + (e.code === "KeyX" ? 1 : -1), -3, 3); o.dispatchEvent(new Event("input"));
        } else if (e.code === "Space") { setSustain(true); e.preventDefault(); }
      } else if (screen === "songs" && e.code === "Space" && !(e.target && e.target.tagName === "BUTTON")) {
        e.preventDefault(); togglePlay();
      }
    });
    document.addEventListener("keyup", (e) => {
      if (screen !== "play") return;
      if (e.code in KEYMAP) noteOff("kbd:" + e.code);
      else if (e.code === "Space") { setSustain(false); e.preventDefault(); }
    });
    window.addEventListener("blur", allOff);
  }

  // ------------------------------------------------------------------------------------------ MIDI
  let midiAccess = null;
  async function connectMidi() {
    const btn = $("#midi-btn"), say = (t) => { $("#midi-text").textContent = t; btn.title = t; };
    if (!navigator.requestMIDIAccess) { say("MIDI: this browser has none (use Chrome or Edge)"); return; }
    try {
      midiAccess = midiAccess || await navigator.requestMIDIAccess();
    } catch (err) {
      const denied = err && (err.name === "NotAllowedError" || err.name === "SecurityError");
      say(!denied ? "MIDI: not available on this computer"
        : window.catchyDesktop ? "MIDI: blocked" : "MIDI: blocked (allow it in the address bar)");
      return;
    }
    const attach = () => {
      const names = [];
      for (const input of midiAccess.inputs.values()) { input.onmidimessage = onMidi; names.push(input.name); }
      say(names.length ? "MIDI: " + names.join(", ") : "MIDI: no keyboard found");
      btn.classList.toggle("on", names.length > 0);
    };
    midiAccess.onstatechange = attach;
    attach();
  }
  let midiBlink = 0;
  function onMidi(e) {
    const [st, d1, d2] = e.data;
    const cmd = st & 0xf0;
    if (cmd === 0x90 && d2 > 0) { $("#midi-led").classList.add("lit"); clearTimeout(midiBlink); midiBlink = setTimeout(() => $("#midi-led").classList.remove("lit"), 90); }
    if (cmd === 0x90 && d2 > 0) noteOn("midi:" + d1, d1, d2);
    else if (cmd === 0x80 || (cmd === 0x90 && d2 === 0)) noteOff("midi:" + d1);
    else if (cmd === 0xb0) {
      if (d1 === 64) setSustain(d2 >= 64);
      else if (d1 === 123 || d1 === 120) allOff();
    }
  }

  // ------------------------------------------------------------------------------------------ Songs
  let S = null;            // the open song
  let mode = "master";
  function buildSongList() {
    const ul = $("#song-list");
    ul.textContent = "";
    if (!library.songs.length) ul.append(h("li", { class: "small" }, "This pack has no songs."));
    for (const s of library.songs) {
      ul.append(h("li", {}, h("button", { type: "button", "data-song": s.id, onclick: () => openSong(s) },
        artThumb(h("span", { class: "thumb" }), "song:" + s.id, s.genre, "silk"),
        h("span", {}, h("span", { class: "p-name" }, s.title), h("span", { class: "p-sub" }, `${s.genre} · ${Math.round(s.bpm)} bpm · ${s.key} · ${fmtTime(s.seconds)}`)))));
    }
  }

  async function openSong(entry) {
    if (S) stopPlayback(true);
    $("#song-title").textContent = entry.title;
    $("#song-meta").textContent = "Loading…";
    for (const b of document.querySelectorAll("#song-list button")) b.setAttribute("aria-current", String(b.dataset.song === entry.id));
    $("#t-play").disabled = true; $("#t-stop").disabled = true;
    try {
      const sj = await source.json(entry.path);
      const dir = entry.path.replace(/song\.json$/, "");
      const decode = async (file) => ctx.decodeAudioData(await source.read(dir + file));
      const [masterBuf, ...stemBufs] = await Promise.all([decode(sj.master), ...sj.tracks.map((t) => decode(t.file))]);
      const next = {
        song: sj, entry, master: masterBuf, duration: masterBuf.duration, bufs: stemBufs, gen: 0, sources: [], playing: false, offset: 0, startedAt: 0,
        loop: null, loopOn: false, mute: new Set(), solo: new Set(), vol: {}, tracks: [],
      };
      S = next;
      buildSongGraph();
      renderSong();
      $("#t-play").disabled = false; $("#t-stop").disabled = false;
      $("#song-meta").textContent = `${sj.genre} · ${Math.round(sj.bpm)} bpm · ${sj.key} · ${sj.bars} bars`;
    } catch (err) {
      $("#song-meta").textContent = "Could not load this song: " + (err && err.message ? err.message : err);
      console.error(err);
    }
  }

  function buildSongGraph() {
    S.masterGain = ctx.createGain(); S.masterGain.connect(songBus);
    S.stemsBus = ctx.createGain(); S.stemsBus.gain.value = dbToLin(S.song.stems_gain_db || 0); S.stemsBus.connect(songBus);
    S.tracks = S.song.tracks.map((t, i) => {
      const gain = ctx.createGain(); gain.connect(S.stemsBus);
      const an = ctx.createAnalyser(); an.fftSize = 512; gain.connect(an);
      S.vol[t.key] = 0;
      return { key: t.key, t, buf: S.bufs[i], gain, an, data: new Float32Array(512), meter: null, db: null };
    });
    applyMode();
    applyMix();
  }

  function applyMode() {
    S.masterGain.gain.value = mode === "master" ? 1 : 0;
    S.stemsBus.gain.value = mode === "stems" ? dbToLin(S.song.stems_gain_db || 0) : 0;
  }
  function applyMix() {
    for (const t of S.tracks) {
      const audible = !S.mute.has(t.key) && (S.solo.size === 0 || S.solo.has(t.key));
      const target = audible && S.vol[t.key] > -40 ? dbToLin(S.vol[t.key]) : 0;
      t.gain.gain.setTargetAtTime(target, ctx.currentTime, 0.015);
      if (t.lane) t.lane.classList.toggle("off", !audible);
    }
  }

  function renderSong() {
    const sj = S.song;
    V.setPhoto($("#song-art"), Art.url("song:" + S.entry.id, { genre: sj.genre, style: "silk", w: 900, h: 300 }), "art:song:" + S.entry.id);
    withPhoto($("#song-thumb"), photos.forSong(S.entry.id, sj.genre));
    // sections: each one as wide as it is long, so the strip lines up with the waveform under it
    const tl = $("#timeline");
    tl.textContent = "";
    S.spans = sj.sections.map((s, i) => [i === 0 ? 0 : s.start_s, i + 1 < sj.sections.length ? sj.sections[i + 1].start_s : S.duration]);
    S.secEls = sj.sections.map((s, i) => {
      const b = h("button", { type: "button", class: "sec", onclick: () => seekSection(i), title: `${s.name.replace(/_/g, " ")}, ${s.bars} bars`,
        style: `flex:${Math.max(S.spans[i][1] - S.spans[i][0], 0.01)} 1 0` }, s.name.replace(/_/g, " "), h("small", {}, String(s.bars)));
      tl.append(b);
      return b;
    });
    S.playhead = $("#playhead"); S.shade = $("#cur-shade"); S.shadeIdx = -1;
    S.peaks = V.peaksOf(S.master, 1600);
    let pk = 0; for (let i = 0; i < S.peaks.length; i++) pk = Math.max(pk, Math.abs(S.peaks[i]));
    S.peakMax = pk || 1;
    drawSongWaves();
    // chord chart
    const chart = $("#chart");
    chart.textContent = "";
    S.barEls = [];
    for (const s of sj.sections) {
      const row = h("div", { class: "chart-bars" });
      s.chords.forEach((c, i) => {
        const bar = s.first_bar - 1 + i;
        const e = h("button", { type: "button", class: "bar", title: `Bar ${bar + 1}`, onclick: () => seek(bar * 240 / sj.bpm) }, c);
        S.barEls[bar] = e;
        row.append(e);
      });
      chart.append(h("div", { class: "chart-row" }, h("div", { class: "chart-label" }, s.name.replace(/_/g, " ")), row));
    }
    // the parts: a coloured lane for each, with the part's own waveform, its level, mute, solo and a way to play it yourself
    const mx = $("#mixer");
    mx.textContent = "";
    S.mixEl = mx;
    S.tracks.forEach((t, i) => {
      const colour = STEM_COLOURS[i % STEM_COLOURS.length];
      const mine = findLivePatch(t.t.patch, sj.genre);
      const listed = mine ? (library.instruments.find((e) => e.id === mine.setId).patches.find((p) => p.id === mine.patchId) || {}) : {};
      const m = h("button", { type: "button", class: "mini m", "aria-pressed": "false", "aria-label": `Mute ${t.t.name}`, title: "Mute", onclick: (ev) => { toggleSet(S.mute, t.key, ev.currentTarget); } }, "M");
      const sb = h("button", { type: "button", class: "mini s", "aria-pressed": "false", "aria-label": `Solo ${t.t.name}`, title: "Solo", onclick: (ev) => { toggleSet(S.solo, t.key, ev.currentTarget); } }, "S");
      const vol = h("input", { type: "range", class: "rng", min: "-40", max: "6", step: "0.5", value: "0", "aria-label": `${t.t.name} level` });
      t.db = h("span", { class: "db" }, "0.0 dB");
      vol.addEventListener("input", () => { S.vol[t.key] = +vol.value; fillRange(vol); t.db.textContent = vol.value <= -40 ? "off" : (+vol.value).toFixed(1) + " dB"; applyMix(); });
      fillRange(vol);
      t.meter = h("i");
      t.m = m; t.s = sb;
      const peaks = V.peaksOf(t.buf, 520);
      let tp = 0; for (let k = 0; k < peaks.length; k++) tp = Math.max(tp, Math.abs(peaks[k]));
      const cv = h("canvas", { "aria-hidden": "true" });
      V.watchSize(cv, () => V.drawPeaks(cv, peaks, "rgba(14,14,17,.72)", { barWidth: 2.5, gap: 1.5, gain: 0.95 / (tp || 1) }));
      const play = mine ? h("button", { type: "button", class: "playme", "aria-label": `Play ${t.t.name} yourself`, title: "Mute this part and play it yourself", onclick: () => playThisPart(t, mine) }, icon("keys")) : h("span");
      const wave = h("div", { class: "lane-wave", title: "Click to jump there" }, cv, h("div", { class: "lv" }, t.meter));
      wave.addEventListener("click", (ev) => { const r = wave.getBoundingClientRect(); seek(S.duration * clamp((ev.clientX - r.left) / r.width, 0, 1)); });
      t.lane = h("div", { class: "lane", style: `--c:${colour}` },
        h("div", { class: "lane-id" },
          artThumb(h("span", { class: "lane-thumb" }), "part:" + S.entry.id + "/" + t.t.name, sj.genre, /drum|bass|kick|808|perc/i.test(t.t.name + " " + t.t.patch) ? "glow" : "silk"),
          h("div", { class: "lane-txt" }, h("span", { class: "lane-cat" }, t.t.name), h("span", { class: "lane-name" }, (listed.name || String(t.t.patch).replace(/[_-]/g, " ")).replace(/^[^:]{2,24}:\s*/, "")))),
        wave,
        h("div", { class: "lane-ctl" }, m, sb, vol, t.db),
        play);
      mx.append(t.lane);
    });
    $("#mixer-note").textContent = mode === "stems"
      ? `Stems are the unmastered mix, raised ${(S.song.stems_gain_db || 0).toFixed(1)} dB to match the master.`
      : "Switch to Stems to mute, solo and balance the parts.";
    updateTime(0);
  }

  function drawSongWaves() {
    if (!S || !S.peaks) return;
    const gain = 0.94 / S.peakMax;
    V.drawPeaks($("#wave-base"), S.peaks, "#4a4a54", { barWidth: 3, gap: 1.5, gain });
    V.drawPeaks($("#wave-played"), S.peaks, (g, w) => { const gr = g.createLinearGradient(0, 0, w, 0); gr.addColorStop(0, "#F7A6C0"); gr.addColorStop(1, "#E27396"); return gr; }, { barWidth: 3, gap: 1.5, gain });
  }

  function toggleSet(set, key, btn) {
    if (set.has(key)) set.delete(key); else set.add(key);
    btn.setAttribute("aria-pressed", String(set.has(key)));
    applyMix();
    if (mode !== "stems") setMode("stems");
  }

  function findLivePatch(patchId, genre) {
    const sets = library.instruments.filter((e) => e.patches.some((p) => p.id === patchId));
    const own = sets.find((e) => e.genre === genre) || sets[0];       // the song's own genre first: Dream Rhodes differs from genre to genre
    return own ? { setId: own.id, patchId } : null;
  }
  function playThisPart(t, mine) {
    S.mute.add(t.key); t.m.setAttribute("aria-pressed", "true"); applyMix();
    if (mode !== "stems") setMode("stems");
    selectPatch(mine.setId, mine.patchId);
    $("#mixer-note").textContent = `${t.t.name} is muted. Your keyboard now plays it: open the Play screen to see the keys.`;
  }

  function setMode(m) {
    if (m === mode) return;
    mode = m;
    $("#mode-master").setAttribute("aria-pressed", String(m === "master"));
    $("#mode-stems").setAttribute("aria-pressed", String(m === "stems"));
    if (S) {
      applyMode();
      const was = S.playing, at = position();
      if (was) startSources(at);           // the sources differ between the two modes
      $("#mixer-note").textContent = m === "stems"
        ? `Stems are the unmastered mix, raised ${(S.song.stems_gain_db || 0).toFixed(1)} dB to match the master.`
        : "Switch to Stems to mute, solo and balance the parts.";
    }
  }

  function stopSources() {
    S.gen++;
    for (const s of S.sources) { try { s.stop(); } catch (e) { /* already stopped */ } s.disconnect(); }
    S.sources = [];
  }
  function startSources(offset) {
    stopSources();
    const gen = S.gen;
    const t0 = ctx.currentTime + 0.05;
    if (S.loopOn && S.loop && (offset < S.loop.start || offset >= S.loop.end)) offset = S.loop.start;
    const list = mode === "master" ? [[S.master, S.masterGain]] : S.tracks.map((t) => [t.buf, t.gain]);
    list.forEach(([buf, node], i) => {
      const src = ctx.createBufferSource();
      src.buffer = buf; src.connect(node);
      if (S.loopOn && S.loop) { src.loop = true; src.loopStart = S.loop.start; src.loopEnd = S.loop.end; }
      if (i === 0) src.onended = () => { if (gen === S.gen && S.playing) { S.playing = false; S.offset = 0; updatePlayButton(); } };
      src.start(t0, offset);
      S.sources.push(src);
    });
    S.startedAt = t0; S.offset = offset; S.playing = true;
    updatePlayButton();
  }
  function position() {
    if (!S) return 0;
    if (!S.playing) return S.offset;
    let t = S.offset + Math.max(ctx.currentTime - S.startedAt, 0);
    if (S.loopOn && S.loop && t >= S.loop.end) {
      const L = S.loop.end - S.loop.start;
      t = S.loop.start + ((t - S.loop.start) % L);
    }
    return Math.min(t, S.duration);
  }
  function togglePlay() {
    if (!S) return;
    if (ctx.state !== "running") ctx.resume();
    if (S.playing) { S.offset = position(); stopSources(); S.playing = false; updatePlayButton(); }
    else startSources(S.offset >= S.duration - 0.05 ? 0 : S.offset);
  }
  function stopPlayback(reset) {
    if (!S) return;
    if (S.playing) { stopSources(); S.playing = false; }
    if (reset) S.offset = 0;
    updatePlayButton();
  }
  function seek(t) {
    if (!S) return;
    t = clamp(t, 0, S.duration - 0.05);
    if (S.loopOn) setLoopAround(t);
    if (S.playing) startSources(t); else { S.offset = t; updateTime(t); }
  }
  function sectionAt(t) {
    const sj = S.song, spb = 240 / sj.bpm;
    let idx = 0;
    sj.sections.forEach((s, i) => { if (t >= s.start_s - 0.001) idx = i; });
    const s = sj.sections[idx];
    return { idx, start: s.start_s, end: Math.min(s.start_s + s.bars * spb, S.duration) };
  }
  function setLoopAround(t) {
    const s = sectionAt(t);
    S.loop = { start: s.start, end: s.end };
  }
  function seekSection(i) {
    const s = S.song.sections[i];
    seek(s.start_s);
  }
  function setLoopOn(on) {
    if (!S) return;
    const here = position();
    S.loopOn = on;
    if (on) setLoopAround(here);
    // change the loop of the sources that are already playing, and count the time from here on
    if (S.playing) {
      S.offset = here; S.startedAt = ctx.currentTime;
      for (const src of S.sources) {
        if (on) { src.loopStart = S.loop.start; src.loopEnd = S.loop.end; src.loop = true; } else src.loop = false;
      }
    }
  }
  function updatePlayButton() {
    const b = $("#t-play");
    b.replaceChildren(icon(S && S.playing ? "pause" : "play"));
    b.setAttribute("aria-label", S && S.playing ? "Pause" : "Play");
  }
  function updateTime(t) {
    $("#t-time").textContent = `${fmtTime(t)} / ${fmtTime(S ? S.duration : 0)}`;
  }

  // ------------------------------------------------------------------------------------------ UI loop
  function level(an, data) {
    an.getFloatTimeDomainData(data);
    let m = 0;
    for (let i = 0; i < data.length; i++) { const v = Math.abs(data[i]); if (v > m) m = v; }
    return m;
  }
  const mdata = new Float32Array(2048);
  let heroGlow = 0;
  function frame() {
    requestAnimationFrame(frame);
    if (document.hidden) return;
    let lvl;
    if (screen === "play") lvl = scope.draw(); else lvl = level(masterAnalyser, mdata);
    $("#meter").style.width = clamp(lvl * 160, 0, 100) + "%";
    if (screen === "play") {                            // the photo's glow follows the loudness
      heroGlow += (clamp(lvl * 5, 0, 1) - heroGlow) * 0.2;
      $("#hero").style.setProperty("--glow", heroGlow.toFixed(3));
    }
    if (screen !== "songs" || !S) return;
    const t = position();
    updateTime(t);
    const cur = sectionAt(t);
    if (S.shadeIdx !== cur.idx) {
      S.shadeIdx = cur.idx;
      S.secEls.forEach((e, i) => e.classList.toggle("current", i === cur.idx));
      const [a, b] = S.spans[cur.idx];
      S.shade.style.left = (100 * a / S.duration) + "%"; S.shade.style.width = (100 * (b - a) / S.duration) + "%";
    }
    const pct = clamp(100 * t / S.duration, 0, 100);
    S.playhead.style.left = pct + "%";
    $("#wave-played").style.clipPath = `inset(0 ${(100 - pct).toFixed(2)}% 0 0)`;
    if (S.mixEl) S.mixEl.style.setProperty("--prog", pct.toFixed(2) + "%");
    const bar = Math.floor(t * S.song.bpm / 240);
    if (S.lastBar !== bar) {
      if (S.barEls[S.lastBar]) S.barEls[S.lastBar].classList.remove("now-bar");
      if (S.barEls[bar]) S.barEls[bar].classList.add("now-bar");
      S.lastBar = bar;
    }
    if (mode === "stems") for (const tr of S.tracks) tr.meter.style.width = clamp(level(tr.an, tr.data) * 140, 0, 100) + "%";
  }

  // ------------------------------------------------------------------------------------------ wiring
  function bindUi() {
    for (const t of document.querySelectorAll("#tabs button")) t.addEventListener("click", () => showScreen(t.dataset.screen));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#credits").open) $("#credits").close(); });
    $("#midi-btn").addEventListener("click", connectMidi);
    $("#master-vol").addEventListener("input", (e) => setMasterVolume(+e.target.value));
    $("#vel").addEventListener("input", (e) => store.set("vel", +e.target.value));
    $("#tr").addEventListener("input", () => allOff());
    $("#panic").addEventListener("click", allOff);
    $("#fx-reset").addEventListener("click", resetControls);
    $("#step-prev").addEventListener("click", () => stepPatch(-1)); $("#step-next").addEventListener("click", () => stepPatch(1));
    $("#t-play").addEventListener("click", togglePlay);
    $("#t-stop").addEventListener("click", () => stopPlayback(true));
    $("#mode-master").addEventListener("click", () => setMode("master"));
    $("#mode-stems").addEventListener("click", () => setMode("stems"));
    $("#loop-on").addEventListener("change", (e) => setLoopOn(e.target.checked));
    const wave = $("#wave"), hover = $("#hover-line");
    const at = (e) => { const r = wave.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1); };
    wave.addEventListener("pointermove", (e) => { if (!S) return; const f = at(e); hover.style.display = "block"; hover.style.left = (f * 100) + "%"; $("#hover-time").textContent = fmtTime(f * S.duration); });
    wave.addEventListener("pointerleave", () => { hover.style.display = "none"; });
    wave.addEventListener("click", (e) => { if (S) seek(at(e) * S.duration); });
    V.watchSize($("#wave-base"), drawSongWaves);
    const v = store.get("vel", 90); $("#vel").value = v; $("#vel").dispatchEvent(new Event("input"));
    paintDeck();
    bindKeys();
    if (navigator.requestMIDIAccess && navigator.permissions && navigator.permissions.query) {
      navigator.permissions.query({ name: "midi" }).then((p) => { if (p.state === "granted") connectMidi(); }).catch(() => {});
    }
  }

  window.CatchyApp = { boot, get state() { return { ctx, S, current, mode, screen, sustain }; }, noteOn, noteOff, onMidi, openSong, selectPatch, togglePlay, seek, setMode, showScreen };
  boot();
})();
