"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const AdmZip = require("adm-zip");
const pack = require("../lib/pack");

function tmp() { return fs.mkdtempSync(path.join(os.tmpdir(), "catchy-desktop-")); }
function put(root, rel, data) {
  const p = path.join(root, ...rel.split("/"));
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, data);
  return p;
}
function song(root, id, title) {
  put(root, `songs/${id}/song.json`, JSON.stringify({ id, title, genre: "Afrobeat", bpm: 100, key: "Em", seconds: 90 }));
  put(root, `songs/${id}/master.ogg`, "ogg");
}
function inst(root, id, name) {
  put(root, `instruments/${id}/instrument.json`, JSON.stringify({ id, name, genre: "R&B", listed: [{ id: "a" }] }));
  put(root, `instruments/${id}/samples/x.ogg`, "ogg");
}

test("scanLibrary lists songs and instrument sets like player/library.py", () => {
  const r = tmp();
  song(r, "s1", "One"); inst(r, "i1", "Soft");
  put(r, "songs/broken/song.json", "{not json");
  const lib = pack.scanLibrary(r);
  assert.strictEqual(lib.format, "catchy-player-pack/1");
  assert.deepStrictEqual(lib.songs, [{ id: "s1", title: "One", genre: "Afrobeat", bpm: 100, key: "Em", seconds: 90, path: "songs/s1/song.json" }]);
  assert.deepStrictEqual(lib.instruments, [{ id: "i1", name: "Soft", genre: "R&B", path: "instruments/i1/instrument.json", patches: [{ id: "a" }] }]);
});

test("the library of an empty or missing folder is empty", () => {
  assert.deepStrictEqual(pack.mergedLibrary([tmp(), "/no/such/folder", ""]).songs, []);
});

test("an unzipped Catchy-Player folder inside the sounds folder counts, and the first folder keeps an id", () => {
  const a = tmp(), b = tmp();
  song(a, "s1", "From A");
  song(path.join(b, "Catchy-Player"), "s1", "From B"); song(path.join(b, "Catchy-Player"), "s2", "Two"); inst(path.join(b, "Catchy-Player"), "i1", "Soft");
  const lib = pack.mergedLibrary([a, b]);
  assert.deepStrictEqual(lib.songs.map((s) => [s.id, s.title]), [["s1", "From A"], ["s2", "Two"]]);
  assert.strictEqual(lib.instruments.length, 1);
});

test("resolveFile finds sounds in the pack folders and app files in the app folder, and nothing outside", () => {
  const r = tmp(), app = tmp(), secret = tmp();
  song(r, "s1", "One"); put(app, "index.html", "<html>"); put(app, "engine/worklet.js", "w"); put(secret, "x.txt", "secret");
  put(app, "songs/s9/song.json", "{}");                                    // an app folder never serves sounds
  assert.strictEqual(pack.resolveFile([r], app, "songs/s1/master.ogg"), path.join(r, "songs", "s1", "master.ogg"));
  assert.strictEqual(pack.resolveFile([r], app, "index.html"), path.join(app, "index.html"));
  assert.strictEqual(pack.resolveFile([r], app, "engine/worklet.js"), path.join(app, "engine", "worklet.js"));
  assert.strictEqual(pack.resolveFile([r], app, "songs/s9/song.json"), null);
  assert.strictEqual(pack.resolveFile([r], app, "songs/../../" + path.basename(secret) + "/x.txt"), null);
  assert.strictEqual(pack.resolveFile([r], app, "../" + path.basename(secret) + "/x.txt"), null);
  assert.strictEqual(pack.resolveFile([r], app, "songs/s1/../s1/master.ogg"), null);
  assert.strictEqual(pack.resolveFile([r], app, "songs\\s1\\master.ogg"), null);
  assert.strictEqual(pack.resolveFile([r], app, "songs/s1/master.ogg\0.png"), null);
  assert.strictEqual(pack.resolveFile([r], app, "songs/s1"), null);          // a folder is not a file
  assert.strictEqual(pack.resolveFile([r], app, ""), null);
});

test("importZip takes songs/ and instruments/ from a Catchy zip and leaves the app files and anything outside alone", () => {
  const z = new AdmZip();
  z.addFile("Catchy-Player/index.html", Buffer.from("app"));
  z.addFile("Catchy-Player/start-windows.bat", Buffer.from("bat"));
  z.addFile("Catchy-Player/songs/s1/song.json", Buffer.from(JSON.stringify({ id: "s1", title: "One", bpm: 90, key: "C", seconds: 60 })));
  z.addFile("Catchy-Player/songs/s1/stems/drums.ogg", Buffer.from("drums"));
  z.addFile("Catchy-Player/instruments/i1/instrument.json", Buffer.from(JSON.stringify({ id: "i1", name: "Soft" })));
  z.addFile("Catchy-Player/instruments/i1/rhodes.dream.sfz", Buffer.from("sfz"));
  z.addFile("Catchy-Player/songs/../../evil.txt", Buffer.from("evil"));
  z.addFile("Catchy-Player/songs/s2/../../../evil2.txt", Buffer.from("evil"));
  const base = tmp(), dest = path.join(base, "Sounds"), file = path.join(base, "a.zip");
  z.writeZip(file);
  const n = pack.importZip(file, dest);
  assert.ok(n >= 4);
  assert.ok(fs.existsSync(path.join(dest, "songs", "s1", "stems", "drums.ogg")));
  assert.ok(fs.existsSync(path.join(dest, "instruments", "i1", "rhodes.dream.sfz")));
  assert.ok(!fs.existsSync(path.join(dest, "index.html")));
  assert.ok(!fs.existsSync(path.join(dest, "start-windows.bat")));
  for (const f of ["evil.txt", "evil2.txt"]) {
    assert.ok(!fs.existsSync(path.join(base, f)) && !fs.existsSync(path.join(dest, f)) && !fs.existsSync(path.join(os.tmpdir(), f)), f);
  }
  const lib = pack.mergedLibrary([dest]);
  assert.strictEqual(lib.songs.length, 1);
  assert.strictEqual(lib.instruments.length, 1);
  assert.strictEqual(pack.importZip(file, dest), n);                         // adding the same zip again is harmless
});

test("a zip without sounds adds nothing", () => {
  const z = new AdmZip();
  z.addFile("readme.txt", Buffer.from("x"));
  const base = tmp(), file = path.join(base, "b.zip");
  z.writeZip(file);
  assert.strictEqual(pack.importZip(file, path.join(base, "Sounds")), 0);
});
