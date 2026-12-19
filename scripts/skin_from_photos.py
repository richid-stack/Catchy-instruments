#!/usr/bin/env python3
"""Builds the skin maps for the Blender hands (scripts/blender_hands.py) from the owner's own hand photos.

The stock hand model's picture of the skin is a pale, uniform tan.  A real dark hand is darker and redder, nearly black in the creases of the knuckles, lighter in the
palm and the nail beds, matte with a soft sheen.  This takes the model's own skin picture only for *where* things are (the islands of back / palm / nails, the creases),
and the owner's photos for *what they look like*: the colour of the skin (measured from the photos) and its fine grain (a patch of the back of the hand, high-pass filtered
and tiled).

  python3 scripts/skin_from_photos.py --glb model.glb --photo back_of_hand.jpg --patch 545,1280,330 --out <folder>   [--base 100,58,44]

writes <folder>/albedo.png, rough.png, detail.png (the three pictures share the model's UV layout).  The photos and the maps stay private: the maps are a picture of the
owner's own skin.
"""
import argparse
import io
import json
import struct

import numpy as np
from PIL import Image, ImageFilter

try:
    from scipy import ndimage
except ImportError:                                                                       # only the island split needs it
    ndimage = None

ap = argparse.ArgumentParser()
ap.add_argument("--glb", required=True)
ap.add_argument("--photo", required=True, help="a sharp photo of the back of the hand, evenly lit")
ap.add_argument("--patch", default="545,1280,330", help="x,y,size of a patch of bare skin on the back of the hand, in the photo's pixels")
ap.add_argument("--base", default="100,58,44", help="sRGB colour of the back of the hand as photographed (measured from the photos)")
ap.add_argument("--palm", default="148,98,80")
ap.add_argument("--nail", default="176,122,108")
ap.add_argument("--size", type=int, default=2048)
ap.add_argument("--out", required=True)
args = ap.parse_args()
N = args.size
rgb = lambda s: np.array([float(v) for v in s.split(",")]) / 255.0

# the model's picture of the skin
data = open(args.glb, "rb").read()
off, js, binc = 12, None, None
while off < len(data):
    clen, ctype = struct.unpack("<II", data[off:off + 8])
    chunk = data[off + 8:off + 8 + clen]
    off += 8 + clen
    if ctype == 0x4E4F534A:
        js = json.loads(chunk)
    elif ctype == 0x004E4942:
        binc = chunk
mat = js["materials"][0]
src = js["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
bv = js["bufferViews"][js["images"][src]["bufferView"]]
tex = Image.open(io.BytesIO(binc[bv.get("byteOffset", 0): bv.get("byteOffset", 0) + bv["byteLength"]])).convert("RGB").resize((N, N), Image.LANCZOS)
T = np.asarray(tex).astype(np.float64) / 255.0
lum = T @ np.array([0.299, 0.587, 0.114])
mask = lum > 0.035                                                                       # the islands (the background is black)
mask = ndimage.binary_closing(mask, iterations=3) if ndimage else mask

# the islands: nails (small), palm and back (the two big ones: the back has the creases of the finger joints, which makes it the more contrasty one)
if ndimage:
    lab, n = ndimage.label(mask)
    sizes = ndimage.sum(mask, lab, range(1, n + 1))
    order = np.argsort(-sizes) + 1
    big = [int(i) for i in order[:2]]
    cont = [float(np.std(lum[lab == i] - ndimage.gaussian_filter(lum, 6)[lab == i])) for i in big]
    back_id = big[int(np.argmax(cont))]
    palm_id = big[int(np.argmin(cont))]
    back, palm = lab == back_id, lab == palm_id
    nails = mask & ~back & ~palm
else:
    back, palm, nails = mask, np.zeros_like(mask), np.zeros_like(mask)
print(f"islands: back {back.sum()} px, palm {palm.sum()} px, nails {nails.sum()} px")

# where the creases, knuckles and veins are: the picture's brightness against its surroundings, pushed hard (the stock picture shows them only faintly)
blur = lambda a, s: ndimage.gaussian_filter(a, s) if ndimage else np.asarray(Image.fromarray((a * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(s))) / 255.0
mean_l = blur(np.where(mask, lum, lum[mask].mean()), 40)
rel = np.clip(lum / np.maximum(mean_l, 1e-3), 0.3, 1.8)
creases = np.clip(rel ** 1.7, 0.50, 1.25)                                                 # dark where the stock picture dips
inner = ndimage.binary_erosion(mask, iterations=7) if ndimage else mask                  # the rim of an island is where the model's seams are: no dark line there
creases = np.where(inner, creases, 1.0)
rel = np.where(inner, rel, 1.0)

# the owner's skin: grain from a patch of the photo
photo = Image.open(args.photo).convert("RGB")
px, py, ps = [int(v) for v in args.patch.split(",")]
patch = np.asarray(photo.crop((px, py, px + ps, py + ps))).astype(np.float64) / 255.0
pl = patch @ np.array([0.299, 0.587, 0.114])
grain = pl - blur(pl, 9)
grain /= max(grain.std(), 1e-6)                                                          # fine detail only (pores, tiny wrinkles), unit strength
t = np.concatenate([np.concatenate([grain, grain[:, ::-1]], 1), np.concatenate([grain[::-1], grain[::-1, ::-1]], 1)], 0)   # mirrored so that it tiles without a seam
G = np.tile(t, (N // t.shape[0] + 1, N // t.shape[1] + 1))[:N, :N]
G2 = np.roll(np.roll(G[::-1, :], 137, 0), 211, 1)                                        # a second, shifted copy so that the repeat does not show
grain_map = 0.6 * G + 0.8 * G2
grain_map /= max(grain_map.std(), 1e-6)

base, palm_c, nail_c = rgb(args.base), rgb(args.palm), rgb(args.nail)
alb = np.zeros((N, N, 3))
alb[:] = base
alb[palm] = palm_c
alb[nails] = nail_c
# the back of the hand is not one colour: the knuckles and fingers are a little darker and greyer, the middle and the tendons a little warmer
warm = np.clip(blur(rel, 25) - 1, -0.4, 0.4)
alb *= (1.0 + 0.22 * warm)[..., None]
alb *= creases[..., None] ** np.array([1.0, 1.12, 1.2])                                 # creases go dark and a little less red
alb *= (1.0 + 0.045 * grain_map)[..., None]
alb[~mask] = (alb[mask].mean(0))                                                         # the margin: skin colour, so that the picture's filtering does not pull in black
alb = np.clip(alb, 0, 1)
Image.fromarray((alb * 255 + 0.5).astype(np.uint8)).save(f"{args.out}/albedo.png")

rough = np.full((N, N), 0.52)
rough[nails] = 0.16                                                                      # nails are smooth
rough -= 0.10 * np.clip(blur(rel, 12) - 1, -0.5, 0.5)                                    # a little shinier where the picture is lighter (knuckles, tendons)
rough += 0.12 * (1 - creases).clip(0, 1)                                                 # and duller in the creases
rough = np.clip(rough, 0.1, 0.9)
Image.fromarray((rough * 255 + 0.5).astype(np.uint8)).save(f"{args.out}/rough.png")

height = 0.5 + 0.035 * grain_map + 0.55 * (creases - 1.0) * 0.5                            # creases are low, pores are small dips, the skin round them stays level
height[nails] = 0.5
height = np.clip(height, 0, 1)
Image.fromarray((height * 255 + 0.5).astype(np.uint8)).save(f"{args.out}/detail.png")
print("written", args.out)
