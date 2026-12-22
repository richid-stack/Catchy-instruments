"""A look test for a high-detail hand scan: dark-brown procedural skin, soft light, a view from both flat sides of the hand.
usage: python blender_scan_look.py model.glb out_dir"""
import sys, math
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix

glb, out = sys.argv[1], sys.argv[2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
bm = bmesh.new()
for o in meshes:
    me = o.data.copy()
    me.transform(o.matrix_world)
    bm.from_mesh(me)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4 * max(meshes[0].dimensions))
me = bpy.data.meshes.new("hand")
bm.to_mesh(me)
bm.free()
for o in list(bpy.context.scene.objects):
    bpy.data.objects.remove(o)
P = np.empty(len(me.vertices) * 3, dtype=np.float32)
me.vertices.foreach_get("co", P)
P = P.reshape(-1, 3).astype(np.float64)
P -= P.mean(0)
_, _, vt = np.linalg.svd(P[::7], full_matrices=False)      # length, width, thickness of the hand
Q = P @ vt.T
Q *= 2.0 / (Q[:, 0].max() - Q[:, 0].min())
if np.linalg.det(vt) < 0:
    Q[:, 2] = -Q[:, 2]                                    # never mirror the hand
me.vertices.foreach_set("co", Q.astype(np.float32).ravel())
me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), dtype=bool))
me.materials.clear()
me.update()
ob = bpy.data.objects.new("hand", me)
sc = bpy.context.scene
sc.collection.objects.link(ob)
print("vertices", len(me.vertices), "faces", len(me.polygons))

mat = bpy.data.materials.new("skin")
mat.use_nodes = True
nt = mat.node_tree
N, L = nt.nodes, nt.links
b = N["Principled BSDF"]
co = N.new("ShaderNodeTexCoord")

def noise(scale, detail=6.0):
    n = N.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    L.new(co.outputs["Object"], n.inputs["Vector"])
    return n.outputs["Fac"]

def ramp(src, stops):
    r = N.new("ShaderNodeValToRGB")
    el = r.color_ramp.elements
    while len(el) < len(stops):
        el.new(0.5)
    for e, (pos, c) in zip(el, stops):
        e.position, e.color = pos, c
    L.new(src, r.inputs["Fac"])
    return r.outputs["Color"]

def mix(kind, fac, a, c):
    m = N.new("ShaderNodeMixRGB")
    m.blend_type = kind
    m.inputs["Fac"].default_value = fac
    L.new(a, m.inputs["Color1"])
    L.new(c, m.inputs["Color2"])
    return m.outputs["Color"]

# mottled brown (linear colours), darker in the creases, a little lighter on the ridges
base = ramp(noise(4.0), [(0.35, (0.088, 0.036, 0.022, 1)), (0.65, (0.150, 0.066, 0.040, 1))])
fine = ramp(noise(38.0), [(0.35, (0.80, 0.78, 0.78, 1)), (0.65, (1.12, 1.08, 1.06, 1))])
col = mix("MULTIPLY", 0.8, base, fine)
geo = N.new("ShaderNodeNewGeometry")
cav = ramp(geo.outputs["Pointiness"], [(0.44, (0.45, 0.38, 0.36, 1)), (0.50, (1, 1, 1, 1)), (0.60, (1.25, 1.15, 1.10, 1))])
col = mix("MULTIPLY", 1.0, col, cav)
L.new(col, b.inputs["Base Color"])
rough = N.new("ShaderNodeMapRange")
rough.inputs["To Min"].default_value, rough.inputs["To Max"].default_value = 0.34, 0.56
L.new(noise(22.0), rough.inputs["Value"])
L.new(rough.outputs["Result"], b.inputs["Roughness"])
b.inputs["Subsurface Weight"].default_value = 0.35
b.inputs["Subsurface Radius"].default_value = (1.0, 0.42, 0.22)
b.inputs["Subsurface Scale"].default_value = 0.025
# pores and fine crosshatched wrinkles
vor = N.new("ShaderNodeTexVoronoi")
vor.feature = "DISTANCE_TO_EDGE"
vor.inputs["Scale"].default_value = 70.0
L.new(co.outputs["Object"], vor.inputs["Vector"])
b1 = N.new("ShaderNodeBump")
b1.inputs["Strength"].default_value, b1.inputs["Distance"].default_value = 0.35, 0.004
L.new(vor.outputs["Distance"], b1.inputs["Height"])
b2 = N.new("ShaderNodeBump")
b2.inputs["Strength"].default_value, b2.inputs["Distance"].default_value = 0.25, 0.004
L.new(noise(160.0, 2.0), b2.inputs["Height"])
L.new(b1.outputs["Normal"], b2.inputs["Normal"])
L.new(b2.outputs["Normal"], b.inputs["Normal"])
me.materials.append(mat)

w = bpy.data.worlds.new("w")
sc.world = w
w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.5, 0.52, 0.56, 1)
w.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.25

def light(name, pos, energy, size, color):
    l = bpy.data.lights.new(name, "AREA")
    l.energy, l.size, l.color = energy, size, color
    o = bpy.data.objects.new(name, l)
    sc.collection.objects.link(o)
    o.location = pos
    o.rotation_euler = (-Vector(pos)).to_track_quat("-Z", "Y").to_euler()

cam = bpy.data.cameras.new("cam")
cam.type, cam.ortho_scale = "ORTHO", 2.25
co_ = bpy.data.objects.new("cam", cam)
sc.collection.objects.link(co_)
sc.camera = co_
sc.render.engine = "CYCLES"
sc.cycles.samples, sc.cycles.use_denoising = 64, True
sc.render.resolution_x, sc.render.resolution_y = 1400, 1100
sc.render.film_transparent = False
for tag, side in (("a", 1), ("b", -1)):
    for o in [o for o in sc.collection.objects if o.type == "LIGHT"]:
        bpy.data.objects.remove(o)
    light("key", (1.2, -2.0, 2.2 * side), 110, 1.2, (1.0, 0.95, 0.88))
    light("rim", (-1.8, 1.6, 0.8 * side), 60, 0.6, (0.82, 0.88, 1.0))
    light("fill", (-1.0, -1.5, 1.8 * side), 18, 2.0, (1.0, 0.97, 0.94))
    co_.location = (0, 0, 4 * side)
    co_.rotation_euler = (0, 0, 0) if side > 0 else (math.pi, 0, 0)
    sc.render.filepath = f"{out}/scan_{tag}.png"
    bpy.ops.render.render(write_still=True)
