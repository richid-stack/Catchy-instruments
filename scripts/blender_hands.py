#!/usr/bin/env python3
"""Photoreal hands for the playing video, rendered with Blender (Cycles) from the poses the stage computes.

The stage (player/stage, capture.js --export-poses) plans the playing and poses the rigged hand for every frame.  Blender's importer misplaces some bones of
the model, so the hand is not imported: the stage writes the mesh (<prefix>.mesh.json) and, for every frame, the matrix of every joint (<prefix>.f32), and this script
skins the mesh with them (the same sum three.js does) and puts it in a Blender scene (skin that lets light through, a fabric sleeve, soft light, shadows that fall on the keys), looks at it
with the same oblique view the stage uses, and renders only the hands and their shadows on a transparent background. The picture of the stage
without hands (capture.js --nohands) goes under it.

It runs with the `bpy` package (pip install bpy==5.3.1), nothing else of Blender is needed:

  python scripts/blender_hands.py --glb model.glb --poses inputs/elise/poses --frames 600,900 --out out
  python scripts/blender_hands.py ... --range 0 1515 1            (every frame; the workflow cuts this into chunks)
  add --bg-dir <dir with bg-<frame>.png>  to write the finished frames too (hands on top of the stage picture)

Coordinates: Blender's world is the stage's world divided by the model scale (poses.json "scale"): X right on the picture, Y up the picture, Z up from the keys.
"""
import argparse
import base64
import json
import math
import os
import struct
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix, Vector

ap = argparse.ArgumentParser()
ap.add_argument("--glb", required=True)
ap.add_argument("--poses", required=True, help="prefix of the .json and .f32 written by capture.js --export-poses")
ap.add_argument("--frames", default="", help="comma separated frame numbers")
ap.add_argument("--range", nargs=3, type=int, metavar=("FIRST", "END", "STEP"))
ap.add_argument("--samples", type=int, default=64)
ap.add_argument("--out", default="out")
ap.add_argument("--bg-dir", default="")
ap.add_argument("--skin-dir", default="", help="folder with albedo.png, rough.png, detail.png made by scripts/skin_from_photos.py from the owner's photos")
ap.add_argument("--tint", default="0.60,0.65,0.74", help="sRGB multiplier for the skin (the owner's skin tone)")
ap.add_argument("--sss", type=float, default=0.12, help="how much of the skin's light goes in under the surface")
ap.add_argument("--inspect", action="store_true", help="print what the model contains")
ap.add_argument("--top", type=int, default=560, help="first picture row (of the stage's 1184) that is rendered")
ap.add_argument("--sleeve", default="0.03,0.03,0.04", help="sRGB colour of the sleeve")
ap.add_argument("--res", type=float, default=1.0, help="render size factor (0.5 for quick looks)")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)

meta = json.load(open(args.poses + ".json"))
NJ, FRAMES, SCALE, W, H, SHEAR = meta["nj"], meta["frames"], meta["scale"], meta["W"], meta["H"], meta["shear"]
Kall = np.fromfile(args.poses + ".f32", dtype="<f4").reshape(FRAMES, 2, NJ, 3, 4)       # [frame][0 = left, 1 = right][joint]: takes a bind-pose point to where the joint puts it
mesh = json.load(open(args.poses + ".mesh.json"))["meshes"][0]
dec = lambda key, dt, shape: np.frombuffer(base64.b64decode(mesh[key]), dtype=dt).reshape(shape)
NV, NF = mesh["n"], mesh["nf"]
P0 = dec("P", "<f4", (NV, 3)).astype(np.float64)
UV = dec("uv", "<f4", (NV, 2))
FACES = dec("index", "<u4", (NF, 3)).astype(np.int64)
SI = dec("skinIndex", "<u4", (NV, 4)).astype(np.int64)
SW = dec("skinWeight", "<f4", (NV, 4)).astype(np.float64)
WRIST = meta["wrist"]
print(f"hand mesh: {NV} vertices, {NF} faces, {NJ} joints, wrist joint {WRIST} ({meta['bones'][WRIST]})")

# ------------------------------------------------------------------------------------------------ the scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
Fm = Matrix.Translation((W / SCALE, 0, 0)) @ Matrix.Scale(-1, 4, (1, 0, 0))             # the left hand is the right-hand model seen in a mirror, at the mirrored x
cm = 0.10                                                                               # about one centimetre in the model's units (the posed hand is about 2.15 units from the wrist to the tip of the middle finger)


def glb_texture(path, out_dir, material):
    """The picture of the skin (base colour) inside the model file."""
    data = open(path, "rb").read()
    off, js, binc = 12, None, None
    while off < len(data):
        clen, ctype = struct.unpack("<II", data[off:off + 8])
        chunk = data[off + 8:off + 8 + clen]
        off += 8 + clen
        if ctype == 0x4E4F534A:
            js = json.loads(chunk)
        elif ctype == 0x004E4942:
            binc = chunk
    mats = js["materials"]
    m = next((x for x in mats if x.get("name") == material), mats[0])
    tex = js["textures"][m["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    img = js["images"][tex["source"]]
    bv = js["bufferViews"][img["bufferView"]]
    raw = binc[bv.get("byteOffset", 0): bv.get("byteOffset", 0) + bv["byteLength"]]
    ext = "jpg" if "jpeg" in img.get("mimeType", "jpeg") else "png"
    fn = os.path.join(out_dir, "skin." + ext)
    open(fn, "wb").write(raw)
    return fn


SKIN_PICTURE = glb_texture(args.glb, args.out, mesh.get("material"))
tint = [float(v) for v in args.tint.split(",")]
lin = lambda c: ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92


def skin_material():
    mat = bpy.data.materials.new("skin")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]

    def image(path, colour):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(path)
        n.image.colorspace_settings.name = "sRGB" if colour else "Non-Color"
        n.interpolation = "Cubic"
        return n

    skin_dir = args.skin_dir
    have = skin_dir and all(os.path.exists(os.path.join(skin_dir, f)) for f in ("albedo.png", "rough.png", "detail.png"))
    tex = image(os.path.join(skin_dir, "albedo.png") if have else SKIN_PICTURE, True)
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs[0].default_value = 1.0
    mul.inputs[7].default_value = (lin(tint[0]), lin(tint[1]), lin(tint[2]), 1)
    nt.links.new(tex.outputs["Color"], mul.inputs[6])
    nt.links.new(mul.outputs[2], bsdf.inputs["Base Color"])

    def put(name, v):
        if name in bsdf.inputs:
            bsdf.inputs[name].default_value = v
    put("Subsurface Weight", args.sss)
    put("Subsurface Radius", (1.0, 0.35, 0.22))
    put("Subsurface Scale", 0.25 * cm)                                                  # a couple of millimetres of light spread under the skin
    put("Metallic", 0.0)
    put("Specular IOR Level", 0.4)
    put("Coat Weight", 0.0)                                                            # the thin oily layer: a soft glint on the knuckles
    put("Coat Roughness", 0.32)
    if have:
        rough = image(os.path.join(skin_dir, "rough.png"), False)
        nt.links.new(rough.outputs["Color"], bsdf.inputs["Roughness"])
        height = image(os.path.join(skin_dir, "detail.png"), False)
        src_h = height.outputs["Color"]
    else:
        put("Roughness", 0.5)
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(tex.outputs["Color"], bw.inputs[0])
        src_h = bw.outputs[0]
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.004                                      # about half a millimetre from the bottom of a crease to the top
    nt.links.new(src_h, bump.inputs["Height"])
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    return mat


SKIN = skin_material()
# vertices at the same place (the seams of the picture of the skin) share their normals, so the hand shows no seams
_, WELD = np.unique(np.round(P0 * 1e4).astype(np.int64), axis=0, return_inverse=True)
WELD = WELD.reshape(-1)
NWELD = WELD.max() + 1


REP = np.zeros(NWELD, dtype=np.int64)
REP[WELD[::-1]] = np.arange(NV)[::-1]                                                   # one vertex of each group of vertices that sit at the same place
WFACES = WELD[FACES]


def make_hand(tag, mirror):
    me = bpy.data.meshes.new("hand_" + tag)
    me.from_pydata(P0[REP].tolist(), [], WFACES.tolist())                               # welded: the seams of the skin picture are not seams of the surface (the picture keeps its own uv per corner)
    uv = me.uv_layers.new(name="UVMap")
    uv.data.foreach_set("uv", np.stack([UV[:, 0], 1.0 - UV[:, 1]], 1)[FACES.reshape(-1)].astype(np.float32).reshape(-1))   # glTF's v runs downwards
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), dtype=bool))
    me.materials.append(SKIN)
    ob = bpy.data.objects.new("hand_" + tag, me)
    scn.collection.objects.link(ob)
    ob.matrix_world = Fm if mirror else Matrix.Identity(4)
    sub = ob.modifiers.new("subsurf", "SUBSURF")
    sub.levels = sub.render_levels = 1
    sub.boundary_smooth = "PRESERVE_CORNERS"
    return ob


def skin_positions(Kf):
    """Kf: (joints, 3, 4).  The sum over the four joints of a vertex of weight * K * P."""
    Kv = (SW[:, :, None, None] * Kf[SI].astype(np.float64)).sum(1)
    return np.einsum("nij,nj->ni", Kv[:, :, :3], P0) + Kv[:, :, 3]


handL, handR = make_hand("L", True), make_hand("R", False)


def put_hand(ob, Kf):
    pos = skin_positions(Kf)[REP]
    ob.data.vertices.foreach_set("co", pos.astype(np.float32).reshape(-1))
    ob.data.update()


# ---- the sleeve: a loose tube round the wrist, built in the mesh's own (bind-pose) space and carried by the wrist joint's matrix
def wrist_frame():
    ring = P0[P0[:, 1] < P0[:, 1].min() + 0.012]                                        # the cut end of the model at the wrist
    c = ring.mean(0)
    u, sv, vt = np.linalg.svd(ring - c, full_matrices=False)
    fwd = vt[2]                                                                         # the thinnest direction of the cut: along the arm
    finger = (P0 * (SW * np.isin(SI, [j for j, n in enumerate(meta["bones"]) if any(f in n for f in ("index", "middle", "ring", "pinky")) and "Ctrl" not in n and "tip" not in n])).sum(1)[:, None]).sum(0)
    wsum = (SW * np.isin(SI, [j for j, n in enumerate(meta["bones"]) if any(f in n for f in ("index", "middle", "ring", "pinky")) and "Ctrl" not in n and "tip" not in n])).sum()
    if fwd.dot(finger / wsum - c) < 0:
        fwd = -fwd
    side = vt[0] - fwd * vt[0].dot(fwd)
    side /= np.linalg.norm(side)
    up = np.cross(side, fwd)
    # which way is up depends on the pose: take the side that points up (z) when the hand lies flat (frame 0, right hand)
    if (Kall[0, 1, WRIST, :, :3] @ up)[2] < 0:
        up = -up
    ra = np.abs((ring - c) @ side).max()
    rb = np.abs((ring - c) @ up).max()
    return c, fwd, side, up, ra, rb


SC, SF, SS, SU, RA, RB = wrist_frame()
print(f"wrist: centre {SC.round(3)}, along the arm {SF.round(3)}, half width {RA:.3f}, half thickness {RB:.3f}")


def sleeve_geometry():
    rings, seg = 40, 64
    length = 4.2 * RA * 2.0                                                             # the sleeve reaches back along the forearm
    verts = []
    for i in range(rings + 1):
        u = i / rings
        centre = SC + SF * (0.30 * RA) - SF * (u * length)
        # a snug cuff at the wrist that opens up the arm, with a few soft folds
        grow = 1.0 + 0.62 * (u ** 1.6)
        for j in range(seg):
            a = 2 * math.pi * j / seg
            fold = 1.0 + 0.10 * u * math.sin(9.0 * u + 3.0 * a) + 0.06 * u * math.sin(2.0 * a + 13.0 * u) + 0.03 * math.sin(5.0 * a + 4.0 * u)
            verts.append(centre + SS * math.cos(a) * RA * 1.55 * grow * fold + SU * math.sin(a) * RB * 2.1 * grow * fold)
    faces = []
    for i in range(rings):
        for j in range(seg):
            a, b = i * seg + j, i * seg + (j + 1) % seg
            faces.append((a, b, b + seg, a + seg))
    return np.array(verts), faces, rings, seg


SV0, SFACES, SRINGS, SSEG = sleeve_geometry()


def make_sleeve(tag, mirror):
    import bmesh
    me = bpy.data.meshes.new("sleeve_" + tag)
    me.from_pydata(SV0.tolist(), [], SFACES)
    for p in me.polygons:
        p.use_smooth = True
    uv = me.uv_layers.new(name="UVMap")
    for p in me.polygons:                                                               # a plain wrap of the weave: round the tube and along it
        for li in p.loop_indices:
            ring_i, seg_j = divmod(me.loops[li].vertex_index, SSEG)
            uv.data[li].uv = (seg_j / SSEG * 4, ring_i / SRINGS * 2)
    ob = bpy.data.objects.new("sleeve_" + tag, me)
    scn.collection.objects.link(ob)
    ob.matrix_world = Fm if mirror else Matrix.Identity(4)
    sol = ob.modifiers.new("thickness", "SOLIDIFY")
    sol.thickness = 0.02
    sol.offset = -1.0
    sub = ob.modifiers.new("subsurf", "SUBSURF")
    sub.levels = sub.render_levels = 1
    # a dark woven fabric
    mat = bpy.data.materials.new("sleeve")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    col = [lin(float(v)) for v in args.sleeve.split(",")]
    bsdf.inputs["Base Color"].default_value = (col[0], col[1], col[2], 1)
    bsdf.inputs["Roughness"].default_value = 0.9
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.12
    for name, v in (("Sheen Weight", 0.04), ("Sheen Roughness", 0.5)):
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
    me.materials.append(mat)
    return ob


sleeveL, sleeveR = make_sleeve("L", True), make_sleeve("R", False)


def put_sleeve(ob, Kf):
    Kw = Kf[WRIST].astype(np.float64)
    pos = SV0 @ Kw[:, :3].T + Kw[:, 3]
    ob.data.vertices.foreach_set("co", pos.astype(np.float32).reshape(-1))
    ob.data.update()


# ------------------------------------------------------------------------------------------------ the keys' plane (only to catch shadows), light, camera
bpy.ops.mesh.primitive_plane_add(size=60, location=(W / SCALE / 2, H / SCALE / 2, 0))
plane = bpy.context.active_object
plane.name = "keys"
plane.is_shadow_catcher = True
pm = bpy.data.materials.new("ivory")                                                    # the keys: a pale warm surface the hands pick up light from
pm.use_nodes = True
pm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.80, 0.77, 0.70, 1)
pm.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.5
plane.data.materials.append(pm)

world = bpy.data.worlds.new("room")
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs["Color"].default_value = (0.40, 0.42, 0.48, 1)
bg.inputs["Strength"].default_value = 0.26
scn.world = world


def sun(name, direction, energy, colour, angle):
    d = Vector(direction).normalized()
    ld = bpy.data.lights.new(name, "SUN")
    ld.energy, ld.color, ld.angle = energy, colour, math.radians(angle)
    ob = bpy.data.objects.new(name, ld)
    scn.collection.objects.link(ob)
    ob.rotation_euler = (-d).to_track_quat("Z", "Y").to_euler()
    return ob


sun("key", (0.30, 0.40, -0.87), 4.6, (1.0, 0.97, 0.92), 18)                               # the stage's key light: from the left, near the player, high
sun("rim", (-0.7, -0.7, -0.4), 1.6, (0.85, 0.9, 1.0), 10)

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
    put_hand(handL, Kall[k, 0])
    put_hand(handR, Kall[k, 1])
    put_sleeve(sleeveL, Kall[k, 0])
    put_sleeve(sleeveR, Kall[k, 1])
    bpy.context.view_layer.update()
    raw = os.path.join(args.out, f"raw-{k:05d}.png")
    scn.render.filepath = raw
    bpy.ops.render.render(write_still=True)
    if Image:
        im = Image.open(raw).convert("RGBA")
        im = im.convert("RGBa").resize((W, round(H - args.top)), Image.LANCZOS).convert("RGBA")   # resized with the colour premultiplied, so that the edges get no halo                         # the squeeze back from the wider render
        hands = os.path.join(args.out, f"hands-{k:05d}.png")
        im.save(hands)
        os.remove(raw)
        if args.bg_dir and os.path.exists(os.path.join(args.bg_dir, f"bg-{k}.png")):
            bgim = Image.open(os.path.join(args.bg_dir, f"bg-{k}.png")).convert("RGBA")
            bgim.alpha_composite(im, (0, 615 + args.top))
            bgim.convert("RGB").save(os.path.join(args.out, f"frame-{k:05d}.png"))
    print(f"frame {k}: {time.time() - t0:.1f} s ({n + 1}/{len(todo)})", flush=True)
print(f"done in {time.time() - t_all:.0f} s")
