"""Combine finished instruments into one all-in-one: every patch of every instrument, plus parts (a patch per MIDI channel).

The patches keep their sounds and effect chains; ids become `<prefix>.<id>` and names `<Label>: <name>` so a player can still
pick any patch, and `parts` lets one multi-channel MIDI file play the whole band through the default patch of each instrument.
Part levels are set from a short demo part per instrument so the band starts out balanced (the levels stay editable).
"""
from __future__ import annotations

import copy
import json
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "audio-engine"))

from sampler import loudness  # noqa: E402
from sampler.engine import Engine  # noqa: E402
from sampler.instrument import Instrument  # noqa: E402
from sampler.midi import notes_from_midi, read_midi  # noqa: E402

FORMAT = "catchy-instrument/1"
TIER_ORDER = {"clean": 0, "research-private": 1}


class CombineError(Exception):
    pass


def combine(entries, name, genre=None, description="", default_part=None):
    """entries: [{"label", "prefix", "manifest", "channel", "part" (patch id, default the manifest's default), "gain_db"}].

    An entry can name several parts instead of one channel: "parts": [{"name", "channel", "part", "gain_db"}] (a second line from
    the same instrument on its own channel). Returns a manifest. Raises CombineError for repeated prefixes or parts that do not exist.
    """
    if not entries:
        raise CombineError("nothing to combine")
    patches, parts, credits, seen = [], [], {}, set()
    for e in entries:
        pre, m = e["prefix"], e["manifest"]
        if pre in seen or "." in pre or not pre:
            raise CombineError(f"prefix {pre!r} is empty, has a dot or is used twice")
        seen.add(pre)
        ids = {p["id"] for p in m["patches"]}
        wanted = e["parts"] if "parts" in e else [{"name": e["label"], "channel": e["channel"], "part": e.get("part"), "gain_db": e.get("gain_db", 0.0)}]
        for w in wanted:
            patch_id = w.get("part") or m.get("default_patch") or m["patches"][0]["id"]
            if patch_id not in ids:
                raise CombineError(f"{w.get('name') or e['label']}: part patch {patch_id!r} is not one of {e['label']}'s patches")
            parts.append({"name": w.get("name") or e["label"], "channel": int(w["channel"]), "patch": f"{pre}.{patch_id}",
                          "gain_db": float(w.get("gain_db", 0.0))})
        for p in m["patches"]:
            q = copy.deepcopy(p)
            q["id"] = f"{pre}.{p['id']}"
            q["name"] = f"{e['label']}: {p.get('name', p['id'])}"
            q["group"] = e["label"]
            if q.get("stack"):
                q["stack"] = [{**layer, "patch": f"{pre}.{layer['patch']}"} for layer in q["stack"]]
            patches.append(q)
        for c in m.get("credits") or []:
            old = credits.get(c["pack"])
            if old is None or TIER_ORDER.get(c.get("tier"), 1) > TIER_ORDER.get(old.get("tier"), 1):
                credits[c["pack"]] = c
    distributable = all(c.get("tier") == "clean" for c in credits.values()) and all(
        bool(e["manifest"].get("distributable", False)) for e in entries)
    return {"format": FORMAT, "name": name, "genre": genre, "type": "all-in-one", "description": description,
            "default_patch": default_part or parts[0]["patch"], "distributable": distributable,
            "credits": sorted(credits.values(), key=lambda c: c["pack"]), "patches": patches, "parts": parts}


def balance_parts(manifest, datasets_root, targets, sr=44100):
    """Set each part's gain so its demo plays at its target loudness. targets: {part name: (midi path, LUFS)}.

    Returns {part name: {"measured_lufs", "gain_db"}}. Parts without a target keep their gain.
    """
    inst = Instrument(manifest)
    engine = Engine(inst, datasets_root, sr=sr)
    report = {}
    for part in manifest["parts"]:
        if part["name"] not in targets:
            continue
        path, target = targets[part["name"]]
        notes = notes_from_midi(read_midi(path))
        audio, _ = engine.render(notes, patch=part["patch"], tail_s=1.0, peak_limit=1e9)
        measured = loudness.measure(audio, sr)["lufs"]
        if not np.isfinite(measured):
            raise CombineError(f"{part['name']}: the demo part is silent through {part['patch']}")
        part["gain_db"] = round(max(-24.0, min(24.0, float(target) - measured)), 1)
        report[part["name"]] = {"measured_lufs": measured, "gain_db": part["gain_db"]}
    return report


def load_manifest(directory, allow_private):
    """The instrument.json of a directory; with allow_private the .private.json is used when there is no clean one."""
    clean = os.path.join(directory, "instrument.json")
    private = os.path.join(directory, "instrument.private.json")
    path = clean if os.path.exists(clean) else (private if allow_private and os.path.exists(private) else None)
    if path is None:
        raise CombineError(f"{directory}: no instrument.json" + (" (a private build needs --allow-private)" if os.path.exists(private) else ""))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
