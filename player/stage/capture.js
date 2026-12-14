#!/usr/bin/env node
/* Records a playing video: opens the real Catchy Player in a headless Chromium (a pack folder next to it), draws the stage over it
 * (stage.js) one frame at a time and pipes the pictures, with the audio, into ffmpeg.
 *
 *   node player/stage/capture.js --perf <folder>/perf.json --audio <folder>/audio.wav --pack <pack folder> --out <folder>/video.mp4
 *        [--width 1080] [--height 1920] [--frames 90] [--first 0] [--png <file>]   (--frames and --first make a short test; --png saves one frame)
 *
 * The pack folder holds instruments/<id>/ and library.json (player/build_pack.py). Playwright must be installed (npm i playwright).
 * Frames are taken one by one, not in real time, so the picture is exact whatever the speed of the machine.
 */
"use strict";
const fs = require("fs");
const path = require("path");
const http = require("http");
const { spawn } = require("child_process");
const { chromium } = require("playwright");

const arg = (name, def) => { const i = process.argv.indexOf("--" + name); return i < 0 ? def : process.argv[i + 1]; };
const perfPath = arg("perf"), audioPath = arg("audio"), packDir = arg("pack"), outPath = arg("out");
const width = +arg("width", 1080), height = +arg("height", 1920);
const first = +arg("first", 0), limit = +arg("frames", 0), pngOut = arg("png", "");
if (!perfPath || !packDir || (!outPath && !pngOut) || (outPath && !audioPath)) { console.error("usage: see the top of this file"); process.exit(2); }

const PLAYER = path.resolve(__dirname, "..");
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".woff2": "font/woff2", ".ogg": "audio/ogg", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp" };

function serve() {
  // the player's own files, and the pack folder for instruments/, songs/ and library.json
  const server = http.createServer((req, res) => {
    const url = decodeURIComponent(req.url.split("?")[0]);
    const rel = url === "/" ? "/index.html" : url;
    const inPack = /^\/(instruments|songs)\//.test(rel) || rel === "/library.json";
    const base = inPack ? packDir : PLAYER;
    const file = path.resolve(base, "." + rel);
    if (!file.startsWith(path.resolve(base) + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server)));
}

(async () => {
  const perf = JSON.parse(fs.readFileSync(perfPath, "utf8"));
  const server = await serve();
  const url = `http://127.0.0.1:${server.address().port}/index.html`;
  const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
  page.on("pageerror", (e) => console.error("page error:", String(e).slice(0, 300)));
  await page.goto(url);
  await page.waitForSelector("#start-btn:not([hidden])", { timeout: 60000 });
  await page.click("#start-btn");
  // wait until the sounds are loaded and the first one is shown
  await page.waitForFunction(() => document.getElementById("load").hidden && document.getElementById("now-name").textContent.trim() !== "No sound loaded", null, { timeout: 180000 });
  await page.waitForTimeout(1500);
  await page.evaluate(() => document.fonts.ready);
  // the picture is drawn by hand from here: stop the player's own animation loop so that it does not draw over it
  await page.evaluate(() => { window.requestAnimationFrame = () => 0; });
  await page.addScriptTag({ path: path.join(__dirname, "stage.js") });
  const geo = await page.evaluate((p) => window.Stage.init(p), perf);
  console.log("stage:", JSON.stringify(geo));

  const total = Math.ceil(perf.duration * perf.fps);
  const from = first, to = limit ? Math.min(total, from + limit) : total;
  if (pngOut) {
    await page.evaluate((k) => window.Stage.frame(k), from);
    await page.screenshot({ path: pngOut });
    const probe = arg("probe", "");   // "x,y": list what the page stacks at that point (for debugging the layout)
    if (probe) {
      const [px, py] = probe.split(",").map(Number);
      const stack = await page.evaluate(([x, y]) => document.elementsFromPoint(x, y).slice(0, 6).map((e) => {
        const c = getComputedStyle(e);
        return `${e.tagName.toLowerCase()}${e.id ? "#" + e.id : ""}.${[...e.classList].join(".")} z=${c.zIndex} border=${c.borderTopWidth} ${c.borderTopColor} outline=${c.outlineWidth} ${c.outlineColor} shadow=${c.boxShadow.slice(0, 60)}`;
      }), [px, py]);
      console.log(stack.join("\n"));
    }
    await browser.close(); server.close();
    console.log("wrote", pngOut);
    return;
  }
  const args = ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(perf.fps), "-c:v", "mjpeg", "-i", "-"];
  if (from > 0) args.push("-ss", String(from / perf.fps));
  args.push("-i", audioPath, "-map", "0:v", "-map", "1:a");
  args.push("-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", String((to - from) / perf.fps), "-movflags", "+faststart", outPath);
  const ff = spawn("ffmpeg", args, { stdio: ["pipe", "inherit", "inherit"] });
  const done = new Promise((ok) => ff.on("close", ok));
  const t0 = Date.now();
  for (let k = from; k < to; k++) {
    await page.evaluate((i) => window.Stage.frame(i), k);
    const buf = await page.screenshot({ type: "jpeg", quality: 92 });
    if (!ff.stdin.write(buf)) await new Promise((ok) => ff.stdin.once("drain", ok));
    if ((k - from) % 100 === 0) console.log(`frame ${k - from} of ${to - from}  ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  }
  ff.stdin.end();
  await done;
  await browser.close(); server.close();
  console.log("wrote", outPath);
})().catch((e) => { console.error(e); process.exit(1); });
