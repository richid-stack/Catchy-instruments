"use strict";
/* What the desktop app knows about sounds: where the songs and instrument sets are, which file a web address points to,
 * and how to add the zips that package.py makes. No Electron in here, so that it can be tested with plain Node. */
const fs = require("fs");
const path = require("path");

const PACK_FORMAT = "catchy-player-pack/1";
const KINDS = ["songs", "instruments"];

const isDir = (p) => { try { return fs.statSync(p).isDirectory(); } catch (e) { return false; } };
const isFile = (p) => { try { return fs.statSync(p).isFile(); } catch (e) { return false; } };
const readJson = (p) => JSON.parse(fs.readFileSync(p, "utf8").replace(/^﻿/, ""));

/** A sounds folder may be the pack itself or hold the unzipped "Catchy-Player" folder: both count. */
function expandRoots(roots) {
  const out = [];
  for (const r of roots) {
    if (!r || !isDir(r)) continue;
    for (const c of [r, path.join(r, "Catchy-Player")]) {
      if (isDir(c) && !out.includes(c) && KINDS.some((k) => isDir(path.join(c, k)))) out.push(c);
    }
  }
  return out;
}

function subdirs(p) {
  try { return fs.readdirSync(p, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort(); } catch (e) { return []; }
}

/** The library of one pack folder, read from the song.json and instrument.json files in it (same fields as player/library.py). */
function scanLibrary(root) {
  const lib = { format: PACK_FORMAT, songs: [], instruments: [] };
  for (const d of subdirs(path.join(root, "songs"))) {
    const p = path.join(root, "songs", d, "song.json");
    if (!isFile(p)) continue;
    try {
      const s = readJson(p);
      lib.songs.push({ id: s.id, title: s.title, genre: s.genre || "", bpm: s.bpm, key: s.key, seconds: s.seconds, path: `songs/${d}/song.json` });
    } catch (e) { /* a broken song file is left out, the rest still plays */ }
  }
  for (const d of subdirs(path.join(root, "instruments"))) {
    const p = path.join(root, "instruments", d, "instrument.json");
    if (!isFile(p)) continue;
    try {
      const m = readJson(p);
      lib.instruments.push({ id: m.id, name: m.name, genre: m.genre || "", path: `instruments/${d}/instrument.json`, patches: m.listed || [] });
    } catch (e) { /* same */ }
  }
  return lib;
}

/** Several pack folders as one library; the first folder that has an id keeps it. */
function mergedLibrary(roots) {
  const lib = { format: PACK_FORMAT, songs: [], instruments: [] };
  const seen = { songs: new Set(), instruments: new Set() };
  for (const r of expandRoots(roots)) {
    const one = scanLibrary(r);
    for (const k of KINDS) for (const e of one[k]) if (!seen[k].has(e.id)) { seen[k].add(e.id); lib[k].push(e); }
  }
  return lib;
}

/** The file on disk that a web path stands for, or null. Sounds come from the pack folders (only under songs/ and instruments/),
 *  everything else from the app's own folder. Anything that could leave those folders is refused. */
function resolveFile(roots, appDir, rel) {
  if (typeof rel !== "string" || rel.includes("\0") || rel.includes("\\")) return null;
  const parts = rel.split("/").filter((s) => s !== "");
  if (!parts.length || parts.some((s) => s === ".." || s === ".")) return null;
  const bases = KINDS.includes(parts[0]) ? expandRoots(roots) : [appDir];
  for (const base of bases) {
    const full = path.resolve(base, ...parts);
    if (full.startsWith(path.resolve(base) + path.sep) && isFile(full)) return full;
  }
  return null;
}

/** Unpack the songs/ and instruments/ files of a Catchy zip into dest. The app files and launchers in it are skipped.
 *  Returns the number of files written. */
function importZip(zipPath, dest, AdmZip) {
  const Zip = AdmZip || require("adm-zip");
  const zip = new Zip(zipPath);
  const base = path.resolve(dest);
  let n = 0;
  for (const e of zip.getEntries()) {
    if (e.isDirectory) continue;
    const m = /^(?:[^/]+\/)?((?:songs|instruments)\/.+)$/.exec(e.entryName.replace(/\\/g, "/"));
    if (!m) continue;
    const rel = m[1];
    if (rel.split("/").some((s) => s === ".." || s === "." || s === "")) continue;
    const target = path.resolve(base, rel);
    if (!target.startsWith(base + path.sep)) continue;
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, e.getData());
    n++;
  }
  return n;
}

module.exports = { PACK_FORMAT, expandRoots, scanLibrary, mergedLibrary, resolveFile, importZip };
