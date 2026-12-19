/* The stage: a playing video drawn over the real Catchy Player.
 *
 * The player (index.html, with a pack loaded) shows its own header, hero, sound controls and deck. This file adds, in the space between
 * the controls and the deck, a canvas with the notes falling onto a large keyboard and two hands playing it, and it sets the player's
 * own indicators (the last note, the MIDI light, the sustain light, the dynamics, the small keyboard in the deck, the scope in the
 * hero) for the frame being drawn. Nothing here runs on its own: capture.js calls Stage.frame(k) for k = 0, 1, 2 ... and takes a picture.
 *
 *   Stage.init(perf)   perf.json from instrument-builder/playing_video.py
 *   Stage.frame(k)     draw frame k (time k / fps)
 *
 * The keyboard is the player's own: ivory keys with rounded ends, the black keys as dark dots in a row above, played keys glowing pink.
 * Bars: pink for the right hand, amber for the left, the player's two colours.
 */
(function () {
  "use strict";
  const C = { pink: "#E27396", pink2: "#F28FB0", amber: "#E8A33D", ivory: "#F5EEE3", dim: "#7A7A84", text: "#F2F2F4", bg: "#0F0F11" };
  const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const isBlack = (k) => [1, 3, 6, 8, 10].includes(k % 12);
  const noteName = (k) => NAMES[k % 12] + (Math.floor(k / 12) - 1);
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const smooth = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
  const lerp = (a, b, t) => a + (b - a) * t;

  let P, cv, g, W, H, kw, yk, keyLen, whites, wIndex, speed, hands, notesByHand, started = false, H3 = null, layer = null, only3D = null, noHands = false;
  const SPEED = 300;                                  // px per second the bars fall
  const HAND_COLORS = { R: [C.pink2, C.pink], L: ["#F4C46B", C.amber] };

  // ------------------------------------------------------------------------------------------------ geometry
  function xOf(k) {
    if (isBlack(k)) return (wIndex.get(k - 1) + 1) * kw;
    return (wIndex.get(k) + 0.5) * kw;
  }

  // ------------------------------------------------------------------------------------------------ hands: where each hand is and what each finger does
  // Finger slots run -2 .. 2 across the hand (left to right on the screen). For the right hand slot -2 is the thumb, for the left hand it is the little finger.
  const FINGER = { // visible length from the knuckle (in keys), width at the base and at the tip (in keys), and how far below the knuckle line the knuckle sits (in keys)
    thumb:  { len: 2.3, w0: 1.00, w1: 0.80, dy: 1.55 },
    index:  { len: 3.05, w0: 0.88, w1: 0.70, dy: 0.12 },
    middle: { len: 3.30, w0: 0.90, w1: 0.70, dy: -0.04 },
    ring:   { len: 3.00, w0: 0.86, w1: 0.68, dy: 0.14 },
    pinky:  { len: 2.35, w0: 0.74, w1: 0.60, dy: 0.55 },
  };
  const ORDER_R = ["thumb", "index", "middle", "ring", "pinky"];      // slots -2 .. 2 for the right hand
  const ORDER_L = ["pinky", "ring", "middle", "index", "thumb"];      // slots -2 .. 2 for the left hand

  // Fingering and hand movement come from fingering.js: which finger plays every note (n.slot, n.finger), and where the hand is over time (a glide that
  // starts early and arrives before the notes). The hand is sampled every 1/120 s here.
  function buildHand(side) {
    const ns = P.notes.filter((n) => n.hand === side).sort((a, b) => a.t - b.t);
    const order = side === "R" ? ORDER_R : ORDER_L;
    const plan = Fingering.plan(ns, { pos: (k) => xOf(k) / kw, side, order, isBlack });
    const dt = 1 / 120, steps = Math.ceil(P.duration / dt) + 1;
    const cx = new Float32Array(steps), span = new Float32Array(steps);
    for (let i = 0; i < steps; i++) { const a = plan.at(i * dt); cx[i] = a.c * kw; span[i] = a.sp; }
    const at = (arr, t) => { const f = clamp(t / dt, 0, steps - 1), i = Math.floor(f); return lerp(arr[i], arr[Math.min(steps - 1, i + 1)], f - i); };
    // a finger lets go of a long note when the hand has moved on (the sound goes on with the pedal): n.relT = how long after its start it stays down
    const off = Fingering.offOf(side);
    for (const n of ns) {
      n.relT = Infinity;
      for (let u = 0.08; u < Math.min(n.dur, 4); u += 1 / 60) {
        const a = plan.at(n.t + u);
        if (Math.abs(xOf(n.key) / kw - (a.c + off(n.slot) * a.sp)) > 0.95) { n.relT = u; break; }
      }
    }
    return { side, ns, cxAt: (t) => at(cx, t), spreadAt: (t) => at(span, t), order, plan, off };
  }

  // press: how far down a finger is at time t for one of its notes (0 up, 1 down), and lift: how far it is raised just before
  function pressOf(n, t) {
    const down = smooth((t - (n.t - 0.045)) / 0.05);
    const hold = n.t + Math.min(n.dur, n.beatsDur || n.dur, n.relT === undefined ? Infinity : n.relT);
    const up = 1 - smooth((t - hold) / 0.13);
    return Math.min(down, up);
  }
  function liftOf(n, t) {
    const a = smooth((t - (n.t - 0.26)) / 0.18);
    const b = 1 - smooth((t - (n.t - 0.05)) / 0.05);
    return Math.max(0, Math.min(a, b));
  }

  // ------------------------------------------------------------------------------------------------ drawing: the keyboard
  function drawKeyboard(t, down) {
    // the dots for the black keys, a row above the ivory keys, like the player's own keys
    for (let k = P.range[0]; k <= P.range[1]; k++) {
      if (!isBlack(k)) continue;
      const r = kw * 0.30, cx = xOf(k), cy = yk - 20;
      g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2);
      const d = down.get(k) || 0;
      g.fillStyle = d > 0 ? C.pink2 : "#2b2b31"; g.shadowColor = d > 0 ? "rgba(242,143,176,.9)" : "transparent"; g.shadowBlur = d > 0 ? 18 : 0;
      g.fill(); g.shadowBlur = 0;
    }
    for (const k of whites) {
      const x = wIndex.get(k) * kw + 1.5, w = kw - 3, d = down.get(k) || 0, dip = d * 5;
      const grad = g.createLinearGradient(0, yk, 0, yk + keyLen);
      if (d > 0.01) { grad.addColorStop(0, C.pink2); grad.addColorStop(1, "#d9708f"); } else { grad.addColorStop(0, "#fbf6ee"); grad.addColorStop(0.82, C.ivory); grad.addColorStop(1, "#d9cfc0"); }
      g.save();
      if (d > 0.01) { g.shadowColor = "rgba(242,143,176,.8)"; g.shadowBlur = 26 * d; }
      g.fillStyle = grad;
      g.beginPath(); g.roundRect(x, yk + dip, w, keyLen - dip, [0, 0, 9, 9]); g.fill();
      g.restore();
      if (k % 12 === 0) { g.fillStyle = "rgba(60,40,30,.55)"; g.font = "600 15px 'JetBrains Mono', monospace"; g.textAlign = "center"; g.fillText(noteName(k), x + w / 2, yk + keyLen - 14); }
    }
  }

  // ------------------------------------------------------------------------------------------------ drawing: the falling bars
  function drawBars(t) {
    // faint guides at every C
    g.save();
    g.strokeStyle = "rgba(255,255,255,.07)"; g.lineWidth = 2; g.setLineDash([6, 12]);
    for (const k of whites) if (k % 12 === 0) { g.beginPath(); g.moveTo(wIndex.get(k) * kw + 1.5, 0); g.lineTo(wIndex.get(k) * kw + 1.5, yk); g.stroke(); }
    g.restore();
    g.save();
    g.beginPath(); g.rect(0, 0, W, yk); g.clip();
    for (const n of P.notes) {
      const bottom = yk - (n.t - t) * SPEED, top = yk - (n.t + n.dur - t) * SPEED;
      if (top > yk || bottom < -10) continue;
      const bw = (isBlack(n.key) ? kw * 0.5 : kw * 0.80), x = xOf(n.key) - bw / 2;
      const y0 = Math.min(top, yk), y1 = Math.min(bottom, yk + 2), h = y1 - y0;
      if (h < 4) continue;
      const [c0, c1] = HAND_COLORS[n.hand];
      const grad = g.createLinearGradient(0, y0, 0, y1);
      grad.addColorStop(0, c0); grad.addColorStop(1, c1);
      const hit = t >= n.t && t <= n.t + n.dur;
      g.shadowColor = hit ? "rgba(242,143,176,.95)" : "rgba(0,0,0,.35)"; g.shadowBlur = hit ? 22 : 8;
      g.fillStyle = grad;
      g.beginPath(); g.roundRect(x, y0, bw, h, 10); g.fill();
      g.shadowBlur = 0;
      g.strokeStyle = "rgba(30,12,20,.45)"; g.lineWidth = 2; g.stroke();
      g.fillStyle = "rgba(255,255,255,.28)"; g.beginPath(); g.roundRect(x + 5, y0 + 5, 5, Math.max(0, h - 10), 3); g.fill();
      if (h > 54) {
        g.fillStyle = "rgba(40,15,25,.78)"; g.font = "600 26px 'Barlow Condensed', sans-serif"; g.textAlign = "center";
        g.fillText(noteName(n.key).replace(/\d/, ""), x + bw / 2, y1 - 14);
      }
    }
    g.restore();
    // bars come out of the dark at the top
    const fade = g.createLinearGradient(0, 0, 0, 150); fade.addColorStop(0, C.bg); fade.addColorStop(1, "rgba(15,15,17,0)");
    g.fillStyle = fade; g.fillRect(0, 0, W, 150);
  }

  // sparks over a key that has just been played
  function drawSparks(t) {
    for (const n of P.notes) {
      const age = t - n.t;
      if (age < 0 || age > 0.7) continue;
      const x0 = xOf(n.key), p = age / 0.7;
      for (let i = 0; i < 7; i++) {
        const r = Math.sin((n.key * 12.9898 + i * 78.233) * 43758.5453) * 0.5 + 0.5;   // fixed pseudo-random per note and spark
        const r2 = Math.sin((n.key * 4.1414 + i * 19.19) * 9631.17) * 0.5 + 0.5;
        const px = x0 + (r - 0.5) * kw * 1.6, py = yk - 6 - p * (70 + 120 * r2);
        g.globalAlpha = (1 - p) * 0.9; g.fillStyle = n.hand === "R" ? C.pink2 : "#F4C46B";
        g.beginPath(); g.arc(px, py, 3.2 * (1 - p) + 0.8, 0, Math.PI * 2); g.fill();
      }
      g.globalAlpha = 1;
    }
  }

  // ------------------------------------------------------------------------------------------------ drawing: a hand
  const SKIN = ["#F6D8BF", "#EBBE9A"], SKIN_LINE = "rgba(110,62,44,.55)", SKIN_SHADE = "rgba(150,90,60,.22)";

  function fingerPath(bx, by, tx, ty, w0, w1, bend) {
    // a tapered finger as a polygon around a gently bent line from knuckle (bx,by) to tip (tx,ty)
    const n = 14, pts = [];
    const mx = (bx + tx) / 2 + bend, my = (by + ty) / 2;
    for (let i = 0; i <= n; i++) {
      const u = i / n, a = (1 - u) * (1 - u), b = 2 * u * (1 - u), c = u * u;
      const x = a * bx + b * mx + c * tx, y = a * by + b * my + c * ty;
      const dx = 2 * (1 - u) * (mx - bx) + 2 * u * (tx - mx), dy = 2 * (1 - u) * (my - by) + 2 * u * (ty - my);
      const l = Math.hypot(dx, dy) || 1, nx = -dy / l, ny = dx / l, w = lerp(w0, w1, u) / 2;
      pts.push([x, y, nx * w, ny * w]);
    }
    g.beginPath();
    g.moveTo(pts[0][0] + pts[0][2], pts[0][1] + pts[0][3]);
    for (let i = 1; i <= n; i++) g.lineTo(pts[i][0] + pts[i][2], pts[i][1] + pts[i][3]);
    const e = pts[n];
    g.arc(e[0], e[1], Math.hypot(e[2], e[3]), Math.atan2(e[3], e[2]), Math.atan2(-e[3], -e[2]), true);   // the rounded tip
    for (let i = n; i >= 0; i--) g.lineTo(pts[i][0] - pts[i][2], pts[i][1] - pts[i][3]);
    g.closePath();
    return pts[n];
  }

  function softPath(pts) {                  // a smooth line through points (quadratic curves between the middles)
    g.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length - 1; i++) g.quadraticCurveTo(pts[i][0], pts[i][1], (pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2);
    g.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
  }

  // Where one hand is and what each of its fingers is doing at time t. The flat hands are drawn from this, and so are the 3D ones (hands3d.js).
  // For every finger: its knuckle (kx, ky), where its tip is going (tx, ty, before the raising), and how far down (press), raised (lift) and stretched out to its key (reach) it is.
  const IDLE = {                                   // how a finger rests: its curl (key widths toward the palm), and the size and speed of its slow drift
    thumb: { curl: 0.10, dx: 0.06, dy: 0.05, w: 0.9 }, index: { curl: 0.16, dx: 0.04, dy: 0.06, w: 1.3 }, middle: { curl: 0.12, dx: 0.04, dy: 0.07, w: 1.1 },
    ring: { curl: 0.28, dx: 0.05, dy: 0.08, w: 1.6 }, pinky: { curl: 0.42, dx: 0.07, dy: 0.09, w: 1.9 },
  };
  function handPose(hand, t) {
    const side = hand.side, cx = hand.cxAt(t), order = hand.order, off = hand.off;
    let sp = hand.spreadAt(t) * kw;
    const yKnuckle = yk + keyLen * 0.74, yRest = yk + keyLen * 0.34, yPress = yk + keyLen * 0.24;
    const out = side === "R" ? -1 : 1;                // the side the thumb is on
    // the note each finger has now (the latest one that has started, or the next one coming up)
    const cur = {};
    for (const n of hand.ns) {
      if (t < n.t - 0.34 || t > n.t + n.dur + 0.1) continue;
      const prev = cur[n.finger];
      if (!prev || (n.t <= t && n.t > prev.t) || (prev.t > t && n.t < prev.t)) cur[n.finger] = n;
    }
    // how busy the hand is: 1 while a note is about to be played, held or just released, 0 in a pause.  A hand that has nothing to do lets its fingers fall together and curl.
    let act = 0;
    for (const nm in cur) { const n = cur[nm]; act = Math.max(act, smooth((t - (n.t - 0.34)) / 0.2) * (1 - smooth((t - (n.t + Math.min(n.dur, n.relT) + 0.05)) / 0.35))); }
    const calm = 1 - act;
    sp = lerp(sp, Math.min(sp, 1.12 * kw), calm);
    const fingers = order.map((name, i) => {
      const slot = i - 2, f = FINGER[name];
      const thumb = name === "thumb";
      const kx = cx + slot * sp * (thumb ? 0.80 : 1), ky = yKnuckle + f.dy * kw;
      const px = cx + off(slot) * sp;                   // where this finger's tip lies when the hand is placed for it
      let tx = px + (thumb ? out * kw * 0.45 : slot * kw * 0.05), ty = yRest + (f.len < 2.5 ? kw * (thumb ? 1.0 : 0.55) : 0), press = 0, lift = 0, reachOut = 0;
      // a resting finger is never still and never straight: it curls a little (the little finger most) and drifts on its own slow rhythm
      const idl = IDLE[name], ph = (side === "R" ? 0.7 : 2.9) + i * 1.9;
      tx += calm * kw * idl.dx * Math.sin(t * idl.w + ph);
      ty += kw * (calm * idl.curl + (0.35 + 0.65 * calm) * idl.dy * Math.sin(t * idl.w * 0.8 + ph * 1.7));
      const n = cur[name];
      if (n) {
        const nx = xOf(n.key), dist = Math.abs(nx - px), limit = (thumb ? 1.7 : 2.2) * kw;
        let reach = smooth((t - (n.t - 0.3)) / 0.22) * (1 - smooth((t - (n.t + Math.min(n.dur, n.relT) - 0.01)) / 0.09));
        if (dist > limit) reach *= Math.max(0, 1 - (dist - limit) / (1.2 * kw));           // a finger does not stretch across the keyboard: it lets go
        // a finger leans only a little (a real one comes straight down from its knuckle, the hand does the moving): at most 0.7 key sideways, the thumb 1.0
        const lat = clamp(nx - px, -(thumb ? 1.0 : 0.7) * kw, (thumb ? 1.0 : 0.7) * kw);
        tx = lerp(tx, px + lat, reach);
        press = pressOf(n, t) * (reach > 0.5 ? 1 : reach * 2); lift = Math.min(1, liftOf(n, t) * (0.55 + 0.75 * (n.vel || 64) / 127));      // a loud note is struck from higher up
        ty = lerp(ty, yPress + (thumb ? kw * 0.65 : name === "pinky" ? kw * 0.3 : 0), Math.max(press, reach * 0.6));
        reachOut = reach;
      }
      return { name, f, kx, ky, tx, ty, slot, thumb, press, lift, reach: reachOut };
    });
    return { side, cx, sp, out, yKnuckle, fingers };
  }

  function drawHand(hand, t) {
    const pose = handPose(hand, t), side = pose.side, cx = pose.cx, sp = pose.sp, out = pose.out, yKnuckle = pose.yKnuckle;
    const fingers = pose.fingers;
    for (const fg of fingers) fg.ty -= fg.lift * 16;                                      // a raised finger is drawn a little higher
    // a soft shadow of the hand on the keys
    g.save();
    const sh = g.createRadialGradient(cx + 10, yKnuckle - kw * 0.3, kw, cx + 10, yKnuckle - kw * 0.3, sp * 3.2);
    sh.addColorStop(0, "rgba(0,0,0,.30)"); sh.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = sh; g.fillRect(cx - sp * 3.4, yKnuckle - sp * 3.6, sp * 6.8, sp * 7.2);
    g.restore();

    const skinAt = (x0, x1) => { const k = g.createLinearGradient(x0, 0, x1, 0); k.addColorStop(0, SKIN[1]); k.addColorStop(0.4, SKIN[0]); k.addColorStop(1, SKIN[1]); return k; };
    const drawFinger = (fg) => {
      const bend = (fg.tx - fg.kx) * 0.22 + (fg.thumb ? out * sp * 0.2 : 0);
      g.fillStyle = skinAt(fg.kx - sp / 2, fg.kx + sp / 2); g.strokeStyle = SKIN_LINE; g.lineWidth = 3; g.lineJoin = "round";
      const tip = fingerPath(fg.kx, fg.ky, fg.tx, fg.ty, fg.f.w0 * kw, fg.f.w1 * kw, bend);
      g.fill(); g.stroke();
      g.fillStyle = "rgba(255,244,236,.82)"; g.beginPath();
      g.ellipse(tip[0], tip[1] + kw * 0.14, kw * 0.21, kw * 0.27, 0, 0, Math.PI * 2); g.fill();
      g.strokeStyle = "rgba(110,62,44,.26)"; g.lineWidth = 2;
      // the two creases of the finger's joints (the knuckle nearest the palm is under the palm)
      for (const u of [0.42, 0.74]) {
        const mx = lerp(fg.kx, fg.tx, u), my = lerp(fg.ky, fg.ty, u), hw = lerp(fg.f.w0, fg.f.w1, u) * kw * 0.30;
        g.beginPath(); g.moveTo(mx - hw, my); g.quadraticCurveTo(mx, my + kw * 0.05, mx + hw, my); g.stroke();
      }
    };
    // fingers first, then the palm over their bases, then the thumb
    const long = fingers.filter((f) => !f.thumb).sort((a, b) => b.f.len - a.f.len);
    for (const fg of long) drawFinger(fg);
    const tops = fingers.filter((f) => !f.thumb).map((f) => [f.kx, f.ky + kw * 0.22]);
    const last = tops.length - 1;
    const wL = side === "R" ? cx - 2.25 * sp : tops[0][0] - kw * 0.62, wR = side === "R" ? tops[last][0] + kw * 0.62 : cx + 2.25 * sp, yW = yKnuckle + kw * 3.2;
    const yL = side === "R" ? yKnuckle + kw * 1.1 : tops[0][1] + kw * 0.2, yR = side === "R" ? tops[last][1] + kw * 0.2 : yKnuckle + kw * 1.1;
    const skin = g.createLinearGradient(0, yKnuckle - kw, 0, yW + kw * 2.4);
    skin.addColorStop(0, SKIN[0]); skin.addColorStop(0.6, SKIN[1]); skin.addColorStop(1, "rgba(235,190,154,0)");
    g.fillStyle = skin; g.strokeStyle = SKIN_LINE; g.lineWidth = 3; g.lineJoin = "round";
    const palm = () => {
      g.beginPath();
      g.moveTo(wL + kw * 0.5, yW + kw * 2.6); g.lineTo(wL + kw * 0.3, yW);
      g.quadraticCurveTo(wL - kw * 0.1, yKnuckle + kw * 1.4, wL, yL);
      softPath([[wL, yL]].concat(tops, [[wR, yR]]));
      g.quadraticCurveTo(wR + kw * 0.1, yKnuckle + kw * 1.4, wR - kw * 0.3, yW);
      g.lineTo(wR - kw * 0.5, yW + kw * 2.6); g.closePath();
    };
    palm(); g.fill();
    // the outline stops where the palm fades out into the keys (the clip must be set before the path is drawn again)
    g.save(); g.beginPath(); g.rect(0, 0, W, yW); g.clip(); palm(); g.stroke(); g.restore();
    // the knuckles
    g.fillStyle = SKIN_SHADE;
    for (const f of fingers) if (!f.thumb) { g.beginPath(); g.ellipse(f.kx, f.ky + kw * 0.28, kw * 0.2, kw * 0.1, 0, 0, Math.PI * 2); g.fill(); }
    for (const fg of fingers.filter((f) => f.thumb)) drawFinger(fg);
  }

  // ------------------------------------------------------------------------------------------------ drawing: 3D hands (hands3d.js), when the page has them
  function state3D(hand, t) {
    const p = handPose(hand, t), fingers = {};
    for (const f of p.fingers) fingers[f.name] = { tx: f.tx, ty: f.ty, press: f.press, lift: f.lift, reach: f.reach };
    return { t, cx: p.cx, sp: p.sp, yKnuckle: p.yKnuckle, vx: (hand.cxAt(t + 0.02) - hand.cxAt(t - 0.02)) / 0.04, fingers };
  }

  function drawHands3D(t) {
    const st = {}, cfg = H3.config;
    for (const h of hands) if (!only3D || only3D === h.side) st[h.side] = state3D(h, t);
    st.only = only3D;
    const c = H3.render(st);
    // the shadow of the hands on the keys (they were flattened onto the keys along the light), softened
    g.save(); g.filter = "blur(" + cfg.shadowBlur + "px)"; g.globalAlpha = cfg.shadowOpacity; g.drawImage(H3.shadow, 0, 0); g.restore();
    if (!cfg.fadeBottom) { g.drawImage(c, 0, 0); return; }
    // wrists that would end in view fade out at the bottom of the stage instead
    if (!layer) { layer = document.createElement("canvas"); layer.width = W; layer.height = H; layer.ctx = layer.getContext("2d"); }
    const l = layer.ctx;
    l.globalCompositeOperation = "source-over"; l.clearRect(0, 0, W, H);
    l.drawImage(c, 0, 0);
    l.globalCompositeOperation = "destination-out";
    const fade = l.createLinearGradient(0, H - cfg.fadeBottom, 0, H - 14); fade.addColorStop(0, "rgba(0,0,0,0)"); fade.addColorStop(1, "rgba(0,0,0,1)");
    l.fillStyle = fade; l.fillRect(0, H - cfg.fadeBottom, W, cfg.fadeBottom);
    g.drawImage(layer, 0, 0);
  }

  // ------------------------------------------------------------------------------------------------ drawing: words
  function drawWords(t) {
    // the chord, large, top left of the stage
    let chord = null;
    for (const c of P.chords) if (t >= c.t0 && t < c.t1) chord = c;
    if (chord) {
      const age = t - chord.t0, a = 0.55 + 0.45 * (1 - smooth(age / 0.5));
      g.globalAlpha = a; g.fillStyle = C.pink2; g.textAlign = "left";
      g.font = "600 76px Sora, sans-serif"; g.fillText(chord.name, 44, 112);
      g.globalAlpha = 1; g.fillStyle = C.dim; g.font = "600 17px Inter, sans-serif"; g.fillText("CHORD", 48, 42);
    }
    // the title, at the start and again at the end
    const showIn = smooth((t - 0.3) / 0.8) * (1 - smooth((t - (P.lead_in + 1.6)) / 0.8));
    const showOut = smooth((t - (P.duration - 2.6)) / 0.8);
    const a = Math.max(showIn, showOut);
    if (a > 0.01) {
      g.save(); g.globalAlpha = a; g.textAlign = "center";
      g.fillStyle = "rgba(15,15,17,.72)"; g.beginPath(); g.roundRect(W / 2 - 330, 330, 660, 210, 24); g.fill();
      g.fillStyle = C.text; g.font = "600 70px Sora, sans-serif"; g.fillText(P.title, W / 2, 425);
      g.fillStyle = C.pink2; g.font = "600 24px Inter, sans-serif"; g.fillText("PLAYED ON " + (P.sound || "FELT GRAND").toUpperCase() + " IN CATCHY PLAYER", W / 2, 480);
      g.fillStyle = C.dim; g.font = "500 22px Inter, sans-serif"; g.fillText(P.subtitle || "an original piece", W / 2, 516);
      g.restore();
    }
  }

  // ------------------------------------------------------------------------------------------------ the player's own indicators
  function setPlayer(k, t, down) {
    const q = (s) => document.querySelector(s);
    // the small keyboard in the deck
    const keys = document.querySelectorAll("#keys .key");
    keys.forEach((el) => el.classList.toggle("down", (down.get(+el.dataset.key) || 0) > 0));
    // last note, MIDI light, sustain, dynamics
    let last = null, lastOn = -1;
    for (const n of P.notes) if (n.t <= t && n.t >= lastOn) { last = n; lastOn = n.t; }
    q("#last-note").textContent = last ? noteName(last.key) + "  " + last.vel : " ";
    q("#midi-led").classList.toggle("lit", last !== null && t - lastOn < 0.12);
    let ped = false; for (const [pt, v] of P.pedal) if (pt <= t) ped = v > 0;
    q("#sustain-led").classList.toggle("lit", ped);
    if (last) { const vel = q("#vel"); if (+vel.value !== last.vel) { vel.value = last.vel; vel.dispatchEvent(new Event("input", { bubbles: true })); } }
    // the scope in the hero, drawn the way the player draws it, from the frame data of the audio
    drawScope(k);
    const lv = P.frames.level[k] || 0;
    q("#meter").style.width = clamp(lv * 160 * 1.6, 0, 100) + "%";
  }

  function drawScope(k) {
    const c = document.getElementById("scope"); if (!c) return;
    const w = c.clientWidth, h = c.clientHeight, dpr = 1;
    if (c.width !== w) c.width = w; if (c.height !== h) c.height = h;
    const s = c.getContext("2d"); s.clearRect(0, 0, w, h);
    const bands = P.frames.bands[k], peaks = P.frames.peaks[k], wave = P.frames.wave[k], level = P.frames.level[k] || 0;
    const n = bands.length, gap = 2 * dpr, bw = (w - gap * (n - 1)) / n;
    const grad = s.createLinearGradient(0, h, 0, h * 0.25);
    grad.addColorStop(0, "rgba(226,115,150,0.0)"); grad.addColorStop(0.25, "rgba(226,115,150,0.55)"); grad.addColorStop(1, "rgba(232,163,61,0.95)");
    for (let i = 0; i < n; i++) {
      const bh = bands[i] * h * 0.62, x = i * (bw + gap);
      s.fillStyle = grad; if (bh > 1) s.fillRect(x, h - bh, bw, bh);
      if (peaks[i] > 0.02) { s.fillStyle = "rgba(255,238,220,0.75)"; s.fillRect(x, h - peaks[i] * h * 0.62 - 3 * dpr, bw, 2 * dpr); }
    }
    const mid = h * 0.42, amp = h * 0.34, live = Math.min(1, 0.16 + level * 28);
    s.lineWidth = 2 * dpr; s.lineJoin = "round"; s.lineCap = "round";
    s.shadowColor = "rgba(242,143,176,0.9)"; s.shadowBlur = 14 * dpr * live; s.strokeStyle = `rgba(255,244,236,${(0.95 * live).toFixed(3)})`;
    s.beginPath();
    for (let i = 0; i < wave.length; i++) { const px = i / wave.length * w, py = mid - clamp(wave[i] * 2.4, -1, 1) * amp; if (i === 0) s.moveTo(px, py); else s.lineTo(px, py); }
    s.stroke(); s.shadowBlur = 0;
  }

  // ------------------------------------------------------------------------------------------------ the page
  function init(perf, opts) {
    opts = opts || {};
    P = perf;
    for (const n of P.notes) n.beatsDur = n.dur;
    const css = document.createElement("style");
    css.textContent = `
      .rail { display: none !important; }
      .play { grid-template-columns: minmax(0, 1fr) !important; }
      .stage .hint { display: none !important; }
      .stage { overflow: hidden !important; }
      #stage-wrap { position: fixed; left: 0; right: 0; z-index: 30; pointer-events: none; }
      #stage-wrap canvas { display: block; }
    `;
    document.head.append(css);
    // the stage sits between the last of the sound controls and the deck
    const rack = document.querySelector(".rack2"), deck = document.getElementById("deck");
    const top = Math.ceil(rack.getBoundingClientRect().bottom) + 6, bottom = Math.floor(deck.getBoundingClientRect().top);
    W = window.innerWidth; H = bottom - top;
    const wrap = document.createElement("div"); wrap.id = "stage-wrap"; wrap.style.top = top + "px"; wrap.style.height = H + "px";
    cv = document.createElement("canvas"); cv.width = W; cv.height = H; wrap.append(cv); document.body.append(wrap);
    g = cv.getContext("2d");
    whites = []; wIndex = new Map();
    for (let k = P.range[0]; k <= P.range[1]; k++) if (!isBlack(k)) { wIndex.set(k, whites.length); whites.push(k); }
    kw = W / whites.length;
    keyLen = 300; yk = H - keyLen - 14;
    hands = [buildHand("L"), buildHand("R")];
    noHands = !!opts.nohands;                                       // the picture without hands: the hands are drawn by something else (Blender), on top
    if (window.Hands3D && window.Hands3D.ready && opts.hands3d !== false) { H3 = window.Hands3D; H3.setup({ W, H, kw, view: opts.view }); only3D = opts.only || null; }
    started = true;
    return { top, H, W, kw, yk };
  }

  function frame(k) {
    const t = k / P.fps;
    const down = new Map();
    for (const n of P.notes) {
      const p = pressOf(n, t);
      if (p > 0.02) down.set(n.key, Math.max(down.get(n.key) || 0, p));
    }
    // opaque base in the app's own background colour: hides the app's stage border/hint remnants underneath
    g.fillStyle = "#0F0F11"; g.fillRect(0, 0, W, H);
    drawBars(t);
    drawKeyboard(t, down);
    drawSparks(t);
    if (noHands) { /* no hands in this picture */ } else if (H3) drawHands3D(t); else for (const h of hands) drawHand(h, t);
    drawWords(t);
    setPlayer(k, t, down);
  }

  // for checking the hands without drawing a frame: where each hand and finger is at time t (the fingertips as the 3D hands really pose them)
  function pose(t) {
    const st = {};
    for (const h of hands) st[h.side] = state3D(h, t);
    if (H3) H3.render(st);
    return st;
  }
  const keyInfo = () => ({ yk, keyLen, kw, hard: hands.map((h) => h.plan.hard), notes: P.notes.map((n) => ({ t: n.t, dur: n.dur, key: n.key, hand: n.hand, finger: n.finger, slot: n.slot, x: xOf(n.key), black: isBlack(n.key) })) });

  window.Stage = { init, frame, pose, keyInfo, get fps() { return P.fps; }, _xOf: (k) => xOf(k), get ready() { return started; } };
})();
