"use strict";
/* Starts the real desktop app (needs a display: xvfb-run -a node test/smoke.js) and uses it like a person would.
 *   SMOKE_ZIPS = comma-separated Catchy zips (as made by player/package.py), SMOKE_SHOTS = folder for screenshots (optional),
 *   SMOKE_BUILT = the "resources" folder of a built app (e.g. dist/win-unpacked/resources): runs its app.asar and files instead of the source
 * 1. an empty sounds folder: the page says so; "Add sound zips…" imports the zips and the player opens by itself
 * 2. a sounds folder that has sounds: the player opens by itself, a sound loads, keys play, a song loads, the mixer shows
 */
const { _electron: electron } = require("playwright");
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const ROOT = path.join(__dirname, "..");
const zips = (process.env.SMOKE_ZIPS || "").split(",").filter(Boolean);
const shots = process.env.SMOKE_SHOTS || "";
const built = process.env.SMOKE_BUILT || "";
if (!zips.length) { console.error("Set SMOKE_ZIPS to one or more Catchy zips."); process.exit(2); }
if (shots) fs.mkdirSync(shots, { recursive: true });

async function launch(sounds) {
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), "catchy-ud-"));
  const app = await electron.launch({
    executablePath: require(path.join(ROOT, "node_modules", "electron")),
    args: [built ? path.join(built, "app.asar") : ROOT, "--no-sandbox", "--disable-gpu", "--disable-audio-output"],
    env: { ...process.env, CATCHY_SOUNDS: sounds, CATCHY_USER_DATA: userData, ...(built ? { CATCHY_RESOURCES: built } : {}) },
  });
  const page = await app.firstWindow();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  return { app, page, errors };
}
const shot = async (page, name) => { if (shots) await page.screenshot({ path: path.join(shots, name + ".png") }); };

(async () => {
  const empty = fs.mkdtempSync(path.join(os.tmpdir(), "catchy-sounds-"));

  // 1. nothing there yet
  let { app, page, errors } = await launch(empty);
  await page.waitForSelector("#import-btn:not([hidden])", { timeout: 20000 });
  assert.ok((await page.textContent("#start-state")).includes("no sounds yet"));
  assert.ok(await page.evaluate(() => typeof window.catchyDesktop.importZips === "function"));
  assert.strictEqual(await page.isHidden("#start-btn"), true);
  await shot(page, "1-no-sounds");
  await app.evaluate(({ dialog }, files) => {                      // the file dialog is a Windows window: answer it from here
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: files });
    dialog.showMessageBox = async () => ({ response: 0 });
  }, zips);
  await page.click("#import-btn");
  await page.waitForSelector("#screen-play:not([hidden])", { timeout: 60000 });
  assert.ok((await page.locator("#inst-select option").count()) >= 1);
  assert.ok(fs.existsSync(path.join(empty, "instruments")) && fs.existsSync(path.join(empty, "songs")));
  assert.ok(!fs.existsSync(path.join(empty, "index.html")));        // only sounds were taken from the zips
  await shot(page, "2-after-import");
  await app.close();

  // 2. sounds are there: it opens by itself and plays
  ({ app, page, errors } = await launch(empty));
  await page.waitForSelector("#screen-play:not([hidden])", { timeout: 30000 });
  const sets = await page.locator("#inst-select option").allTextContents();
  const patches = await page.locator("#patch-list li").count();
  assert.ok(patches >= 3, `patches: ${patches}`);
  await page.waitForFunction(() => document.querySelector("#now-name").textContent !== "No sound loaded", null, { timeout: 60000 });
  const sound = await page.textContent("#now-name");
  await page.waitForFunction(() => document.querySelector("#load").hidden, null, { timeout: 60000 });
  await page.keyboard.press("a");
  await page.waitForFunction(() => /[A-G]#?\d/.test(document.querySelector("#last-note").textContent), null, { timeout: 5000 });
  const note = await page.textContent("#last-note");
  await page.waitForTimeout(600);
  await shot(page, "3-play");
  await page.click("#tab-songs");
  await page.waitForSelector("#song-list li");
  await page.click("#song-list li >> nth=0");
  await page.waitForFunction(() => !document.querySelector("#t-play").disabled, null, { timeout: 60000 });
  await page.click("#mode-stems");
  const strips = await page.locator("#mixer > *").count();
  assert.ok(strips >= 3, `mixer strips: ${strips}`);
  await shot(page, "4-songs");
  const info = await page.evaluate(() => window.catchyDesktop.info());
  assert.strictEqual(info.soundsDir, empty);
  const real = errors.filter((e) => !/Autofill|DevTools/.test(e));
  assert.deepStrictEqual(real, [], "page errors: " + real.join(" | "));
  await app.close();
  console.log(JSON.stringify({ ok: true, sets, patches, sound, note, mixerStrips: strips, library: info.library }));
})().catch((e) => { console.error("SMOKE FAILED:", e && e.stack ? e.stack : e); process.exit(1); });
