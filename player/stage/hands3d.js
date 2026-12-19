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
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const lerp = (a, b, t) => a + (b - a) * t;
const NAME_RE = /^(wrist|hand|index0[0-3]|middle0[0-3]|ring0[0-3]|pinky0[0-3]|thumb0[1-3])_([LR])_\d+$/;
const LONG = ["index", "middle", "ring", "pinky"];
const Y_AXIS = new THREE.Vector3(0, 1, 0);
const FINGERS = ["thumb", "index", "middle", "ring", "pinky"];

// ---------------------------------------------------------------------------------------------------- the look and the posture (pixels)
const CFG = {
  spanKeys: { pair: 2.7, solo: 3.05 },   // how many white keys wide the knuckles are, index to little finger (a real hand: about 3.2)
  envLight: 0.9, hemi: 0.55, keyLight: 1.5, rimLight: 0.7,   // soft room light, sky/ground light, a key light from the upper left, a pink-ish rim from the back right
  shadowDx: 0.30, shadowDy: -0.42, shadowBlur: 7, shadowOpacity: 0.40,   // the hand's shadow on the keys: where a point 1 px high falls (right, toward the player) and how it is softened
  sleeve: "#1d1c22", sleeveCover: 0.34, sleeveFit: [1.12, 1.5],   // the sleeve: colour, how far up the wrist it reaches (knuckle spans) and how much wider than the wrist it is (across, thick)
  fadeBottom: 0,            // pixels over which the wrists fade out at the bottom (0: the arms just leave the picture)
  shear: 0.62,              // oblique view: a point z pixels above the keys is drawn this many times z higher
  knuckleZ: 92,             // height of the knuckles over the keys
  sway: { z: 2.5, roll: 0.03, pitch: 0.035, yaw: 0.025, drop: 0.07, lean: 0.00008 },   // a hand is never still: slow, deterministic drifts of the wrist, and its give when a key goes down
  idleZ: { thumb: -2, index: 0, middle: 3, ring: -3, pinky: -6 },     // how high each finger hovers when it has nothing to play (px, relative): the little finger rests lower and more curled
  pitch: 0.20,              // the hand slopes down toward the fingers (radians); the wrist is higher than the knuckles
  hover: 26, hoverReach: 14, liftZ: 20, contactZ: 9,   // the height of a fingertip: resting, about to play, raised before the stroke, pressing a key
  dip: 0.65,                // how much the last joint follows the middle one (a real finger cannot bend them separately)
  thumbAhead: 34,           // the thumb plays about this far ahead of the knuckle line, and not as far ahead as the fingers do
  playBias: 34,             // the fingers play this far toward the player from where the flat stage has them: the middle of the keys, not their far end
  comfort: 0.80,            // a finger that has to play is kept within this share of its full length from its knuckle (it stays curved)
  shiftMax: 120, shiftBack: 30,   // how far the hand may go toward the far end of the keys, and back (pixels)
  azimuthThumb: 1.35,       // the thumb comes from the side of the hand: it swings much further
  azimuth: 0.62,            // a finger can swing this far (radians) from straight ahead
  spreadDrop: 30,           // how much lower the knuckles lie (px) when the hand is spread to its widest
  thumbWide: 0.95,          // in a wide stretch the thumb plays this fraction closer to the knuckle line
  thumbSpread: 2.6,         // the thumb's base moves out this many times as far as the knuckles when the hand spreads
  knuckleSpread: 0.35,      // how much further apart the knuckles go when the hand is spread to its widest (a fraction of their distance from the middle)
  tint: "auto",             // a colour multiplied into the skin (e.g. "#9a6a55"); "auto": the detailed hand is darkened to the owner's skin (matched to their photos); null: the model's own
};

const S = { ready: false };

// ---------------------------------------------------------------------------------------------------- load
// Two kinds of model are understood:
//   "pair"  a rigged pair of hands, one rig per hand (wrist_L, hand_L, index00..03_L ... thumb01..03_R)
//   "solo"  a single, detailed right hand (pulseR, handR, index_01R .. pinky_03R, thumb_baseR ..); the left hand is this hand mirrored
const bonesNamed = (bones, base) => { const re = new RegExp("^" + base + "_\\d+$"); return bones.find((b) => re.test(b.name)); };

async function load(opts) {
  Object.assign(CFG, opts.config || {});
  const gltf = await new GLTFLoader().loadAsync(opts.url);
  const scene = gltf.scene;
  const junk = []; scene.traverse((o) => { if (o.isLight || o.isCamera) junk.push(o); });   // some downloads carry their own lights and camera
  for (const o of junk) o.parent.remove(o);
  scene.traverse((o) => { if (o.isBone) o.userData.file = { p: o.position.clone(), q: o.quaternion.clone(), s: o.scale.clone() }; });   // the pose the file itself holds (for Blender)
  if (gltf.animations.length) {                       // a model that comes in a fist may carry an "open / close" animation: its first frame is the open hand
    const mixer = new THREE.AnimationMixer(scene);
    mixer.clipAction(gltf.animations[0]).play(); mixer.setTime(0);
  }
  scene.updateMatrixWorld(true);
  const bones = [];
  scene.traverse((o) => { if (o.isBone) bones.push(o); });
  for (const b of bones) b.userData.rest = { p: b.position.clone(), q: b.quaternion.clone(), s: b.scale.clone() };
  const solo = bones.some((b) => /^pulseR_\d+$/.test(b.name));
  const wp = (b) => new THREE.Vector3().setFromMatrixPosition(b.matrixWorld);
  const rigs = {};
  const tipOf = {};                                   // finger -> bones whose skin makes the fingertip
  if (solo) {
    const nb = (k) => { const b = bonesNamed(bones, k); if (!b) throw new Error("the hand model has no bone " + k); return b; };
    const rig = { side: "R", kind: "solo", wrist: nb("pulseR"), hand: nb("handR"), fingers: {}, len: {}, ref: {}, end: {} };
    for (const f of LONG) { rig.fingers[f] = [nb(f + "_01R"), nb(f + "_02R"), nb(f + "_03R")]; rig.end[f] = nb(f + "_03R_end"); tipOf[f] = [rig.fingers[f][2]]; }
    rig.fingers.thumb = [nb("thumb_baseR"), nb("thumb_01R"), nb("thumb_02R")]; rig.end.thumb = nb("thumb_03R"); tipOf.thumb = [nb("thumb_03R")];
    rigs.R = rig;
  } else {
    for (const side of ["L", "R"]) {
      const named = {};
      for (const b of bones) { const m = NAME_RE.exec(b.name); if (m && m[2] === side) named[m[1]] = b; }
      for (const k of ["wrist", "hand", "thumb01", "thumb02", "thumb03"].concat(LONG.flatMap((f) => [f + "01", f + "02", f + "03"]))) if (!named[k]) throw new Error("the hand model has no bone " + k + "_" + side);
      const rig = { side, kind: "pair", wrist: named.wrist, hand: named.hand, fingers: {}, len: {}, ref: {}, end: {} };
      for (const f of FINGERS) { rig.fingers[f] = [named[f + "01"], named[f + "02"], named[f + "03"]]; tipOf[f] = [named[f + "03"]]; }
      rigs[side] = rig;
    }
  }
  for (const rig of Object.values(rigs)) {
    rig.restWrist = rig.wrist.matrixWorld.clone();
    rig.parentInv = rig.wrist.parent.matrixWorld.clone().invert();
    rig.pivot = wp(rig.hand);
    const kc = new THREE.Vector3();
    for (const f of LONG) kc.add(wp(rig.fingers[f][0]));
    rig.vk = kc.multiplyScalar(1 / 4).sub(rig.pivot);                 // from the wrist joint to the middle of the four knuckles, at rest
    rig.span = wp(rig.fingers.index[0]).distanceTo(wp(rig.fingers.pinky[0]));   // index knuckle to little-finger knuckle
    for (const f of FINGERS) {
      const [a, b, c] = rig.fingers[f].map(wp);
      rig.len[f] = [a.distanceTo(b), b.distanceTo(c), 0];
      // the distal bone's own direction at rest, kept in the bone's frame, because it has no child to aim at
      const dir = (rig.end[f] ? wp(rig.end[f]).sub(c) : c.clone().sub(b)).normalize();
      rig.ref[f] = dir.clone().applyQuaternion(rig.fingers[f][2].getWorldQuaternion(new THREE.Quaternion()).invert());
      rig.dir0 = rig.dir0 || {}; rig.dir0[f] = dir;
    }
    // which way the model lies: fingers (f), toward the thumb (t) and out of the back of the hand (n = f x t for a right hand)
    const f0 = wp(rig.fingers.middle[2]).sub(wp(rig.fingers.middle[0])).normalize();
    const t0 = wp(rig.fingers.index[0]).sub(wp(rig.fingers.pinky[0])).normalize();
    rig.axes = { f: f0, t: t0 };
    {                                                                 // how each knuckle moves sideways when the hand spreads: the local offset that puts it 100 % further from the middle of the knuckles
      const tAx = t0.clone().addScaledVector(f0, -t0.dot(f0)).normalize(), mean = rig.vk.clone().add(rig.pivot);
      rig.knuckle = {};
      for (const f of FINGERS) {                                      // the thumb's base goes with them
        const b = rig.fingers[f][0], B = wp(b), inv = b.parent.matrixWorld.clone().invert();
        const lat = B.clone().sub(mean).dot(tAx);
        rig.knuckle[f] = B.clone().addScaledVector(tAx, lat).applyMatrix4(inv).sub(B.clone().applyMatrix4(inv));
      }
    }
    // the rotation that lays this model palm down on the keys, fingers away from the player, thumb on the right for a left hand
    if (rig.kind === "pair") rig.q0 = new THREE.Quaternion().setFromAxisAngle(Y_AXIS, Math.PI);
    else {
      const t1 = t0.clone().addScaledVector(f0, -t0.dot(f0)).normalize(), n1 = f0.clone().cross(t1);   // n: out of the back of the hand
      const A = new THREE.Matrix4().makeBasis(t1, f0, n1), Tg = new THREE.Matrix4().makeBasis(new THREE.Vector3(-1, 0, 0), new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));
      rig.q0 = new THREE.Quaternion().setFromRotationMatrix(Tg.multiply(A.invert()));
    }
  }
  // the length of every fingertip: how far the skin that belongs to the last bone reaches past it
  for (const rig of Object.values(rigs)) for (const f of FINGERS) rig.tipBone = Object.assign(rig.tipBone || {}, { [f]: rig.end[f] && rig.kind === "solo" && f === "thumb" ? rig.end[f] : rig.fingers[f][2] });
  scene.traverse((o) => {
    if (!o.isSkinnedMesh) return;
    const pos = o.geometry.attributes.position, si = o.geometry.attributes.skinIndex, sw = o.geometry.attributes.skinWeight, v = new THREE.Vector3();
    o.skeleton.update();
    const owner = new Map();                          // bone -> [rig, finger]
    for (const rig of Object.values(rigs)) for (const f of FINGERS) owner.set(rig.tipBone[f], [rig, f]);
    for (let i = 0; i < pos.count; i++) {
      let best = 0, bw = -1;
      for (let j = 0; j < 4; j++) { const w = sw.getComponent(i, j); if (w > bw) { bw = w; best = j; } }
      const hit = owner.get(o.skeleton.bones[si.getComponent(i, best)]);
      if (!hit) continue;
      const [rig, f] = hit;
      v.fromBufferAttribute(pos, i); o.applyBoneTransform(i, v); v.applyMatrix4(o.matrixWorld);   // where the skin is in the pose the model is in now
      rig.len[f][2] = Math.max(rig.len[f][2], v.sub(wp(rig.fingers[f][2])).dot(rig.dir0[f]));
    }
    o.frustumCulled = false;
    const tint = CFG.tint === "auto" ? (solo ? "#99a6bd" : null) : CFG.tint;
    if (tint && o.material) { const mats = Array.isArray(o.material) ? o.material : [o.material]; for (const mt of mats) if (mt.color) mt.color.set(tint); }
  });
  if (solo) addForearm(scene, rigs.R);
  S.scene = scene; S.bones = bones; S.rigs = rigs; S.kind = solo ? "solo" : "pair"; S.ready = true;
  return { kind: S.kind, bones: bones.length, tips: Object.fromEntries(Object.entries(rigs).map(([s, r]) => [s, FINGERS.map((f) => +r.len[f][2].toFixed(4))])) };
}


// The model ends in a hollow, dark-seamed cut at the wrist. A sleeve (a loose tube of fabric fixed to the wrist bone) covers the last bit of the wrist and carries on
// off the bottom of the stage, so no arm has to end in view. CFG.sleeve is its colour.
function addForearm(scene, rig) {
  const wp = (b) => new THREE.Vector3().setFromMatrixPosition(b.matrixWorld);
  const f = rig.axes.f, t = rig.axes.t.clone().addScaledVector(f, -rig.axes.t.dot(f)).normalize(), n = f.clone().cross(t);
  let skin = null;
  scene.traverse((o) => { if (o.isSkinnedMesh && !skin) skin = o; });
  const pos = skin.geometry.attributes.position, v = new THREE.Vector3(), c0 = wp(rig.hand);
  skin.skeleton.update();
  const pts = [];
  let low = Infinity;
  for (let i = 0; i < pos.count; i++) { v.fromBufferAttribute(pos, i); skin.applyBoneTransform(i, v); v.applyMatrix4(skin.matrixWorld); pts.push(v.clone()); low = Math.min(low, v.clone().sub(c0).dot(f)); }
  const open = low + rig.span * CFG.sleeveCover;                         // where the sleeve opens: a little up the wrist from its cut
  const ring = pts.filter((p) => Math.abs(p.clone().sub(c0).dot(f) - open) < rig.span * 0.05);
  const c = ring.reduce((a, p) => a.add(p), new THREE.Vector3()).multiplyScalar(1 / ring.length);
  let rt = 0, rn = 0;
  for (const p of ring) { const d = p.clone().sub(c); rt = Math.max(rt, Math.abs(d.dot(t))); rn = Math.max(rn, Math.abs(d.dot(n))); }
  const len = rig.span * 5, cuff = rig.span * 0.07;
  const geo = new THREE.CylinderGeometry(1, 1, len, 48, 14, true);       // local +y runs from the opening toward the elbow
  const p = geo.attributes.position, nrm = geo.attributes.normal, cols = new Float32Array(p.count * 3);
  geo.computeVertexNormals();
  for (let i = 0; i < p.count; i++) {
    const u = p.getY(i) + len / 2;                                       // distance from the opening
    const k = 1 + 0.45 * Math.min(1, u / (rig.span * 1.6));              // a loose sleeve: wider and wider away from the wrist
    p.setX(i, p.getX(i) * k); p.setZ(i, p.getZ(i) * k);
    const lit = 0.40 + 0.60 * Math.max(0, nrm.getZ(i));                  // brighter on the top of the arm, dark at its sides
    const rib = u < cuff ? 0.78 : 1;                                     // a tighter, darker rib at the opening
    cols[i * 3] = cols[i * 3 + 1] = cols[i * 3 + 2] = lit * rib;
  }
  geo.setAttribute("color", new THREE.BufferAttribute(cols, 3));
  const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: new THREE.Color(CFG.sleeve), vertexColors: true, side: THREE.DoubleSide }));
  const basis = new THREE.Matrix4().makeBasis(t.clone().multiplyScalar(rt * CFG.sleeveFit[0]), f.clone().multiplyScalar(-1), n.clone().multiplyScalar(rn * CFG.sleeveFit[1]));
  basis.setPosition(c.clone().addScaledVector(f, 0).addScaledVector(f, -len / 2).addScaledVector(f, len / 2));   // the opening sits at c; the tube runs from there toward the elbow
  basis.setPosition(c.clone().addScaledVector(f, -len / 2));
  m.matrixAutoUpdate = false;
  m.matrix.copy(rig.wrist.matrixWorld).invert().multiply(basis);
  rig.wrist.add(m);
  m.frustumCulled = false;
  rig.forearm = { rt: +rt.toFixed(3), rn: +rn.toFixed(3), len: +len.toFixed(2) };
}

// ---------------------------------------------------------------------------------------------------- setup
const LIGHTS = { key: [-300, -400, 900], rim: [500, 500, 300] };
function setup({ W, H, kw, view }) {
  S.W = W; S.H = H; S.kw = kw; S.view = view || "oblique";
  const rig0 = Object.values(S.rigs)[0];
  // pixels per unit of the model: the knuckles of a hand are about CFG.spanKeys[kind] white keys from the index to the little finger
  S.scale = kw * CFG.spanKeys[S.kind] / rig0.span;
  S.scene.scale.setScalar(S.scale);
  const r = new THREE.WebGLRenderer({ antialias: true, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true });
  r.setPixelRatio(1); r.setSize(W, H); r.setClearColor(0x000000, 0);
  r.outputColorSpace = THREE.SRGBColorSpace;
  S.renderer = r;
  const root = new THREE.Scene();
  root.add(S.scene);
  const pm = new THREE.PMREMGenerator(r);
  root.environment = pm.fromScene(new RoomEnvironment(), 0.04).texture;      // soft room light all round: what makes skin look like skin
  root.environmentIntensity = CFG.envLight;
  root.add(new THREE.HemisphereLight(0xfff4ec, 0x6a5560, CFG.hemi));
  const key = new THREE.DirectionalLight(0xfff1e6, CFG.keyLight); key.position.set(...LIGHTS.key); root.add(key);
  const rim = new THREE.DirectionalLight(0xffd6e6, CFG.rimLight); rim.position.set(...LIGHTS.rim); root.add(rim);
  S.root = root; S.key = key; S.rim = rim;
  S.blackMat = new THREE.MeshBasicMaterial({ color: 0x000000, side: THREE.DoubleSide });
  const mk = (id) => { const c = document.createElement("canvas"); c.width = W; c.height = H; c.ctx = c.getContext("2d"); return c; };
  S.out = mk(); S.shadow = mk();
  const cam = (shearX, shearY) => {                                  // an oblique orthographic camera: a point z px above the keys moves (shearX, shearY) * z px on screen
    const c = new THREE.OrthographicCamera(0, W, H, 0, 1, 6000);
    c.position.set(0, 0, 3000); c.updateMatrixWorld(true);
    const e = c.projectionMatrix.elements;
    e[8] = shearX * 2 / W; e[9] = shearY * 2 / H;                    // (z is measured from the camera, so the offsets below put z = 0, the keys, back where they were)
    e[12] += shearX * 2 / W * 3000; e[13] += shearY * 2 / H * 3000;
    c.projectionMatrixInverse.copy(c.projectionMatrix).invert();
    return c;
  };
  S.mkCam = cam;
  if (S.view === "side") S.camera = new THREE.OrthographicCamera(-W / 2, W / 2, H / 2, -H / 2, 1, 6000);   // a debugging view: from the side of the keyboard, fingers pointing right
  else S.camera = cam(0, CFG.shear);
  S.shadowCam = { plain: cam(CFG.shadowDx, CFG.shadowDy), flipped: cam(-CFG.shadowDx, CFG.shadowDy) };
  return S.out;
}

// ---------------------------------------------------------------------------------------------------- posing
const Z = new THREE.Vector3(0, 0, 1), Y = new THREE.Vector3(0, 1, 0), X = new THREE.Vector3(1, 0, 0);
const qa = (axis, ang) => new THREE.Quaternion().setFromAxisAngle(axis, ang);

function resetBones() {
  for (const b of S.bones) { const r = b.userData.rest; b.position.copy(r.p); b.quaternion.copy(r.q); b.scale.copy(r.s); }
}

// the hand spreads its fingers: the knuckles go a little further apart (k: spread in key widths, 1 = fingers side by side)
function spreadKnuckles(rig, k) {
  const f = clamp((k - 1) / 0.75, 0, 1) * CFG.knuckleSpread;
  if (f <= 0) return;
  for (const n of FINGERS) rig.fingers[n][0].position.addScaledVector(rig.knuckle[n], f * (n === "thumb" ? CFG.thumbSpread : 1));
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
  const Kz = CFG.knuckleZ + 12 * lift - 9 * pressMax + CFG.sway.z * Math.sin((hs.t || 0) * 1.1 + (side === "R" ? 1.3 : 4.1)) - CFG.spreadDrop * clamp((hs.sp / S.kw - 1) / 0.75, 0, 1);      // a hand stretched wide lies flatter
  const tt = hs.t || 0, ph = side === "R" ? 0.4 : 2.3, sw = CFG.sway;
  const w1 = Math.sin(tt * 1.37 + ph) * 0.6 + Math.sin(tt * 0.61 + ph * 1.9) * 0.4, w2 = Math.sin(tt * 0.83 + ph * 2.7) * 0.6 + Math.sin(tt * 1.91 + ph) * 0.4, w3 = Math.sin(tt * 0.47 + ph * 3.1);
  const yaw = clamp(-hs.vx * 0.00022, -0.22, 0.22) + sw.yaw * w3;
  const rollA = clamp((rsum > 0 ? 0.045 * roll / (rsum + 0.6) : 0) + sw.roll * w2 + clamp(hs.vx * sw.lean, -0.05, 0.05), -0.12, 0.12);
  const Q = qa(Z, yaw).multiply(qa(Y, rollA)).multiply(qa(X, -(CFG.pitch + sw.pitch * w1 + sw.drop * pressMax))).multiply(rig.q0);   // rig.q0 lays the model palm down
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

const PRIOR = {                                       // how each finger likes to hang when it is not asked to reach: the long fingers are straighter, the ring and little fingers curl more
  index: { a: 0.42, p: 0.70, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 }, middle: { a: 0.40, p: 0.62, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 },
  ring: { a: 0.50, p: 0.95, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 }, pinky: { a: 0.45, p: 1.10, w: 900, amin: -0.25, amax: 1.45, pmax: 1.9 },
  thumb: { a: 0.7, p: 0.4, w: 400, amin: -0.1, amax: 1.35, pmax: 1.2 },
};

const IDLE_Z = { thumb: 3, index: 4, middle: 3.5, ring: 4.5, pinky: 5 };
// where fingertip f has to be: its key's x, the y of its key (the thumb plays beside the knuckle line) and its height over the keys
function fingerTarget(f, fs, hs, shift) {
  const thumb = f === "thumb";
  const press = clamp(fs.press, 0, 1), reach = clamp(fs.reach, 0, 1), lift = clamp(fs.lift, 0, 1);
  const drift = (1 - Math.max(reach, press)) * (IDLE_Z[f] || 0) * Math.sin((hs.t || 0) * (0.9 + 0.35 * FINGERS.indexOf(f)) + FINGERS.indexOf(f) * 2.1 + (hs.cx > 540 ? 0.8 : 2.4));   // a resting finger floats up and down a little
  const tz = lerp(lerp(CFG.hover + (CFG.idleZ[f] || 0) * (1 - reach) + drift, CFG.hoverReach, reach) + CFG.liftZ * lift, CFG.contactZ, press);
  const wide = clamp((hs.sp / S.kw - 1) / 0.75, 0, 1);
  const ty = thumb ? hs.yKnuckle - (shift || 0) - CFG.thumbAhead * (1 - CFG.thumbWide * wide) + 12 * lift : fs.ty + CFG.playBias;   // a thumb stretched far out plays nearer the hand   // the thumb goes with the hand when the arm moves forward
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
    const fwd = Math.PI / 2 + ctx.yaw, lim = thumb ? CFG.azimuthThumb : CFG.azimuth;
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
    const pad = b3.getWorldPosition(new THREE.Vector3()).addScaledVector(d3, len[2]);       // where the finger pad really is now (the keys' picture coordinates, z up from the keys)
    fs.tip = { x: +pad.x.toFixed(1), y: +(S.H - pad.y).toFixed(1), z: +pad.z.toFixed(1) };
    fs.solved = { a: +sol.a.toFixed(2), p: +sol.p.toFixed(2), miss: +miss.toFixed(1), dist: +dist.toFixed(0), dz: +(tz - B.z).toFixed(0) };
  }
}

// a left hand is the right-hand model seen in a mirror: pose it as a right hand at the mirrored x and flip the picture
function mirrored(hs) {
  const fingers = {};
  for (const f in hs.fingers) fingers[f] = Object.assign({}, hs.fingers[f], { tx: S.W - hs.fingers[f].tx });
  return Object.assign({}, hs, { cx: S.W - hs.cx, vx: -hs.vx, fingers });
}

// ---- for the Blender renders.  Blender's importer misplaces some bones of this model, so the hand is skinned over there with the stage's own numbers:
// dumpInfo() gives the mesh once (bind-pose positions in the model's frame, uv, faces, which joints pull each vertex and how much), and with S.dump = true every pass keeps,
// in S.dumpFrame.R / .L, the matrix of every joint (the 3x4 that takes a bind-pose point to where the bone has put it, in the model's frame, row by row).  A skinned point is
// the sum over its four joints of weight * K * P.  The left hand is the right-hand model posed at the mirrored x.
const skinnedMeshes = () => { const out = []; S.scene.traverse((o) => { if (o.isSkinnedMesh) out.push(o); }); return out; };
function dumpBones(key) {
  const sk = skinnedMeshes()[0].skeleton, Ainv = S.scene.matrixWorld.clone().invert(), M = new THREE.Matrix4();
  const arr = new Float32Array(sk.bones.length * 12);
  sk.bones.forEach((b, j) => {
    M.copy(Ainv).multiply(b.matrixWorld).multiply(sk.boneInverses[j]);
    const e = M.elements;
    arr.set([e[0], e[4], e[8], e[12], e[1], e[5], e[9], e[13], e[2], e[6], e[10], e[14]], j * 12);
  });
  (S.dumpFrame = S.dumpFrame || {})[key] = arr;
}
const b64 = (ta) => { const u8 = new Uint8Array(ta.buffer, ta.byteOffset, ta.byteLength); let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); };
function dumpInfo() {
  S.scene.updateWorldMatrix(true, true);
  const ms = skinnedMeshes(), sk = ms[0].skeleton, v = new THREE.Vector3();
  const meshes = ms.map((m) => {
    if (m.skeleton !== sk) throw new Error("the hand's meshes do not share one skeleton");
    const g = m.geometry, pos = g.attributes.position, n = pos.count;
    const P = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) { v.fromBufferAttribute(pos, i).applyMatrix4(m.bindMatrix); P.set([v.x, v.y, v.z], i * 3); }
    const uv = g.attributes.uv ? Float32Array.from(g.attributes.uv.array) : new Float32Array(n * 2);
    const idx = g.index ? Uint32Array.from(g.index.array) : Uint32Array.from({ length: n }, (_, i) => i);
    return {
      name: m.name, n, nf: idx.length / 3, P: b64(P), uv: b64(uv), index: b64(idx),
      skinIndex: b64(Uint32Array.from(g.attributes.skinIndex.array)), skinWeight: b64(Float32Array.from(g.attributes.skinWeight.array)),
      material: m.material && m.material.name,
    };
  });
  const names = sk.bones.map((b) => b.name);
  return { bones: names, nj: names.length, wrist: names.findIndex((n) => /pulse/i.test(n)), format: "K12", meshes, scale: S.scale, W: S.W, H: S.H, sceneWorld: S.scene.matrixWorld.toArray(), shear: CFG.shear };
}
// checking: the matrices above, applied the way the file says, against where three.js puts the vertices (largest difference in pixels)
function dumpCheck() {
  S.dump = true; S.skipDraw = true;
  const hs = S.last && S.last.R;
  if (!hs) return null;
  const m = skinnedMeshes()[0], sk = m.skeleton, K = S.dumpFrame.R, P = new THREE.Vector3(), out = new THREE.Vector3();
  S.scene.updateMatrixWorld(true); sk.update();
  const g = m.geometry, pos = g.attributes.position, si = g.attributes.skinIndex, sw = g.attributes.skinWeight;
  let worst = 0; const A = S.scene.matrixWorld;
  for (let i = 0; i < pos.count; i += 37) {
    P.fromBufferAttribute(pos, i).applyMatrix4(m.bindMatrix);
    const acc = new THREE.Vector3();
    for (let c = 0; c < 4; c++) {
      const w = sw.getComponent(i, c); if (!w) continue; const j = si.getComponent(i, c), k = j * 12;
      acc.x += w * (K[k] * P.x + K[k + 1] * P.y + K[k + 2] * P.z + K[k + 3]);
      acc.y += w * (K[k + 4] * P.x + K[k + 5] * P.y + K[k + 6] * P.z + K[k + 7]);
      acc.z += w * (K[k + 8] * P.x + K[k + 9] * P.y + K[k + 10] * P.z + K[k + 11]);
    }
    acc.applyMatrix4(A);
    m.getVertexPosition(i, out).applyMatrix4(m.matrixWorld);
    worst = Math.max(worst, acc.distanceTo(out));
  }
  return worst;
}

// pose one hand (rig side `side`), draw it and its shadow on the keys into the two layers
function pass(side, hs, flip, states) {
  resetBones();
  for (const [sd, r] of Object.entries(S.rigs)) if (sd !== side) { r.wrist.position.y -= 1e4; r.wrist.updateMatrixWorld(true); }   // the other hand of a pair: out of the picture
  const rig = S.rigs[side], ctx = {};
  spreadKnuckles(rig, hs.sp / S.kw);
  placeHand(rig, hs, ctx, 0);
  S.scene.updateMatrixWorld(true);
  for (let i = 0; i < 2; i++) {
    const sh = reachShift(rig, hs);
    placeHand(rig, hs, ctx, (ctx.shift || 0) + sh); ctx.shift = (ctx.shift || 0) + sh;
    S.scene.updateMatrixWorld(true);
    if (Math.abs(sh) < 0.5) break;
  }
  poseFingers(rig, hs, ctx);
  hs.shift = ctx.shift;
  S.scene.updateMatrixWorld(true);
  if (S.dump) dumpBones(flip ? "L" : side);
  if (S.view === "side") {
    const c = S.camera;
    c.position.set(hs.cx + 2000, S.H * 0.45, 100); c.up.set(0, 0, 1); c.lookAt(hs.cx, S.H * 0.45, 100); c.updateMatrixWorld(true);
  }
  if (S.skipDraw) return;                                                              // checking only: the poses are known, no picture needed
  const into = (cv, flipped) => {
    const g = cv.ctx;
    if (flipped) { g.save(); g.translate(S.W, 0); g.scale(-1, 1); g.drawImage(S.renderer.domElement, 0, 0); g.restore(); } else g.drawImage(S.renderer.domElement, 0, 0);
  };
  S.key.position.set(flip ? -LIGHTS.key[0] : LIGHTS.key[0], LIGHTS.key[1], LIGHTS.key[2]);
  S.rim.position.set(flip ? -LIGHTS.rim[0] : LIGHTS.rim[0], LIGHTS.rim[1], LIGHTS.rim[2]);
  S.renderer.render(S.root, S.camera);
  into(S.out, flip);
  if (S.view !== "side") {
    S.root.overrideMaterial = S.blackMat;                                              // the shadow: the hand flattened onto the keys along the light
    S.renderer.render(S.root, flip ? S.shadowCam.flipped : S.shadowCam.plain);
    S.root.overrideMaterial = null;
    into(S.shadow, flip);
  }
}

function render(states) {
  S.out.ctx.clearRect(0, 0, S.W, S.H); S.shadow.ctx.clearRect(0, 0, S.W, S.H);
  const sides = S.view === "side" ? [states.only || "R"] : ["L", "R"];
  for (const side of sides) {
    const hs = states[side]; if (!hs) continue;
    if (S.kind === "solo" && side === "L") {
      const m = mirrored(hs);
      pass("R", m, true, states);
      for (const f in hs.fingers) { hs.fingers[f].solved = m.fingers[f].solved; const tp = m.fingers[f].tip; hs.fingers[f].tip = { x: +(S.W - tp.x).toFixed(1), y: tp.y, z: tp.z }; }
      hs.shift = m.shift;
    } else pass(side, hs, false, states);
  }
  S.last = states;
  return S.out;
}

window.Hands3D = { load, setup, render, dumpInfo, dumpCheck, config: CFG, get ready() { return S.ready; }, get shadow() { return S.shadow; }, _S: S };
export { load, setup, render };
