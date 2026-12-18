/* Real 3D hands for the stage: a rigged hand model, posed every frame so that each finger comes down on its key like a person's.
 *
 * stage.js knows where each hand is and what each finger does (the same numbers that move the flat hands). This module turns that into a
 * pose of a skinned 3D model and renders it to a transparent canvas, which stage.js draws over the keyboard.
 *
 *   Hands3D.load({ url })          fetch the model (a .glb with the pair-of-hands rig: wrist_L, hand_L, index00..03_L, ... thumb01..03_L)
 *   Hands3D.setup({ W, H, kw })    make the renderer for a stage W x H pixels, kw pixels per white key
 *   Hands3D.render({ L, R })       pose and draw; each hand is { cx, yKnuckle, sp, vx, fingers: { thumb|index|middle|ring|pinky: { tx, ty, press, lift, reach } } }
 *                                  (screen pixels, y down). Returns the canvas.
 *
 * The picture is an oblique view of the keyboard: x and y are the keys exactly as the flat keyboard is drawn, and a point z pixels above the
 * keys is drawn SHEAR * z pixels higher on the screen. So the hands sit on the keys without any calibration, and their height shows.
 * The bones are placed by hand, not by an animation: the hand is put over the knuckles, and each finger is solved in the vertical plane
 * that runs from its knuckle to the key it plays (the three joints bend together the way a real finger's do), then the bones are aimed at the
 * solved joints. Nothing is random, so the same performance gives the same picture.
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const lerp = (a, b, t) => a + (b - a) * t;
const NAME_RE = /^(wrist|hand|index0[0-3]|middle0[0-3]|ring0[0-3]|pinky0[0-3]|thumb0[1-3])_([LR])_\d+$/;
const LONG = ["index", "middle", "ring", "pinky"];
const FINGERS = ["thumb", "index", "middle", "ring", "pinky"];

// ---------------------------------------------------------------------------------------------------- the look and the posture (pixels)
const CFG = {
  handScale: 1.40,          // the model is a slim hand: this makes its knuckles about one key apart
  keyMeters: 0.0235,        // the width of a real white key
  shear: 0.62,              // oblique view: a point z pixels above the keys is drawn this many times z higher
  knuckleZ: 92,             // height of the knuckles over the keys
  pitch: 0.20,              // the hand slopes down toward the fingers (radians); the wrist is higher than the knuckles
  hover: 26, hoverReach: 14, liftZ: 20, contactZ: 9,   // the height of a fingertip: resting, about to play, raised before the stroke, pressing a key
  dip: 0.65,                // how much the last joint follows the middle one (a real finger cannot bend them separately)
  thumbAhead: 34,           // the thumb plays about this far ahead of the knuckle line, and not as far ahead as the fingers do
  playBias: 34,             // the fingers play this far toward the player from where the flat stage has them: the middle of the keys, not their far end
  comfort: 0.80,            // a finger that has to play is kept within this share of its full length from its knuckle (it stays curved)
  shiftMax: 120, shiftBack: 30,   // how far the hand may go toward the far end of the keys, and back (pixels)
  azimuth: 0.46,            // a finger can swing this far (radians) from straight ahead
  tint: null,               // a colour multiplied into the skin (e.g. "#9a6a55"), or null for the model's own
};

const S = { ready: false };

// ---------------------------------------------------------------------------------------------------- load
async function load(opts) {
  Object.assign(CFG, opts.config || {});
  const gltf = await new GLTFLoader().loadAsync(opts.url);
  const scene = gltf.scene;
  scene.updateMatrixWorld(true);
  const bones = [];
  scene.traverse((o) => { if (o.isBone) bones.push(o); });
  for (const b of bones) b.userData.rest = { p: b.position.clone(), q: b.quaternion.clone(), s: b.scale.clone() };
  const named = {};
  for (const b of bones) { const m = NAME_RE.exec(b.name); if (m) named[m[1] + "_" + m[2]] = b; }
  const need = ["wrist", "hand", "thumb01", "thumb02", "thumb03"].concat(LONG.flatMap((f) => [f + "01", f + "02", f + "03"]));
  const rigs = {};
  for (const side of ["L", "R"]) {
    const nb = (k) => named[k + "_" + side];
    for (const k of need) if (!nb(k)) throw new Error("the hand model has no bone " + k + "_" + side);
    const rig = { side, wrist: nb("wrist"), hand: nb("hand"), fingers: {}, len: {}, ref: {} };
    for (const f of LONG) rig.fingers[f] = [nb(f + "01"), nb(f + "02"), nb(f + "03")];
    rig.fingers.thumb = [nb("thumb01"), nb("thumb02"), nb("thumb03")];
    rig.restWrist = rig.wrist.matrixWorld.clone();
    rig.parentInv = rig.wrist.parent.matrixWorld.clone().invert();
    rig.pivot = new THREE.Vector3().setFromMatrixPosition(rig.hand.matrixWorld);
    const kc = new THREE.Vector3();
    for (const f of LONG) kc.add(new THREE.Vector3().setFromMatrixPosition(rig.fingers[f][0].matrixWorld));
    rig.vk = kc.multiplyScalar(1 / 4).sub(rig.pivot);                 // from the wrist joint to the middle of the four knuckles, at rest
    for (const f of FINGERS) {
      const [a, b, c] = rig.fingers[f].map((x) => new THREE.Vector3().setFromMatrixPosition(x.matrixWorld));
      rig.len[f] = [a.distanceTo(b), b.distanceTo(c), 0];
      // the distal bone's own direction at rest, kept in the bone's frame, because it has no child to aim at
      const dir = c.clone().sub(b).normalize();
      rig.ref[f] = dir.applyQuaternion(rig.fingers[f][2].getWorldQuaternion(new THREE.Quaternion()).invert());
    }
    rigs[side] = rig;
  }
  // the length of every fingertip: how far the skin that belongs to the last bone reaches past it
  scene.traverse((o) => {
    if (!o.isSkinnedMesh) return;
    const pos = o.geometry.attributes.position, si = o.geometry.attributes.skinIndex, sw = o.geometry.attributes.skinWeight, v = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) {
      let best = 0, bw = -1;
      for (let j = 0; j < 4; j++) { const w = sw.getComponent(i, j); if (w > bw) { bw = w; best = j; } }
      const bone = o.skeleton.bones[si.getComponent(i, best)];
      const m = bone && NAME_RE.exec(bone.name);
      if (!m || !/^(index|middle|ring|pinky|thumb)0[13]$/.test(m[1]) || !/(03)$/.test(m[1])) continue;
      const rig = rigs[m[2]], f = m[1].replace(/0\d$/, "");
      const [b2, b3] = [rig.fingers[f][1], rig.fingers[f][2]].map((x) => new THREE.Vector3().setFromMatrixPosition(x.matrixWorld));
      const d = b3.clone().sub(b2).normalize();
      v.fromBufferAttribute(pos, i).applyMatrix4(o.matrixWorld);
      rig.len[f][2] = Math.max(rig.len[f][2], v.sub(b3).dot(d));
    }
    o.frustumCulled = false;
    if (CFG.tint && o.material) { const mats = Array.isArray(o.material) ? o.material : [o.material]; for (const mt of mats) if (mt.color) mt.color.set(CFG.tint); }
  });
  S.scene = scene; S.bones = bones; S.rigs = rigs; S.ready = true;
  return { bones: bones.length, tips: Object.fromEntries(["L", "R"].map((s) => [s, FINGERS.map((f) => +rigs[s].len[f][2].toFixed(4))])) };
}

// ---------------------------------------------------------------------------------------------------- setup
function setup({ W, H, kw, view }) {
  S.W = W; S.H = H; S.kw = kw; S.view = view || "oblique";
  S.scale = CFG.handScale * kw / CFG.keyMeters;                       // pixels per metre of the model
  S.scene.scale.setScalar(S.scale);
  const r = new THREE.WebGLRenderer({ antialias: true, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true });
  r.setPixelRatio(1); r.setSize(W, H); r.setClearColor(0x000000, 0);
  r.outputColorSpace = THREE.SRGBColorSpace;
  S.renderer = r;
  const root = new THREE.Scene();
  root.add(S.scene);
  root.add(new THREE.HemisphereLight(0xfff4ec, 0x6a5560, 1.9));
  const key = new THREE.DirectionalLight(0xfff1e6, 2.6); key.position.set(-300, -400, 900); root.add(key);
  const rim = new THREE.DirectionalLight(0xffd6e6, 0.9); rim.position.set(500, 500, 300); root.add(rim);
  S.root = root;
  if (S.view === "side") {                                            // a debugging view: from the side of the keyboard, fingers pointing right
    const c = new THREE.OrthographicCamera(-W / 2, W / 2, H / 2, -H / 2, 1, 6000);
    S.camera = c;
  } else {
    const c = new THREE.OrthographicCamera(0, W, H, 0, 1, 6000);
    c.position.set(0, 0, 3000);
    c.updateMatrixWorld(true);
    c.projectionMatrix.elements[9] = CFG.shear * 2 / H;             // the shear: screen y gets + shear * z (z is measured from the camera, so the offset puts z = 0, the keys, back where they were)
    c.projectionMatrix.elements[13] += CFG.shear * 2 / H * 3000;
    c.projectionMatrixInverse.copy(c.projectionMatrix).invert();
    S.camera = c;
  }
  return r.domElement;
}

// ---------------------------------------------------------------------------------------------------- posing
const Z = new THREE.Vector3(0, 0, 1), Y = new THREE.Vector3(0, 1, 0), X = new THREE.Vector3(1, 0, 0);
const qa = (axis, ang) => new THREE.Quaternion().setFromAxisAngle(axis, ang);

function resetBones() {
  for (const b of S.bones) { const r = b.userData.rest; b.position.copy(r.p); b.quaternion.copy(r.q); b.scale.copy(r.s); }
}

function placeHand(rig, hs, ctx, shift) {
  const side = rig.side, sp = hs.sp;
  const kx = hs.cx + (side === "R" ? 0.5 : -0.5) * sp;               // the middle of the four fingers
  let lift = 0, pressMax = 0, roll = 0, rsum = 0, n = 0;
  for (const f of LONG) {
    const fs = hs.fingers[f]; if (!fs) continue;
    lift += clamp(fs.lift, 0, 1); n++;
    const p = clamp(fs.press, 0, 1), slot = (LONG.indexOf(f) - (side === "R" ? 1 : 2)) ;
    pressMax = Math.max(pressMax, p); roll += slot * p; rsum += p;
  }
  const th = hs.fingers.thumb; if (th) { const p = clamp(th.press, 0, 1); pressMax = Math.max(pressMax, p); roll += (side === "R" ? -2 : 2) * p; rsum += p; }
  lift /= Math.max(1, n);
  const Kz = CFG.knuckleZ + 12 * lift - 9 * pressMax;
  const yaw = clamp(-hs.vx * 0.00022, -0.22, 0.22);
  const rollA = clamp(rsum > 0 ? 0.045 * roll / (rsum + 0.6) : 0, -0.07, 0.07);
  const Q = qa(Z, yaw).multiply(qa(Y, rollA)).multiply(qa(X, -CFG.pitch)).multiply(qa(Y, Math.PI));   // the model stands with its palm to the viewer: turn it palm down
  const K = new THREE.Vector3(kx, S.H - hs.yKnuckle + (shift || 0), Kz).multiplyScalar(1 / S.scale);               // where the knuckles go, in the model's metres
  const pw = K.sub(rig.vk.clone().applyQuaternion(Q));                                            // where the wrist joint goes
  const T = new THREE.Matrix4().makeTranslation(pw.x, pw.y, pw.z)
    .multiply(new THREE.Matrix4().makeRotationFromQuaternion(Q))
    .multiply(new THREE.Matrix4().makeTranslation(-rig.pivot.x, -rig.pivot.y, -rig.pivot.z));
  const local = rig.parentInv.clone().multiply(T).multiply(rig.restWrist);
  local.decompose(rig.wrist.position, rig.wrist.quaternion, rig.wrist.scale);
  rig.wrist.updateMatrixWorld(true);
  ctx.yaw = yaw;
}

// Solve one finger in the vertical plane from its knuckle B to the target T: angles of the three segments below the horizontal.
function solvePlanar(len, du, dv, prior) {
  const [l1, l2, l3] = len, kD = CFG.dip;
  let best = { a: prior.a, p: prior.p, c: 1e18 };
  const cost = (a, p) => {
    const t1 = a, t2 = a + p, t3 = a + p * (1 + kD);
    const u = l1 * Math.cos(t1) + l2 * Math.cos(t2) + l3 * Math.cos(t3);
    const v = -(l1 * Math.sin(t1) + l2 * Math.sin(t2) + l3 * Math.sin(t3));
    return (u - du) * (u - du) + (v - dv) * (v - dv) + prior.w * ((a - prior.a) * (a - prior.a) + (p - prior.p) * (p - prior.p));
  };
  for (let a = prior.amin; a <= prior.amax; a += 0.06) for (let p = 0; p <= prior.pmax; p += 0.06) { const c = cost(a, p); if (c < best.c) best = { a, p, c }; }
  for (let step = 0.03; step > 0.0015; step *= 0.5) {
    for (let it = 0; it < 6; it++) {
      let moved = false;
      for (const [da, dp] of [[step, 0], [-step, 0], [0, step], [0, -step], [step, step], [-step, -step], [step, -step], [-step, step]]) {
        const a = clamp(best.a + da, prior.amin, prior.amax), p = clamp(best.p + dp, 0, prior.pmax), c = cost(a, p);
        if (c < best.c - 1e-9) { best = { a, p, c }; moved = true; }
      }
      if (!moved) break;
    }
  }
  return best;
}

const tmpV = new THREE.Vector3(), tmpQ = new THREE.Quaternion(), tmpQ2 = new THREE.Quaternion();
function aim(bone, childWorld, dir) {
  bone.getWorldPosition(tmpV);
  const cur = childWorld.clone().sub(tmpV).normalize();
  const q = new THREE.Quaternion().setFromUnitVectors(cur, dir);
  const wq = bone.getWorldQuaternion(new THREE.Quaternion());
  const pq = bone.parent.getWorldQuaternion(new THREE.Quaternion()).invert();
  bone.quaternion.copy(pq.multiply(q.multiply(wq)));
  bone.updateMatrixWorld(true);
}

const PRIOR = {
  index: { a: 0.45, p: 0.8, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 }, middle: { a: 0.45, p: 0.8, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 },
  ring: { a: 0.45, p: 0.8, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 }, pinky: { a: 0.4, p: 0.8, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 },
  thumb: { a: 0.7, p: 0.4, w: 400, amin: -0.1, amax: 1.35, pmax: 1.2 },
};

// where fingertip f has to be: its key's x, the y of its key (the thumb plays beside the knuckle line) and its height over the keys
function fingerTarget(f, fs, hs, shift) {
  const thumb = f === "thumb";
  const press = clamp(fs.press, 0, 1), reach = clamp(fs.reach, 0, 1), lift = clamp(fs.lift, 0, 1);
  const tz = lerp(lerp(CFG.hover, CFG.hoverReach, reach) + CFG.liftZ * lift, CFG.contactZ, press);
  const ty = thumb ? hs.yKnuckle - (shift || 0) - CFG.thumbAhead + 12 * lift : fs.ty + CFG.playBias;   // the thumb goes with the hand when the arm moves forward
  return { tx: fs.tx, tY: S.H - ty, tz, press, reach, lift };
}

// The arm moves toward the keys when a finger that has to play is too far for its length: how many pixels forward the hand has to go.
function reachShift(rig, hs) {
  let need = 0;
  for (const f of LONG) {
    const fs = hs.fingers[f]; if (!fs) continue;
    const t = fingerTarget(f, fs, hs);
    const w = Math.max(t.press, t.reach * 0.8);
    if (w <= 0.02) continue;
    const B = rig.fingers[f][0].getWorldPosition(new THREE.Vector3());
    const L = rig.len[f][0] * S.scale + rig.len[f][1] * S.scale + rig.len[f][2] * S.scale * 0.82;
    const dz = t.tz - B.z, comfy = Math.sqrt(Math.max(0, (CFG.comfort * L) ** 2 - dz * dz));
    const dist = Math.hypot(t.tY - B.y, t.tx - B.x);
    need = Math.max(need, w * (dist - comfy));
  }
  return clamp(need, -CFG.shiftBack, CFG.shiftMax);
}

function poseFingers(rig, hs, ctx) {
  const side = rig.side;
  for (const f of FINGERS) {
    const fs = hs.fingers[f]; if (!fs) continue;
    const [b1, b2, b3] = rig.fingers[f];
    const thumb = f === "thumb";
    const { tx, tY, tz, press, reach } = fingerTarget(f, fs, hs, ctx.shift);
    const B = b1.getWorldPosition(new THREE.Vector3());
    let ph = Math.atan2(tY - B.y, tx - B.x), dist = Math.hypot(tY - B.y, tx - B.x);
    const fwd = Math.PI / 2 + ctx.yaw, lim = CFG.azimuth;
    const dev = Math.atan2(Math.sin(ph - fwd), Math.cos(ph - fwd));
    if (Math.abs(dev) > lim) { const c = fwd + Math.sign(dev) * lim; dist *= Math.max(0, Math.cos(ph - c)); ph = c; }   // a finger does not swing further than it can
    const len = rig.len[f].map((l) => l * S.scale); len[2] *= 0.82;
    const pr = PRIOR[f], firm = Math.max(press, reach * 0.6);
    const sol = solvePlanar(len, dist, tz - B.z, Object.assign({}, pr, { w: pr.w * (1 - 0.96 * firm) }));
    const c = Math.cos(ph), s = Math.sin(ph), t1 = sol.a, t2 = sol.a + sol.p, t3 = sol.a + sol.p * (1 + CFG.dip);
    const d = (t) => new THREE.Vector3(c * Math.cos(t), s * Math.cos(t), -Math.sin(t));
    const d1 = d(t1), d2 = d(t2), d3 = d(t3);
    const P2 = B.clone().addScaledVector(d1, len[0]), P3 = P2.clone().addScaledVector(d2, len[1]);
    aim(b1, b2.getWorldPosition(new THREE.Vector3()), d1);
    aim(b2, b3.getWorldPosition(new THREE.Vector3()), d2);
    const cur = rig.ref[f].clone().applyQuaternion(b3.getWorldQuaternion(new THREE.Quaternion()));
    const q = new THREE.Quaternion().setFromUnitVectors(cur, d3);
    const wq = b3.getWorldQuaternion(new THREE.Quaternion()), pq = b3.parent.getWorldQuaternion(new THREE.Quaternion()).invert();
    b3.quaternion.copy(pq.multiply(q.multiply(wq))); b3.updateMatrixWorld(true);
    const miss = Math.hypot(len[0] * Math.cos(t1) + len[1] * Math.cos(t2) + len[2] * Math.cos(t3) - dist, -(len[0] * Math.sin(t1) + len[1] * Math.sin(t2) + len[2] * Math.sin(t3)) - (tz - B.z));
    fs.solved = { a: +sol.a.toFixed(2), p: +sol.p.toFixed(2), miss: +miss.toFixed(1), dist: +dist.toFixed(0), dz: +(tz - B.z).toFixed(0) };
  }
}

function render(states) {
  resetBones();
  const ctx = {};
  for (const side of ["L", "R"]) {
    const hs = states[side];
    if (!hs) { S.rigs[side].wrist.position.y -= 1e4; S.rigs[side].wrist.updateMatrixWorld(true); continue; }   // not playing: out of the picture
    const rig = S.rigs[side];
    placeHand(rig, hs, ctx, 0);
    S.scene.updateMatrixWorld(true);
    for (let i = 0; i < 2; i++) {
      const sh = reachShift(rig, hs);
      placeHand(rig, hs, ctx, (ctx.shift || 0) + sh); ctx.shift = (ctx.shift || 0) + sh;
      S.scene.updateMatrixWorld(true);
      if (Math.abs(sh) < 0.5) break;
    }
    poseFingers(rig, hs, ctx);
    hs.shift = ctx.shift; ctx.shift = 0;
  }
  S.scene.updateMatrixWorld(true);
  S.last = states;
  if (S.view === "side") {
    const only = states.only;
    const hs = states[only || "R"], cx = hs ? hs.cx : S.W / 2, c = S.camera;
    c.position.set(cx + 2000, S.H * 0.45, 100); c.up.set(0, 0, 1); c.lookAt(cx, S.H * 0.45, 100); c.updateMatrixWorld(true);
  }
  S.renderer.render(S.root, S.camera);
  return S.renderer.domElement;
}

window.Hands3D = { load, setup, render, config: CFG, get ready() { return S.ready; }, _S: S };
export { load, setup, render };
