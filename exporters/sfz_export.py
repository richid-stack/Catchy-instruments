#!/usr/bin/env python3
"""Export patches of a Catchy instrument manifest as SFZ files, so they can be played in any DAW with a free SFZ player
(sfizz, Sforzando) before the native plugin exists.

    python3 -I exporters/sfz_export.py --instrument <instrument.json> --out <folder> [--patches id1,id2] [--samples-root <folder>]

One <patch id>.sfz per patch. The samples are referenced, not copied: --samples-root is the folder the zones' sample paths are
relative to (default: the folder of the manifest, which is right for a player pack, where the .sfz files can sit beside
instrument.json); the .sfz gets a default_path that points there from the output folder.

What is exported: the zones (key and velocity ranges, root and fine tuning, start offsets, loops with crossfade, one-shots, round robins,
choke groups), the velocity curve, attack and release, the one-pole high and low pass of the voice, mono (legato-less) patches, and stack
patches (each layer's transposition and gain). The key range is extended at both ends by the patch's extend_semitones, as the engine does.

What is not: the effects chain (EQ, saturation, compressor, chorus, delay, width, tremolo, tape, reverb, limiter), glide, the faster decay
of palm-muted strings (decay_s) and the slow fade of long looped notes (loop_decay_s). The effects are listed in a comment at the top of
each file, so they can be set up with the DAW's own plug-ins. The samples therefore play drier and plainer than in the Catchy player.
"""
import argparse
import json
import os
import re
import sys

import soundfile as sf

VEL_POINTS = [1, 2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48, 56, 64, 72, 80, 88, 96, 104, 112, 120, 127]


def fmt(x):
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def db_to_lin(db):
    return 10.0 ** (db / 20.0)


class Exporter:
    def __init__(self, manifest, samples_root):
        self.patches = {p["id"]: p for p in manifest["patches"]}
        self.samples_root = samples_root
        self._sr = {}
        self.warnings = []

    def sample_rate(self, path):
        if path not in self._sr:
            full = os.path.join(self.samples_root, path)
            try:
                self._sr[path] = sf.info(full).samplerate
            except Exception:
                self._sr[path] = None
                self.warnings.append(f"cannot read {full}: start offsets and loops of its regions are left out")
        return self._sr[path]

    # ------------------------------------------------------------------------------------------------ one patch
    def layers(self, pid, shift=0, gain_db=0.0, trail=()):
        """The sample-playing patches behind a patch: [(patch, key shift, extra gain dB)]."""
        p = self.patches[pid]
        if pid in trail:
            raise SystemExit(f"stack patch {pid} contains itself")
        if p.get("stack"):
            out = []
            for layer in p["stack"]:
                out += self.layers(layer["patch"], shift + int(layer.get("transpose", 0)), gain_db + float(layer.get("gain_db", 0.0)),
                                   trail + (pid,))
            return out
        return [(p, shift, gain_db)]

    def velocity_curve(self, v):
        rng, exp = float(v.get("dynamic_range_db", 0.0)), float(v.get("velocity_curve", 1.0))
        lines = []
        for n in VEL_POINTS:
            lines.append(f"amp_velcurve_{n}={fmt(db_to_lin(-rng * (1.0 - n / 127.0) ** exp))}")
        return lines

    def group_lines(self, p, gid, head_mono=None):
        v = p["voice"]
        lines = ["<group>", f"// {p.get('name', p['id'])} ({p['id']})", "amp_veltrack=100"] + self.velocity_curve(v)
        lines.append(f"ampeg_attack={fmt(float(v.get('attack_s', 0.0)))}")
        lines.append(f"ampeg_release={fmt(float(v.get('release_s', 0.1)))}")
        hp, lp = v.get("highpass_hz"), v.get("lowpass_hz")
        if lp and hp:
            lines += [f"fil_type=lpf_1p", f"cutoff={fmt(float(lp))}", f"fil2_type=hpf_1p", f"cutoff2={fmt(float(hp))}"]
        elif lp:
            lines += ["fil_type=lpf_1p", f"cutoff={fmt(float(lp))}"]
        elif hp:
            lines += ["fil_type=hpf_1p", f"cutoff={fmt(float(hp))}"]
        mono_s = head_mono if head_mono is not None else (float(v.get("mono_release_s", 0.04)) if v.get("mono") else None)
        if mono_s is not None:                  # a new note cuts the one before it
            lines += [f"group={gid}", f"off_by={gid}", "off_mode=fast", f"off_time={fmt(mono_s)}"]
        return lines

    def regions(self, p, shift, layer_gain_db, head_gain_db, base_group):
        v = p["voice"]
        zones = p["zones"]
        ext = int(v.get("extend_semitones", 12))
        pitched = any(not z.get("os") for z in zones)          # a kit of one-shots plays only the keys it has a sound for
        lo_all, hi_all = min(z["lk"] for z in zones), max(z["hk"] for z in zones)
        by_key = {}                                            # built like the engine's, so ties between neighbours break the same way
        for z in zones:
            for key in range(z["lk"], z["hk"] + 1):
                by_key.setdefault(key, []).append(z)
        gap_keys = [k for k in range(lo_all, hi_all + 1) if k not in by_key] if pitched else []
        # round robins: zones with an rr entry and the same key and velocity range take turns
        rr_sets = {}
        for z in zones:
            if "rr" in z:
                rr_sets.setdefault((z["lk"], z["hk"], z["lv"], z["hv"]), []).append(z)
        position = {}
        for members in rr_sets.values():
            for i, z in enumerate(sorted(members, key=lambda z: z["rr"][0])):
                position[id(z)] = (i + 1, len(members))
        for k in range(lo_all, hi_all + 1):                    # a key that has layers of different velocity ranges needs all 127 velocities covered
            ranges = sorted((z["lv"], z["hv"]) for z in by_key.get(k, []))
            if ranges and (ranges[0][0] > 1 or any(b[0] > a[1] + 1 for a, b in zip(ranges, ranges[1:])) or ranges[-1][1] < 127):
                self.warnings.append(f"{p['id']}: velocity gaps on key {k} (and maybe others): the engine plays the nearest layer, SFZ stays silent there")
                break

        out = []

        def emit(z, lk, hk):
            lk, hk = lk - shift, hk - shift                    # a layer that plays shifted keys answers to the unshifted ones
            if hk < 0 or lk > 127:
                return
            lk, hk = max(0, lk), min(127, hk)
            root = float(z["root"]) - shift
            kc = int(round(root))
            line = [f"lokey={lk}", f"hikey={hk}", f"lovel={z['lv']}", f"hivel={z['hv']}", f"pitch_keycenter={kc}"]
            if abs(root - kc) > 1e-4:
                line.append(f"tune={fmt((kc - root) * 100.0)}")
            vol = float(v.get("gain_db", 0.0)) + float(z.get("g", 0.0)) - float(z.get("rl", 0.0)) + layer_gain_db + head_gain_db
            line.append(f"volume={fmt(vol)}")
            sr = self.sample_rate(z["s"])
            if sr and z.get("st"):
                line.append(f"offset={int(round(z['st'] * sr))}")
            if z.get("os"):
                line.append("loop_mode=one_shot")
            elif z.get("loop") and sr:
                ls, le, xf = z["loop"][0], z["loop"][1], (z["loop"][2] if len(z["loop"]) > 2 else 0.0)
                line += ["loop_mode=loop_continuous", f"loop_start={int(round(ls * sr))}", f"loop_end={int(round(le * sr))}"]
                if xf:
                    line.append(f"loop_crossfade={fmt(xf)}")
            if id(z) in position:
                pos, n = position[id(z)]
                line += [f"seq_length={n}", f"seq_position={pos}"]
            if z.get("grp") is not None:
                line.append(f"group={base_group + int(z['grp'])}")
            if z.get("off_by") is not None:
                line += [f"off_by={base_group + int(z['off_by'])}", "off_mode=fast", f"off_time={fmt(float(v.get('choke_s', 0.02)))}"]
            line.append(f"sample={z['s']}")                    # last on the line: a path may contain spaces
            out.append("<region> " + " ".join(line))

        for z in zones:
            lk, hk = z["lk"], z["hk"]
            if pitched and lk == lo_all:
                lk = max(0, lk - ext)
            if pitched and hk == hi_all:
                hk = min(127, hk + ext)
            emit(z, lk, hk)
        for g in gap_keys:                                     # a key between two sampled ones plays its nearest neighbour, pitch-shifted
            near = min(by_key, key=lambda k: abs(k - g))
            if abs(near - g) <= ext:
                for z in by_key[near]:
                    emit(z, g, g)
        return out

    def export(self, pid):
        p = self.patches[pid]
        head_gain = float(p["voice"].get("gain_db", 0.0)) if p.get("stack") else 0.0
        head_gain += float(p.get("output_db", 0.0))
        fx = [f["type"] + (f" (decay {f['decay_s']} s, mix {f.get('mix', 0.5)})" if f["type"] == "reverb" else "") for f in p.get("fx") or []]
        head = [f"// Catchy Instruments: {p.get('name', pid)} ({pid})",
                f"// Exported from the instrument manifest. Samples only: the effects chain is not part of this file.",
                f"// Effects the Catchy player adds after the samples: {', '.join(fx) if fx else 'none'}.",
                f"// Not exported: glide, palm-mute decay (decay_s) and the slow fade of long looped notes (loop_decay_s).",
                "", "<control>", "default_path=" + self.default_path, ""]
        body = []
        head_mono = None
        if p.get("stack") and p["voice"].get("mono"):          # the stack's own mono flag cuts every layer
            head_mono = float(p["voice"].get("mono_release_s", 0.04))
        for i, (layer, shift, gdb) in enumerate(self.layers(pid)):
            body += self.group_lines(layer, (i + 1) * 1000, head_mono) + self.regions(layer, shift, gdb, head_gain, (i + 1) * 1000) + [""]
        if not any(l.startswith("<region>") for l in body):
            raise SystemExit(f"patch {pid} has no zones to export")
        return "\n".join(head + body)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--instrument", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--patches", help="comma-separated patch ids (default: the patches a player pack lists, else every patch)")
    ap.add_argument("--samples-root", help="folder the zones' sample paths are relative to (default: the manifest's folder)")
    a = ap.parse_args()
    with open(a.instrument, encoding="utf-8") as fh:
        man = json.load(fh)
    root = a.samples_root or os.path.dirname(os.path.abspath(a.instrument))
    ex = Exporter(man, root)
    os.makedirs(a.out, exist_ok=True)
    rel = os.path.relpath(root, a.out).replace(os.sep, "/")
    ex.default_path = "" if rel == "." else rel + "/"
    listed = [l["id"] for l in man.get("listed") or []]       # a player pack names the patches it offers; the others are layers of those
    ids = a.patches.split(",") if a.patches else (listed or [p["id"] for p in man["patches"]])
    for pid in ids:
        if pid not in ex.patches:
            raise SystemExit(f"no patch {pid}")
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", pid) + ".sfz"
        with open(os.path.join(a.out, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(ex.export(pid))
        print("wrote", name)
    for w in sorted(set(ex.warnings)):
        print("warning:", w, file=sys.stderr)


if __name__ == "__main__":
    main()
