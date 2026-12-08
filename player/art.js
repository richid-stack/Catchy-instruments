/* Catchy Player: generated artwork. Soft, silky paintings made from noise, one for every instrument, set and song, so the screens do not
 * all lean on photographs. Nothing is downloaded: each picture is drawn here from its name (the same name always gives the same picture),
 * in the colours of its genre, with a little film grain on top.
 *
 *   CatchyArt.url("afrobeat/Rhodes", { genre: "Afrobeat", style: "silk", w: 360, h: 170 })  ->  a data: address for a background-image
 */
(function (root) {
  "use strict";

  // five colour stops per genre, dark to light: the first is the shadow, the last the highlight
  const PALETTES = {
    afrobeat: ["#2a1208", "#8c3a12", "#e48a1c", "#f8cb5c", "#1f7a74"],
    amapiano: ["#140a30", "#3b1d92", "#8d47ea", "#f480d2", "#3ac8ea"],
    rnb: ["#26091d", "#8f1d5b", "#e4507e", "#ff9b74", "#ffd3b5"],
    trap: ["#08080f", "#1d1363", "#6b2cdb", "#ff3f9b", "#23e0ff"],
    drill: ["#06090e", "#1b2d3f", "#41708f", "#aacadd", "#d94b4b"],
    shared: ["#101015", "#3c3c4b", "#7b7b95", "#d3d3e2", "#e27396"],
  };
  const genreKey = (g) => { let k = String(g || "").toLowerCase().replace(/[^a-z]/g, ""); if (k === "rb") k = "rnb"; return PALETTES[k] ? k : "shared"; };
  const rgb = (hex) => [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];

  function hash(str) { let h = 2166136261 >>> 0; for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; } return h >>> 0; }
  function rng(seed) { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

  // smooth value noise on a lattice, then layers of it
  function noiseFn(seed) {
    const r = rng(seed), N = 256, tab = new Float32Array(N * N);
    for (let i = 0; i < tab.length; i++) tab[i] = r();
    const at = (x, y) => tab[((y & 255) << 8) | (x & 255)];
    const fade = (t) => t * t * t * (t * (t * 6 - 15) + 10);
    return (x, y) => {
      const xi = Math.floor(x), yi = Math.floor(y), fx = fade(x - xi), fy = fade(y - yi);
      const a = at(xi, yi), b = at(xi + 1, yi), c = at(xi, yi + 1), d = at(xi + 1, yi + 1);
      return (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy;
    };
  }
  const fbm = (n, x, y, oct, decay) => { let s = 0, amp = 1, f = 1, tot = 0; for (let i = 0; i < oct; i++) { s += amp * n(x * f, y * f); tot += amp; amp *= decay || 0.5; f *= 2.03; } return s / tot; };

  function ramp(stops, t) {                                      // a colour along the five stops, t from 0 to 1
    t = Math.max(0, Math.min(1, t)) * (stops.length - 1);
    const i = Math.min(stops.length - 2, Math.floor(t)), f = t - i, a = stops[i], b = stops[i + 1];
    return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
  }

  /**
   * Draw a picture into a canvas.
   * opts: genre (picks the colours), style "silk" (satin folds, lit from the corner) or "glow" (soft grainy colour), w, h (pixels), grain (0 to 1)
   */
  function draw(canvas, seed, opts) {
    opts = opts || {};
    const W = opts.w || 360, H = opts.h || 170, style = opts.style || "silk";
    const h = hash(String(seed) + "|" + style), r = rng(h);
    const base = PALETTES[genreKey(opts.genre)].map(rgb);
    const rot = Math.floor(r() * 3);                                   // which end of the palette leads: the same genre looks different from one picture to the next
    const pal = [base[0], ...[1, 2, 3, 4].map((i) => base[1 + ((i - 1 + rot) % 4)])];
    const fw = Math.max(24, Math.round(W / (style === "silk" ? 3 : 4))), fh = Math.max(16, Math.round(H / (style === "silk" ? 3 : 4)));
    const silk = style === "silk";
    const n = noiseFn(h), sc = silk ? 0.5 + r() * 0.45 : 0.55 + r() * 0.5, ox = r() * 40, oy = r() * 40, warp = silk ? 1.5 + r() * 1.5 : 1.6 + r() * 1.4;
    const dc = silk ? 0.3 : 0.34;                                      // silk keeps only the broad folds; glow keeps more detail
    const asp = W / H;
    const height = new Float32Array(fw * fh), tone = new Float32Array(fw * fh);
    for (let y = 0; y < fh; y++) {
      for (let x = 0; x < fw; x++) {
        const u = (x / fw) * sc * asp + ox, v = (y / fh) * sc + oy;
        const qx = fbm(n, u, v, 3, dc), qy = fbm(n, u + 5.2, v + 1.3, 3, dc);
        const rx = fbm(n, u + warp * qx + 1.7, v + warp * qy + 9.2, 3, dc), ry = fbm(n, u + warp * qx + 8.3, v + warp * qy + 2.8, 3, dc);
        const f = fbm(n, u + warp * rx, v + warp * ry, 3, dc);
        height[y * fw + x] = f;
        tone[y * fw + x] = Math.max(0, Math.min(1, ((0.5 * f + 0.3 * rx + 0.2 * qx) - 0.5) * (silk ? 3.2 : 2.8) + 0.5));
      }
    }
    const small = document.createElement("canvas");
    small.width = fw; small.height = fh;
    const sg = small.getContext("2d"), img = sg.createImageData(fw, fh), px = img.data;
    const lx = -0.55, ly = -0.65, lz = 0.52;                           // the light comes from the top left
    for (let y = 0; y < fh; y++) {
      for (let x = 0; x < fw; x++) {
        const i = y * fw + x;
        let t = tone[i], shade = 1, spec = 0;
        if (style === "silk") {
          const hx = height[y * fw + Math.min(fw - 1, x + 2)] - height[y * fw + Math.max(0, x - 2)];
          const hy = height[Math.min(fh - 1, y + 2) * fw + x] - height[Math.max(0, y - 2) * fw + x];
          let nx = -hx * 60, ny = -hy * 60, nz = 1;
          const len = Math.hypot(nx, ny, nz); nx /= len; ny /= len; nz /= len;
          const d = Math.max(0, nx * lx + ny * ly + nz * lz) / 0.52;
          shade = 0.45 + 0.7 * Math.min(1.5, d);
          const hv = lx + 0, hz = lz + 1, hl = Math.hypot(hv, ly, hz);
          spec = Math.pow(Math.max(0, (nx * hv + ny * ly + nz * hz) / hl), 14) * 0.3;
        } else {
          t = Math.pow(t, 0.9);
          shade = 0.9 + 0.35 * (1 - Math.abs(t - 0.5) * 2);
        }
        const c = ramp(pal, t);
        px[i * 4] = Math.min(255, c[0] * shade + spec * 255);
        px[i * 4 + 1] = Math.min(255, c[1] * shade + spec * 235);
        px[i * 4 + 2] = Math.min(255, c[2] * shade + spec * 225);
        px[i * 4 + 3] = 255;
      }
    }
    sg.putImageData(img, 0, 0);
    canvas.width = W; canvas.height = H;
    const g = canvas.getContext("2d");
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
    g.drawImage(small, 0, 0, W, H);
    // film grain, and a soft vignette so the corners sit back
    const grain = (opts.grain === undefined ? (style === "glow" ? 0.9 : 0.5) : opts.grain) * 26;
    const out = g.getImageData(0, 0, W, H), d = out.data, gr = rng(h ^ 0x9e3779b9);
    for (let i = 0; i < d.length; i += 4) {
      const k = (gr() - 0.5) * grain;
      d[i] += k; d[i + 1] += k; d[i + 2] += k;
    }
    g.putImageData(out, 0, 0);
    const vg = g.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.35, W / 2, H / 2, Math.hypot(W, H) * 0.62);
    vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, "rgba(0,0,0,0.38)");
    g.fillStyle = vg; g.fillRect(0, 0, W, H);
    return canvas;
  }

  const cache = new Map();
  /** A data: address of the picture (made once per name and size). */
  function url(seed, opts) {
    opts = opts || {};
    const key = [seed, opts.genre || "", opts.style || "silk", opts.w || 360, opts.h || 170].join("|");
    let u = cache.get(key);
    if (!u) {
      u = draw(document.createElement("canvas"), seed, opts).toDataURL("image/jpeg", 0.86);
      cache.set(key, u);
    }
    return u;
  }
  // soft grainy colour suits drums and bass, satin folds suit the rest
  const styleOf = (type) => (/drum|bass/i.test(String(type || "")) ? "glow" : "silk");

  root.CatchyArt = { draw, url, styleOf, PALETTES, genreKey };
})(window);
