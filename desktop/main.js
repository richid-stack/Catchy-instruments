"use strict";
/* Catchy Player for the desktop: the browser player in its own window, with the sounds read from a folder on this computer.
 * Nothing leaves the computer: the page is served on 127.0.0.1 to this window only.
 *
 *   --selftest   start, load the page, check it, print the result as JSON (and write it to CATCHY_SELFTEST_OUT) and exit; used by the
 *                build on Windows, where a program like this prints nothing to the console
 *
 * Environment (for tests): CATCHY_EXPECT_SOUNDS = with --selftest, also require that bundled sounds are found, CATCHY_SOUNDS = the sounds folder to use, CATCHY_USER_DATA = the settings folder to use,
 * CATCHY_RESOURCES = the "resources" folder of a built app (to run its code and files with another Electron).
 */
const { app, BrowserWindow, Menu, dialog, shell, session, ipcMain } = require("electron");
const fs = require("fs");
const http = require("http");
const path = require("path");
const packlib = require("./lib/pack");

const NAME = "Catchy Player";
const SELFTEST = process.argv.includes("--selftest");
const RESOURCES = process.env.CATCHY_RESOURCES || process.resourcesPath || "";     // CATCHY_RESOURCES: test a built app's files with another Electron
const DEV = !app.isPackaged && !process.env.CATCHY_RESOURCES;

if (process.env.CATCHY_USER_DATA) app.setPath("userData", process.env.CATCHY_USER_DATA);

let win = null;
let server = null;
let origin = "";

// ------------------------------------------------------------------------------------------------ settings and folders
const settingsPath = () => path.join(app.getPath("userData"), "settings.json");

function loadSettings() {
  try { return JSON.parse(fs.readFileSync(settingsPath(), "utf8")); } catch (e) { return {}; }
}

function saveSettings(s) {
  try {
    fs.mkdirSync(path.dirname(settingsPath()), { recursive: true });
    fs.writeFileSync(settingsPath(), JSON.stringify(s, null, 2));
  } catch (e) { /* settings are a convenience */ }
}

/** Where the sounds live: the chosen folder, else Documents\Catchy Player\Sounds. */
function soundsDir() {
  if (process.env.CATCHY_SOUNDS) return process.env.CATCHY_SOUNDS;
  const s = loadSettings();
  if (s.soundsDir && fs.existsSync(s.soundsDir)) return s.soundsDir;
  return path.join(app.getPath("documents"), NAME, "Sounds");
}

/** Sounds that came inside the installer (a personal build) are read too. */
const bundledSounds = () => path.join(RESOURCES, "sounds");
const packRoots = () => [soundsDir(), bundledSounds()];
const appDir = () => (DEV ? path.join(__dirname, "..", "player") : path.join(RESOURCES, "player"));
const iconPath = () => (DEV ? path.join(__dirname, "build", "icon.png") : path.join(RESOURCES, "icon.png"));

function ensureSoundsDir() {
  try { fs.mkdirSync(soundsDir(), { recursive: true }); } catch (e) { /* the page says when there are no sounds */ }
}

// ------------------------------------------------------------------------------------------------ the local server
const MIME = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".ogg": "audio/ogg", ".mid": "audio/midi", ".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".woff2": "font/woff2",
  ".txt": "text/plain; charset=utf-8",
};

function handle(req, res) {
  try {
    const host = String(req.headers.host || "");
    const port = server.address().port;
    if (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) { res.writeHead(403); res.end(); return; }   // not a web page elsewhere
    if (req.method !== "GET" && req.method !== "HEAD") { res.writeHead(405); res.end(); return; }
    let rel = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
    if (rel === "/") rel = "/index.html";
    rel = rel.replace(/^\/+/, "");
    if (rel === "library.json") {
      const body = Buffer.from(JSON.stringify(packlib.mergedLibrary(packRoots())));
      res.writeHead(200, { "Content-Type": MIME[".json"], "Content-Length": body.length, "Cache-Control": "no-store" });
      res.end(req.method === "HEAD" ? undefined : body);
      return;
    }
    const file = packlib.resolveFile(packRoots(), appDir(), rel);
    if (!file) { res.writeHead(404); res.end(); return; }
    const size = fs.statSync(file).size;
    res.writeHead(200, { "Content-Type": MIME[path.extname(file).toLowerCase()] || "application/octet-stream", "Content-Length": size, "Cache-Control": "no-cache" });
    if (req.method === "HEAD") { res.end(); return; }
    fs.createReadStream(file).on("error", () => res.destroy()).pipe(res);
  } catch (e) {
    try { res.writeHead(400); res.end(); } catch (e2) { /* connection gone */ }
  }
}

function startServer() {
  return new Promise((resolve, reject) => {
    server = http.createServer(handle);
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => { origin = `http://127.0.0.1:${server.address().port}`; resolve(); });
  });
}

// ------------------------------------------------------------------------------------------------ actions
function describeLibrary() {
  const lib = packlib.mergedLibrary(packRoots());
  const n = (k, one, many) => `${lib[k].length} ${lib[k].length === 1 ? one : many}`;
  return `${n("songs", "song", "songs")} and ${n("instruments", "instrument set", "instrument sets")}`;
}

async function importZips() {
  const r = await dialog.showOpenDialog(win, {
    title: "Add sound zips", buttonLabel: "Add", properties: ["openFile", "multiSelections"],
    filters: [{ name: "Zip files", extensions: ["zip"] }],
  });
  if (r.canceled || !r.filePaths.length) return { added: 0 };
  ensureSoundsDir();
  let files = 0;
  const problems = [];
  for (const z of r.filePaths) {
    try { files += packlib.importZip(z, soundsDir()); } catch (e) { problems.push(`${path.basename(z)}: ${e.message}`); }
  }
  const lines = [files ? `Added ${files} files. The player now has ${describeLibrary()}.` : "Nothing was added: those zips hold no songs or instruments."];
  if (problems.length) lines.push("", "These could not be read:", ...problems);
  await dialog.showMessageBox(win, { type: problems.length ? "warning" : "info", title: NAME, message: lines[0], detail: lines.slice(1).join("\n") || undefined });
  if (files && win) win.webContents.reload();
  return { added: files };
}

async function chooseSounds() {
  const r = await dialog.showOpenDialog(win, { title: "Choose the folder with your sounds", properties: ["openDirectory", "createDirectory"], defaultPath: soundsDir() });
  if (r.canceled || !r.filePaths.length) return { changed: false };
  const s = loadSettings();
  s.soundsDir = r.filePaths[0];
  saveSettings(s);
  if (win) win.webContents.reload();
  return { changed: true };
}

async function openSounds() {
  ensureSoundsDir();
  const err = await shell.openPath(soundsDir());
  return { ok: !err, error: err || undefined };
}

function about() {
  dialog.showMessageBox(win, {
    type: "info", title: `About ${NAME}`, message: `${NAME} ${app.getVersion()}`,
    detail: `Plays the Catchy instruments with a MIDI keyboard, and the demo songs with a mixer.\n\nSounds folder:\n${soundsDir()}\n\nEverything stays on this computer.`,
  });
}

function buildMenu() {
  const template = [
    { label: "File", submenu: [
      { label: "Add sound zips…", accelerator: "CmdOrCtrl+O", click: importZips },
      { label: "Open sounds folder", click: openSounds },
      { label: "Choose a different sounds folder…", click: chooseSounds },
      { type: "separator" },
      { role: "quit", label: "Quit" },
    ] },
    { label: "View", submenu: [
      { role: "reload", label: "Reload" }, { role: "togglefullscreen", label: "Full screen" }, { type: "separator" },
      { role: "zoomIn" }, { role: "zoomOut" }, { role: "resetZoom" }, { type: "separator" }, { role: "toggleDevTools", label: "Developer tools" },
    ] },
    { label: "Help", submenu: [{ label: `About ${NAME}`, click: about }] },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ------------------------------------------------------------------------------------------------ window
function createWindow() {
  win = new BrowserWindow({
    width: 1280, height: 860, minWidth: 900, minHeight: 600, backgroundColor: "#12100E", title: NAME, icon: iconPath(), show: !SELFTEST,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true,
      autoplayPolicy: "no-user-gesture-required", spellcheck: false, backgroundThrottling: false,
    },
  });
  win.setMenuBarVisibility(true);
  win.webContents.on("will-navigate", (e, url) => { if (!url.startsWith(origin + "/")) e.preventDefault(); });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.on("closed", () => { win = null; });
  return win.loadURL(origin + "/");
}

/** Only this app's own page may use a MIDI keyboard, and nothing else is allowed. (Electron asks for "midiSysex" as well as "midi".) */
const ALLOWED = new Set(["midi", "midiSysex"]);

function setupPermissions() {
  const ours = (u) => typeof u === "string" && u.startsWith(origin);
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb, details) => cb(ALLOWED.has(permission) && ours(details && details.requestingUrl)));
  session.defaultSession.setPermissionCheckHandler((wc, permission, requestingOrigin) => ALLOWED.has(permission) && ours(requestingOrigin));
}

async function selftest() {
  const out = { ok: false, version: app.getVersion(), platform: process.platform, checks: {} };
  try {
    const lib = await win.webContents.executeJavaScript("fetch('/library.json').then(r => r.json())");
    out.checks.library = !!lib && lib.format === packlib.PACK_FORMAT;
    out.counts = { songs: lib && lib.songs ? lib.songs.length : 0, instruments: lib && lib.instruments ? lib.instruments.length : 0 };
    if (process.env.CATCHY_EXPECT_SOUNDS) {          // a build that carries the sounds inside: they must be found, and their files served
      out.checks.bundledSounds = out.counts.songs > 0 && out.counts.instruments > 0;
      const first = [...(lib.songs || []), ...(lib.instruments || [])].map((e) => e.path);
      out.checks.soundFilesServed = first.length > 0 && (await Promise.all(first.map((p) => win.webContents.executeJavaScript(`fetch(${JSON.stringify("/" + p)}).then(r => r.ok)`)))).every(Boolean);
    }
    out.checks.title = (await win.webContents.executeJavaScript("document.title")) === "Catchy Player";
    out.checks.bridge = await win.webContents.executeJavaScript("typeof window.catchyDesktop === 'object' && typeof window.catchyDesktop.importZips === 'function'");
    out.checks.worklet = await win.webContents.executeJavaScript("fetch('/engine/worklet.js').then(r => r.ok)");
    out.checks.soundsFolder = fs.existsSync(soundsDir());
    out.checks.blockedOutside = await win.webContents.executeJavaScript("fetch('/songs/../../etc/passwd').then(r => r.status !== 200)");
    out.ok = Object.values(out.checks).every(Boolean);
  } catch (e) {
    out.error = String(e && e.message ? e.message : e);
  }
  const line = "SELFTEST " + JSON.stringify(out);
  console.log(line);
  if (process.env.CATCHY_SELFTEST_OUT) { try { fs.writeFileSync(process.env.CATCHY_SELFTEST_OUT, line + "\n"); } catch (e) { /* the exit code still tells */ } }
  app.exit(out.ok ? 0 : 1);
}

// ------------------------------------------------------------------------------------------------ start
if (!SELFTEST && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.whenReady().then(async () => {
    ipcMain.handle("desktop:import-zips", importZips);
    ipcMain.handle("desktop:choose-sounds", chooseSounds);
    ipcMain.handle("desktop:open-sounds", openSounds);
    ipcMain.handle("desktop:info", () => ({ version: app.getVersion(), soundsDir: soundsDir(), library: describeLibrary() }));
    ensureSoundsDir();
    await startServer();
    setupPermissions();
    buildMenu();
    await createWindow();
    if (SELFTEST) await selftest();
  }).catch((e) => {
    dialog.showErrorBox(NAME, String(e && e.stack ? e.stack : e));
    app.exit(1);
  });
  app.on("window-all-closed", () => app.quit());
}
