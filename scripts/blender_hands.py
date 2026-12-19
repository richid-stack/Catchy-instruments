#!/usr/bin/env python3
"""Photoreal hands for the playing video, rendered with Blender (Cycles) from the poses the stage computes.

The stage (player/stage, capture.js --export-poses) plans the playing and poses the rigged hand for every frame; this script takes those poses,
puts the same hand model in a Blender scene (skin that lets light through, a fabric sleeve, soft light, shadows that fall on the keys), looks at it
with the same oblique view the stage uses, and renders only the hands and their shadows on a transparent background. The picture of the stage
without hands (capture.js --nohands) goes under it.

It runs with the `bpy` package (pip install bpy==5.3.1), nothing else of Blender is needed:

  python scripts/blender_hands.py --glb model.glb --poses inputs/elise/poses --frames 600,900 --out out
  python scripts/blender_hands.py ... --range 0 1515 1            (every frame; the workflow cuts this into chunks)
  add --bg-dir <dir with bg-<frame>.png>  to write the finished frames too (hands on top of the stage picture)

Coordinates: Blender's world is the stage's world divided by the model scale (poses.json "scale"): X right on the picture, Y up the picture, Z up from the keys.
"""
import argparse
import itertools
import json
import math
import os
import re
import sys
import time

import bpy
import numpy as np
from mathutils import Euler, Matrix, Quaternion, Vector

ap = argparse.ArgumentParser()
ap.add_argument("--glb", required=True)
ap.add_argument("--poses", required=True, help="prefix of the .json and .f32 written by capture.js --export-poses")
ap.add_argument("--frames", default="", help="comma separated frame numbers")
ap.add_argument("--range", nargs=3, type=int, metavar=("FIRST", "END", "STEP"))
ap.add_argument("--samples", type=int, default=64)
ap.add_argument("--out", default="out")
ap.add_argument("--bg-dir", default="")
ap.add_argument("--tint", default="0.60,0.65,0.74", help="sRGB multiplier for the skin (the owner's skin tone)")
ap.add_argument("--sss", type=float, default=0.45, help="how much of the skin's light goes in under the surface")
ap.add_argument("--inspect", action="store_true", help="print what the model contains")
ap.add_argument("--top", type=int, default=560, help="first picture row (of the stage's 1184) that is rendered")
ap.add_argument("--sleeve", default="0.018,0.018,0.022")
ap.add_argument("--rest", default="auto", help="which pose of the stage's model is the armature's rest: anim, file, bind or auto")
ap.add_argument("--res", type=float, default=1.0, help="render size factor (0.5 for quick looks)")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)

meta = json.load(open(args.poses + ".json"))
NB, FRAMES, SCALE, W, H, SHEAR = len(meta["bones"]), meta["frames"], meta["scale"], meta["W"], meta["H"], meta["shear"]
poses = np.fromfile(args.poses + ".f32", dtype="<f4").reshape(FRAMES, 2, NB, 7)         # [frame][0 = left, 1 = right][bone][x y z qx qy qz qw]: where every bone is, in the model's own space
norm = lambda n: re.sub(r"[^0-9A-Za-z]+", "", n).lower()                       # the stage drops the dots of Blender's bone names
want = {norm(n): i for i, n in enumerate(meta["bones"])}

# ------------------------------------------------------------------------------------------------ the scene
bpy.ops.wm.read_factory_settings(use_empty=True)
try:
    bpy.ops.preferences.addon_enable(module="io_scene_gltf2")
except Exception as e:
    print("addon enable:", e)
scn = bpy.context.scene
Cg = Matrix.Rotation(math.radians(90), 4, "X")                                         # glTF (y up) to Blender (z up)


def import_hand(tag, mirror):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=args.glb)
    new = [o for o in bpy.data.objects if o not in before]
    for o in [o for o in new if o.type in ("LIGHT", "CAMERA") or (o.type == "MESH" and "icosphere" in o.name.lower())]:   # lights, cameras and a helper ball come with the model
        bpy.data.objects.remove(o, do_unlink=True)
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new("hand_" + tag, None)
    scn.collection.objects.link(root)
    # the model's own numbers are the stage's numbers (divided by the scale), so the imported hand is turned back from Blender's z-up
    root.matrix_world = Matrix.Identity(4)                                                # the turn into the model's frame is worked out below, from where the bones are
    for o in new:
        if o.parent is None or o.parent not in new:
            o.parent = root
            o.matrix_parent_inverse = Matrix.Identity(4)
    arm = next(o for o in new if o.type == "ARMATURE")
    meshes = [o for o in new if o.type == "MESH"]
    for o in new:
        o.name = tag + "_" + o.name
    return arm, meshes, root


armL, meshL, rootL = import_hand("L", True)
armR, meshR, rootR = import_hand("R", False)
bpy.context.view_layer.update()

if args.inspect:
    for tag, arm, meshes in (("R", armR, meshR),):
        print(f"[{tag}] armature {arm.name}: {len(arm.data.bones)} bones; meshes {[m.name + ':' + str(len(m.data.vertices)) for m in meshes]}")
        print("bones:", [b.name for b in arm.data.bones][:80])
        for m in meshes:
            for s in m.material_slots:
                mat = s.material
                print("material", mat.name, [(n.type, n.name) for n in mat.node_tree.nodes])
    sys.stdout.flush()

# bones of the Blender armature that go with the stage's bones
def bone_map(arm):
    out = {}
    for b in arm.data.bones:
        i = want.get(norm(b.name))
        if i is not None:
            out[b.name] = i
    missing = [n for n in meta["bones"] if norm(n) not in {norm(b.name) for b in arm.data.bones}]
    print(f"{arm.name}: {len(out)} bones matched, stage bones without a Blender bone: {missing[:12]}")
    return out


mapL, mapR = bone_map(armL), bone_map(armR)


def depth(b):
    d = 0
    while b.parent:
        b = b.parent
        d += 1
    return d


def order(arm, mp):
    return sorted([arm.data.bones[n] for n in mp], key=depth)


ordL, ordR = order(armL, mapL), order(armR, mapR)


def rotations():
    out = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            rows = [[0, 0, 0] for _ in range(3)]
            for r, (c, sg) in enumerate(zip(perm, signs)):
                rows[r][c] = sg
            M = Matrix(rows)
            if M.determinant() > 0:
                out.append(M.to_4x4())
    return out


# Which turn of the imported hand, and which pose of the stage's model, is the one Blender has?  Compared on the bone heads of the right hand (bones that sit at the origin
# are the unused control bones and say nothing).
cand = {}
for k in meta["rests"]:
    cand[k] = [Matrix.Translation(v[:3]) @ Quaternion((v[6], v[3], v[4], v[5])).to_matrix().to_4x4() for v in meta["rests"][k]]
heads = []
for b in armR.data.bones:
    i = want.get(norm(b.name))
    if i is not None and (armR.matrix_world @ b.matrix_local).translation.length > 1e-6:
        heads.append((i, (armR.matrix_world @ b.matrix_local).translation.copy()))
if args.inspect:
    for b in armR.data.bones:
        i = want.get(norm(b.name))
        if i is not None:
            print(f"  {b.name:24s} head_local {tuple(round(v, 3) for v in b.head_local)}  world {tuple(round(v, 3) for v in (armR.matrix_world @ b.matrix_local).translation)}  anim {tuple(round(v, 3) for v in cand['anim'][i].translation)}  file {tuple(round(v, 3) for v in cand['file'][i].translation)}  bind {tuple(round(v, 3) for v in cand['bind'][i].translation)}")
best = None
for k, mats in cand.items():
    for R in rotations():
        num = den = 0.0
        for i, h in heads:
            c = mats[i].translation
            num += (R @ h).dot(c); den += c.dot(c)
        sc = num / den if den > 0 else 1.0
        errs = [((R @ h) - sc * mats[i].translation).length for i, h in heads if mats[i].translation.length > 1e-6]
        e = sum(errs) / max(1, len(errs))
        if best is None or e < best[0]:
            best = (e, k, R, sc, len(errs))
    print(f"rest candidate {k}: best so far {best[0]:.5f} ({best[1]})")
err, REST_NAME, RROT, RSCALE, nerr = best
if args.rest != "auto":
    REST_NAME = args.rest
print(f"hand turned by\n{RROT.to_3x3()}\nrest pose: {REST_NAME}, translation scale {RSCALE:.4f}, mean head error {err:.5f} over {nerr} bones")
rootR.matrix_world = RROT
rootL.matrix_world = Matrix.Translation((W / SCALE, 0, 0)) @ Matrix.Scale(-1, 4, (1, 0, 0)) @ RROT
bpy.context.view_layer.update()
rest = {}                                                                              # world matrices of the bones at rest


def keep_rest(arm):
    for b in arm.data.bones:
        rest[(arm.name, b.name)] = arm.matrix_world @ b.matrix_local


for a in (armL, armR):
    keep_rest(a)


def trs(v):
    x, y, z, qx, qy, qz, qw = [float(t) for t in v]
    return Matrix.Translation((x, y, z)) @ Quaternion((qw, qx, qy, qz)).to_matrix().to_4x4()


REST = []
for m in cand[REST_NAME]:
    m2 = m.copy(); m2.translation = m.translation * RSCALE
    REST.append(m2)
Fm = Matrix.Translation((W / SCALE, 0, 0)) @ Matrix.Scale(-1, 4, (1, 0, 0))


def pose_arm(arm, ordered, mp, data, mirror):
    inv = arm.matrix_world.inverted()
    F = Fm if mirror else Matrix.Identity(4)
    for b in ordered:
        i = mp[b.name]
        D = F @ (trs(data[i]) @ REST[i].inverted()) @ F.inverted()                      # how far the bone moved from its rest, in the world, mirrored for the left hand
        pb = arm.pose.bones[b.name]
        pb.matrix = inv @ (D @ rest[(arm.name, b.name)])


# ------------------------------------------------------------------------------------------------ skin and sleeve
tint = [float(v) for v in args.tint.split(",")]
lin = lambda c: ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92
# the length of the hand (wrist to the tip of the middle finger), to know how big a centimetre is in the model's units
hand_len = hand_len_local = 1.0
try:
    h = armR.data.bones
    tip = [b for b in h if "middle" in b.name.lower() and "tip" in b.name.lower() and "end" not in b.name.lower()]
    wr = [b for b in h if "pulse" in b.name.lower()]
    if tip and wr:
        hand_len_local = (tip[0].head_local - wr[0].head_local).length
        hand_len = ((armR.matrix_world @ tip[0].head_local) - (armR.matrix_world @ wr[0].head_local)).length
except Exception as e:
    print("hand length:", e)
cm = (3.05 * W / 31 / SCALE) / 7.5                                                      # the model hand spans 3.05 white keys across the knuckles: an adult hand is about 7.5 cm there
print(f"hand length {hand_len:.3f} units (armature space {hand_len_local:.3f}, object scale {armR.matrix_world.to_scale()[:]}), 1 cm = {cm:.4f} units")


def skin_material(mat):
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    src = bsdf.inputs["Base Color"].links[0].from_socket if bsdf.inputs["Base Color"].is_linked else None
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs[0].default_value = 1.0
    mul.inputs[7].default_value = (lin(tint[0]), lin(tint[1]), lin(tint[2]), 1)
    if src is not None:
        nt.links.new(src, mul.inputs[6])
    else:
        mul.inputs[6].default_value = bsdf.inputs["Base Color"].default_value
    nt.links.new(mul.outputs[2], bsdf.inputs["Base Color"])
    def put(name, v):
        if name in bsdf.inputs:
            bsdf.inputs[name].default_value = v
    put("Subsurface Weight", args.sss)
    put("Subsurface Radius", (1.0, 0.28, 0.14))
    put("Subsurface Scale", 1.2 * cm)                                                   # about a centimetre of light spreads under the skin
    put("Roughness", 0.42)
    put("Metallic", 0.0)
    put("Specular IOR Level", 0.45)
    # the creases and veins are darker in the picture of the skin: let them dip a little
    if src is not None:
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(src, bw.inputs[0])
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.35
        bump.inputs["Distance"].default_value = 0.15 * cm
        nt.links.new(bw.outputs[0], bump.inputs["Height"])
        nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])


for m in meshL + meshR:
    for s in m.material_slots:
        if s.material and s.material.use_nodes:
            skin_material(s.material)
    if m.data.shape_keys is None:
        pass
    for mod in m.modifiers:
        if mod.type == "ARMATURE":
            mod.use_deform_preserve_volume = False


def build_sleeve(arm, ordered, tag):
    """A loose dark sleeve: a tube round the wrist that opens up the forearm, bound to the wrist bone so it follows it (cloth comes later)."""
    import bmesh
    wr = [b for b in arm.data.bones if "pulse" in b.name.lower()][0]
    mid = [b for b in arm.data.bones if "middle" in b.name.lower() and "01" in b.name][0]
    c = wr.head_local.copy()                                                            # everything here in the armature's own (rest) space, where the skinning works
    f = (mid.head_local - c).normalized()                                               # along the hand, towards the fingers
    up = arm.matrix_world.inverted().to_3x3() @ Vector((0, 0, 1))                       # the way up from the keys
    side = f.cross(up).normalized()
    up2 = side.cross(f).normalized()
    hl = hand_len_local
    r0, length = 0.34 * hl, 1.9 * hl
    me = bpy.data.meshes.new("sleeve_" + tag)
    bm = bmesh.new()
    rings, seg = 28, 64
    prev = None
    for i in range(rings + 1):
        u = i / rings
        # starts a little up the wrist from its cut, then flares out loosely
        centre = c - f * (0.12 * hl + u * length)
        rad = r0 * (1.12 + 0.55 * u * u + 0.10 * math.sin(u * 9.0))
        ring = []
        for j in range(seg):
            a = 2 * math.pi * j / seg
            ring.append(bm.verts.new(centre + side * math.cos(a) * rad * 1.08 + up2 * math.sin(a) * rad * 0.92))
        if prev:
            for j in range(seg):
                bm.faces.new((prev[j], prev[(j + 1) % seg], ring[(j + 1) % seg], ring[j]))
        prev = ring
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("sleeve_" + tag, me)
    scn.collection.objects.link(ob)
    ob.parent = arm.parent
    ob.matrix_parent_inverse = Matrix.Identity(4)
    ob.matrix_world = arm.matrix_world.copy()
    vg = ob.vertex_groups.new(name=wr.name)
    vg.add(list(range(len(me.vertices))), 1.0, "REPLACE")
    mod = ob.modifiers.new("arm", "ARMATURE")
    mod.object = arm
    for p in me.polygons:
        p.use_smooth = True
    sub = ob.modifiers.new("subsurf", "SUBSURF")
    sub.levels = sub.render_levels = 1
    # a dark woven fabric
    mat = bpy.data.materials.new("sleeve")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    col = [lin(float(v)) for v in args.sleeve.split(",")]
    bsdf.inputs["Base Color"].default_value = (col[0] * 6, col[1] * 6, col[2] * 6, 1)   # sRGB-ish values given; kept dark
    bsdf.inputs["Roughness"].default_value = 0.85
    for name, v in (("Sheen Weight", 0.8), ("Sheen Roughness", 0.5)):
        if name in bsdf.inputs:
            bsdf.inputs[name].default_value = v
    tex = nt.nodes.new("ShaderNodeTexBrick")
    tex.inputs["Scale"].default_value = 260
    tex.inputs["Mortar Size"].default_value = 0.02
    tex.inputs["Brick Width"].default_value = 1.0
    tex.inputs["Row Height"].default_value = 0.5
    tex.offset = 0.5
    coord = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(coord.outputs["UV"], tex.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.05 * cm
    nt.links.new(tex.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    ob.data.materials.append(mat)
    uv = me.uv_layers.new(name="UVMap")
    for p in me.polygons:                                                              # a plain wrap of the weave: round the tube and along it
        for k, li in enumerate(p.loop_indices):
            vi = me.loops[li].vertex_index
            ring_i, seg_j = divmod(vi, seg)
            uv.data[li].uv = (seg_j / seg * 4, ring_i / rings * 2)
    return ob


sleeves = [build_sleeve(armL, ordL, "L"), build_sleeve(armR, ordR, "R")]

# ------------------------------------------------------------------------------------------------ the keys' plane (only to catch shadows), light, camera
bpy.ops.mesh.primitive_plane_add(size=60, location=(W / SCALE / 2, H / SCALE / 2, 0))
plane = bpy.context.active_object
plane.name = "keys"
plane.is_shadow_catcher = True

world = bpy.data.worlds.new("room")
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs["Color"].default_value = (0.42, 0.43, 0.47, 1)
bg.inputs["Strength"].default_value = 0.85
scn.world = world


def sun(name, direction, energy, colour, angle):
    d = Vector(direction).normalized()
    ld = bpy.data.lights.new(name, "SUN")
    ld.energy, ld.color, ld.angle = energy, colour, math.radians(angle)
    ob = bpy.data.objects.new(name, ld)
    scn.collection.objects.link(ob)
    ob.rotation_euler = (-d).to_track_quat("Z", "Y").to_euler()
    return ob


sun("key", (0.30, 0.40, -0.87), 3.4, (1.0, 0.96, 0.9), 9)                               # the stage's key light: from the left, near the player, high
sun("rim", (-0.7, -0.7, -0.4), 1.2, (0.85, 0.9, 1.0), 14)

th = math.atan(SHEAR)
cam_d = bpy.data.cameras.new("cam")
cam_d.type = "ORTHO"
cam_d.ortho_scale = W / SCALE                                                          # the picture is W wide
cam_d.clip_start, cam_d.clip_end = 0.1, 200
cam = bpy.data.objects.new("cam", cam_d)
scn.collection.objects.link(cam)
target = Vector((W / SCALE / 2, H / SCALE / 2, 0))
cam.rotation_euler = (th, 0, 0)                                                         # looks forward and down so that a point z high is drawn SHEAR * z higher
cam.location = target + Vector((0, -math.sin(th), math.cos(th))) * 20
scn.camera = cam
RW, RH = round(W / math.cos(th) * args.res), round(H * args.res)                        # rendered a little wider; squeezed back to W afterwards
scn.render.resolution_x, scn.render.resolution_y, scn.render.resolution_percentage = RW, RH, 100
scn.render.use_border = True
scn.render.use_crop_to_border = True
scn.render.border_min_x, scn.render.border_max_x = 0.0, 1.0
scn.render.border_min_y, scn.render.border_max_y = 0.0, 1.0 - args.top / H
scn.render.film_transparent = True
scn.render.image_settings.file_format = "PNG"
scn.render.image_settings.color_mode = "RGBA"
scn.render.image_settings.color_depth = "8"
scn.view_settings.view_transform = "Standard"
scn.view_settings.look = "None"
scn.render.engine = "CYCLES"
cy = scn.cycles
cy.device = "CPU"
cy.samples = args.samples
cy.use_denoising = True
cy.denoiser = "OPENIMAGEDENOISE"
cy.max_bounces = 6
cy.diffuse_bounces = 3
cy.glossy_bounces = 3
cy.sample_clamp_indirect = 8
scn.render.threads_mode = "AUTO"

# ------------------------------------------------------------------------------------------------ render
if args.frames:
    todo = [int(v) for v in args.frames.split(",") if v != ""]
elif args.range:
    todo = list(range(args.range[0], min(args.range[1], FRAMES), args.range[2]))
else:
    todo = []
print(f"rendering {len(todo)} frames, {RW}x{RH} crop from row {args.top}, {args.samples} samples", flush=True)

try:
    from PIL import Image
except ImportError:
    Image = None

t_all = time.time()
for n, k in enumerate(todo):
    t0 = time.time()
    pose_arm(armL, ordL, mapL, poses[k, 0], True)
    pose_arm(armR, ordR, mapR, poses[k, 1], False)
    bpy.context.view_layer.update()
    raw = os.path.join(args.out, f"raw-{k:05d}.png")
    scn.render.filepath = raw
    bpy.ops.render.render(write_still=True)
    if Image:
        im = Image.open(raw).convert("RGBA")
        im = im.resize((W, round(H - args.top)), Image.LANCZOS)                         # the squeeze back from the wider render
        hands = os.path.join(args.out, f"hands-{k:05d}.png")
        im.save(hands)
        os.remove(raw)
        if args.bg_dir and os.path.exists(os.path.join(args.bg_dir, f"bg-{k}.png")):
            bgim = Image.open(os.path.join(args.bg_dir, f"bg-{k}.png")).convert("RGBA")
            bgim.alpha_composite(im, (0, 615 + args.top))
            bgim.convert("RGB").save(os.path.join(args.out, f"frame-{k:05d}.png"))
    print(f"frame {k}: {time.time() - t0:.1f} s ({n + 1}/{len(todo)})", flush=True)
print(f"done in {time.time() - t_all:.0f} s")
