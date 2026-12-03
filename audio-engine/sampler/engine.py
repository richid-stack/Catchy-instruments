"""Offline renderer: plays notes through an instrument patch and returns stereo audio."""
from __future__ import annotations

import os

import numpy as np
import soundfile as sf

from .dsp import bake_loop, cubic_read, one_pole, release_curve
from .fx import apply_fx, filter_fx, tail_seconds
from .midi import Note


class Engine:
    def __init__(self, instrument, datasets_root, sr=44100, cache_mb=1500):
        self.inst = instrument
        self.root = os.path.realpath(datasets_root)
        self.sr = int(sr)
        self.cache = {}
        self.cache_bytes = 0
        self.cache_limit = cache_mb * 1_000_000

    def load_sample(self, rel):
        """Decode a sample (cached). Returns (float32 frames x channels, source sample rate)."""
        hit = self.cache.get(rel)
        if hit is not None:
            return hit
        path = os.path.realpath(os.path.join(self.root, rel))
        if path != self.root and not path.startswith(self.root + os.sep):
            raise ValueError(f"sample path leaves the datasets folder: {rel}")
        data, sr = sf.read(path, dtype="float32", always_2d=True)
        if data.shape[1] > 2:
            data = data[:, :2]
        if self.cache_bytes + data.nbytes > self.cache_limit:
            self.cache.clear()
            self.cache_bytes = 0
        self.cache[rel] = (data, int(sr))
        self.cache_bytes += data.nbytes
        return self.cache[rel]

    @staticmethod
    def _glide_ratios(chain, total, root, sr_src, sr, glide_s):
        """Playback speed at every frame of a legato chain: the pitch holds, then slides (ease in, ease out) to each new note."""
        t0 = chain[0].time
        key = np.full(total, float(chain[0].key))
        g = max(int(glide_s * sr), 1)
        t = np.arange(g) / g
        ease = t * t * (3.0 - 2.0 * t)
        for nxt in chain[1:]:
            s0 = min(int(round((nxt.time - t0) * sr)), total - 1)
            end = min(s0 + g, total)
            frm = key[s0]
            key[s0:end] = frm + (nxt.key - frm) * ease[: end - s0]
            key[end:] = nxt.key
        return 2.0 ** ((key - root) / 12.0) * sr_src / sr

    def _voice(self, patch, zone, note, release_s=None, chain=None, chain_dur=None):
        """One voice. `chain` (legato patches): the overlapping notes that this one voice slides through."""
        v = patch.voice
        data, sr_src = self.load_sample(zone["s"])
        sr = self.sr
        ratio = 2.0 ** ((note.key - zone["root"]) / 12.0) * sr_src / sr
        start_src = zone.get("st", 0.0) * sr_src
        oneshot = bool(zone.get("os"))
        rel_n = max(int((v["release_s"] if release_s is None else release_s) * sr), 1)
        hold_n = max(int(note.dur * sr), 1)
        if oneshot:   # plays to the end of the recording whatever the key does
            hold_n = max(int((data.shape[0] - 4 - start_src) / ratio), 1)
            rel_n = 1
        glide = chain is not None and not oneshot
        if glide:
            held = chain_dur if chain_dur is not None else max(c.time + c.dur for c in chain) - chain[0].time
            hold_n = max(int(held * sr), 1)
        total = hold_n + rel_n
        if glide:
            ratio_t = self._glide_ratios(chain, total, zone["root"], sr_src, sr, float(v.get("glide_s", 0.1)))
            offset = np.cumsum(ratio_t) - ratio_t                   # how far into the recording each frame reads
            ratio = float(ratio_t.mean())
        loop = zone.get("loop")
        looped = False
        if loop:
            ls, le, xf = (int(loop[0] * sr_src), int(loop[1] * sr_src), int(loop[2] * sr_src))
            need = int(start_src + (offset[-1] + ratio_t[-1] if glide else total * ratio)) + 8
            if le - ls >= 8 and need > le:
                data = bake_loop(data, ls, le, xf, need)
                looped = True
        if glide:
            avail = int(np.searchsorted(offset, data.shape[0] - 4 - start_src))
        else:
            avail = int((data.shape[0] - 4 - start_src) / ratio)
        n = min(total, avail)
        if n <= 8:
            return None
        pos = start_src + (offset[:n] if glide else np.arange(n, dtype=np.float64) * ratio)
        buf = cubic_read(data, pos)
        if buf.shape[1] == 1:
            buf = np.repeat(buf, 2, axis=1)

        env = np.ones(n, dtype=np.float32)
        a = min(int(v["attack_s"] * sr), n)
        if a > 1:
            env[:a] = np.linspace(0.0, 1.0, a, dtype=np.float32)
        if n > hold_n:
            env[hold_n:] = release_curve(rel_n)[: n - hold_n]
        if v.get("decay_s"):   # a faster decay than the recording's, as a palm-muted string has
            env *= np.exp(-np.arange(n, dtype=np.float32) / (sr * float(v["decay_s"])))
        if oneshot:
            f = min(int(0.01 * sr), n // 4)
            if f > 1:
                env[n - f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
        elif not looped and avail < total:  # the recording ended before the note did
            f = min(int(0.02 * sr), n // 4)
            env[n - f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
        if looped and v.get("loop_decay_s"):
            beyond = np.maximum(pos - le, 0.0) / sr_src
            env *= np.exp(-beyond / v["loop_decay_s"]).astype(np.float32)

        # Loudness follows the patch's velocity curve: 0 dB at velocity 127, falling by
        # dynamic_range_db towards velocity 1. The layer's own recorded level is taken out first.
        curve = -v["dynamic_range_db"] * (1.0 - note.vel / 127.0) ** v["velocity_curve"]
        db = v["gain_db"] + zone.get("g", 0.0) + curve - zone.get("rl", 0.0)
        db = max(-80.0, min(40.0, db))
        return buf * (env[:, None] * np.float32(10.0 ** (db / 20.0)))

    def _mono_cuts(self, notes, cut_s):
        """Monophonic patches: a later note ends the sounding one. Returns [(Note, release_s or None)]."""
        ordered = sorted(notes, key=lambda n: (n.time, n.key))
        times = sorted({n.time for n in ordered})
        out, cuts = [], 0
        for n in ordered:
            later = [t for t in times if t > n.time + 1e-6]
            if later and later[0] < n.time + n.dur:
                out.append((Note(n.time, later[0] - n.time, n.key, n.vel, getattr(n, "channel", 0)), cut_s))
                cuts += 1
            else:
                out.append((n, None))
        return out, cuts

    def _legato_plan(self, notes, cut_s):
        """Monophonic legato: a note that starts while the last one is still held does not retrigger; it takes over
        the sounding voice, which slides to the new pitch. Returns [(first Note, release_s, chain, chain_dur)], cuts."""
        ordered = sorted(notes, key=lambda n: (n.time, n.key))
        chains = []
        for n in ordered:
            held_until = max(c.time + c.dur for c in chains[-1]) if chains else 0.0
            if chains and chains[-1][-1].time + 1e-6 < n.time < held_until - 1e-6:
                chains[-1].append(n)
            else:
                chains.append([n])
        pseudo = [Note(c[0].time, max(x.time + x.dur for x in c) - c[0].time, c[0].key, c[0].vel, getattr(c[0], "channel", 0))
                  for c in chains]
        cut, cuts = self._mono_cuts(pseudo, cut_s)
        plan = [(c[0], rel, c if len(c) > 1 else None, pn.dur if rel is not None else None)
                for c, (pn, rel) in zip(chains, cut)]
        return plan, cuts

    @staticmethod
    def _apply_chokes(voices, choke_s, sr):
        """A voice whose zone has off_by=g is cut when a later voice of group g starts."""
        choked = 0
        live = []
        for v in voices:   # voices are in start order
            g = v["grp"]
            if g is not None:
                for o in live:
                    if o["off_by"] == g and o["end"] > v["start"] and o["start"] < v["start"]:
                        cut = v["start"] - o["start"]
                        fade = min(int(choke_s * sr), o["buf"].shape[0] - cut)
                        o["buf"] = o["buf"][: cut + fade].copy()
                        if fade > 1:
                            o["buf"][cut:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
                        o["end"] = o["start"] + o["buf"].shape[0]
                        choked += 1
            live = [o for o in live if o["end"] > v["start"]]
            live.append(v)
        return choked

    def _effects(self, out, p, fx):
        """Run the patch's effect chain, leaving room after the last note for the tails (reverb, echoes).

        fx: None or True plays the whole chain, False none of it, or a collection of effect types to keep.
        The patch's output_db (its loudness trim after the effects) always applies."""
        kinds = None if fx is None or fx is True else (() if fx is False else tuple(fx))
        chain = filter_fx(p.fx, kinds)
        if chain:
            extra = int(tail_seconds(chain) * self.sr) + 1
            out = np.concatenate([out, np.zeros((extra, 2), dtype=np.float32)], axis=0)
            out = apply_fx(out, chain, self.sr)
        if p.output_db:
            out = out * np.float32(10.0 ** (p.output_db / 20.0))
        return out

    def _render_stack(self, p, notes, tail_s, peak_limit, fx=None):
        """A stack patch plays the same notes through several other patches, each transposed and gained."""
        sr, v = self.sr, p.voice
        parts, played, skipped = [], 0, 0
        for layer in p.stack:
            shift = int(layer.get("transpose", 0))
            moved = [Note(n.time, n.dur, n.key + shift, n.vel, getattr(n, "channel", 0))
                     for n in notes if 0 <= n.key + shift <= 127]
            audio, st = self.render(moved, patch=layer["patch"], tail_s=tail_s, peak_limit=1e9, fx=fx)
            parts.append(audio * np.float32(10.0 ** (float(layer.get("gain_db", 0.0)) / 20.0)))
            played += st["notes_played"]
            skipped += st["notes_without_sample"]
        out = np.zeros((max(a.shape[0] for a in parts), 2), dtype=np.float32)
        for a in parts:
            out[: a.shape[0]] += a
        out *= np.float32(10.0 ** (float(v.get("gain_db", 0.0)) / 20.0))
        if v.get("highpass_hz"):
            out = one_pole(out, v["highpass_hz"], sr, "hp")
        if v.get("lowpass_hz"):
            out = one_pole(out, v["lowpass_hz"], sr, "lp")
        out = self._effects(out, p, fx)
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        scale = 1.0
        if peak > peak_limit:
            scale = peak_limit / peak
            out *= np.float32(scale)
        return out, {"patch": p.id, "notes_played": played, "notes_without_sample": skipped, "mono_cuts": 0,
                     "choked": 0, "peak": round(peak * scale, 4), "scale": round(scale, 4),
                     "seconds": round(out.shape[0] / sr, 2), "layers": len(parts)}

    def render(self, notes, patch=None, tail_s=1.0, peak_limit=0.95, fx=None):
        """Render notes (objects with time, dur, key, vel) to a (frames, 2) float32 array.

        Returns (audio, stats). If the mix would exceed peak_limit it is scaled down as a whole
        (never clipped); stats['scale'] records the factor.

        fx: None (or True) plays the patch's effect chain, False plays it dry, or a collection of effect
        types ("eq", "saturation", ...) plays only those.

        Patch voice options used here: mono (a new note cuts the last one over mono_release_s),
        glide_s (with mono: a note that starts while the last is held slides the same voice to its pitch over
        glide_s seconds instead of retriggering, as an 808 slide does), choke_s (fade of a voice cut by a choke group). One-shot zones ignore note length.
        """
        p = self.inst.patches[patch or self.inst.default_patch]
        if p.stack:
            return self._render_stack(p, notes, tail_s, peak_limit, fx)
        p.reset_round_robin()
        sr = self.sr
        v = p.voice
        if v.get("mono") and v.get("glide_s"):
            plan, mono_cuts = self._legato_plan(notes, float(v.get("mono_release_s", 0.04)))
        elif v.get("mono"):
            cut, mono_cuts = self._mono_cuts(notes, float(v.get("mono_release_s", 0.04)))
            plan = [(n, r, None, None) for n, r in cut]
        else:
            plan, mono_cuts = [(n, None, None, None) for n in sorted(notes, key=lambda n: (n.time, n.key))], 0
        voices, played, skipped = [], 0, 0
        for note, rel, chain, chain_dur in plan:
            zones = p.pick(note.key, note.vel)
            if not zones:
                skipped += 1
                continue
            start = int(round(note.time * sr))
            for zone in zones:
                buf = self._voice(p, zone, note, release_s=rel, chain=chain, chain_dur=chain_dur)
                if buf is None:
                    continue
                voices.append({"start": start, "buf": buf, "end": start + buf.shape[0],
                               "grp": zone.get("grp"), "off_by": zone.get("off_by")})
            played += len(chain) if chain else 1
        voices.sort(key=lambda o: o["start"])
        choked = self._apply_chokes(voices, float(v.get("choke_s", 0.02)), sr) if any(
            o["grp"] is not None for o in voices) else 0
        nominal = max((n.time + n.dur for n in notes), default=0.0) + v["release_s"] + tail_s
        frames = max([int(nominal * sr) + 1] + [o["end"] + int(0.05 * sr) for o in voices])
        out = np.zeros((frames, 2), dtype=np.float32)
        for o in voices:
            out[o["start"]:o["end"]] += o["buf"]
        if v.get("highpass_hz"):
            out = one_pole(out, v["highpass_hz"], sr, "hp")
        if v.get("lowpass_hz"):
            out = one_pole(out, v["lowpass_hz"], sr, "lp")
        out = self._effects(out, p, fx)
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        scale = 1.0
        if peak > peak_limit:
            scale = peak_limit / peak
            out *= np.float32(scale)
        return out, {"patch": p.id, "notes_played": played, "notes_without_sample": skipped,
                     "mono_cuts": mono_cuts, "choked": choked,
                     "peak": round(peak * scale, 4), "scale": round(scale, 4), "seconds": round(out.shape[0] / sr, 2)}


    def render_parts(self, notes, tail_s=1.0, peak_limit=0.95, fx=None, parts=None, stems=None):
        """Play a multi-channel MIDI part through the instrument's parts: each channel through its patch, at its level.

        parts defaults to the manifest's parts. Notes on a channel with no part are not played (counted in stats).
        Returns (audio, stats) with stats['parts'] holding each part's own stats; as in render, the sum is scaled
        down as a whole when it would pass peak_limit.

        stems: pass an empty dict to also get each part's own audio in it, keyed by part name. Every stem has the length of
        the mix and the same scale as the mix, so the stems add up to the mix sample for sample.
        """
        parts = self.inst.parts if parts is None else parts
        if not parts:
            raise ValueError("this instrument has no parts; use render with a patch")
        sr = self.sr
        rendered, names, stats = [], [], {}
        for i, part in enumerate(parts):
            mine = [n for n in notes if getattr(n, "channel", 0) == part["channel"]]
            if not mine:
                continue
            audio, st = self.render(mine, patch=part["patch"], tail_s=tail_s, peak_limit=1e9, fx=fx)
            rendered.append(audio * np.float32(10.0 ** (float(part.get("gain_db", 0.0)) / 20.0)))
            names.append(part.get("name") or part["patch"])
            stats[names[-1]] = st
        used = {p["channel"] for p in parts}
        unrouted = sum(1 for n in notes if getattr(n, "channel", 0) not in used)
        if not rendered:
            return np.zeros((int((tail_s + 0.1) * sr), 2), dtype=np.float32), {"parts": {}, "notes_unrouted": unrouted,
                                                                                  "peak": 0.0, "scale": 1.0, "seconds": round(tail_s + 0.1, 2)}
        out = np.zeros((max(a.shape[0] for a in rendered), 2), dtype=np.float32)
        for a in rendered:
            out[: a.shape[0]] += a
        peak = float(np.max(np.abs(out)))
        scale = 1.0
        if peak > peak_limit:
            scale = peak_limit / peak
            out *= np.float32(scale)
        if stems is not None:
            for name, a in zip(names, rendered):
                stem = np.zeros_like(out)
                stem[: a.shape[0]] = a * np.float32(scale)
                stems[name] = stem
        return out, {"parts": stats, "notes_unrouted": unrouted, "peak": round(peak * scale, 4), "scale": round(scale, 4),
                     "seconds": round(out.shape[0] / sr, 2)}


def write_wav(path, audio, sr, subtype="PCM_16"):
    sf.write(path, audio, sr, subtype=subtype)
