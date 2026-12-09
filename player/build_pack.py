#!/usr/bin/env python3
"""Build content packs for the Catchy Player: songs (a master and one stem per part) and playable instruments.

    # a song: the stems and the mastered mix as Ogg Vorbis, plus the song sheet and the MIDI
    python3 -I player/build_pack.py song --song-dir generated-instruments/afrobeat/songs/highlife-sunrise \\
        --stems-dir <folder of stem WAVs> --master <mastered WAV> --id highlife-sunrise --out <pack folder>

    # an instrument: some patches of a built instrument, with their samples trimmed and encoded and their reverbs rendered
    python3 -I player/build_pack.py instrument --instrument generated-instruments/afrobeat/all-in-one/instrument.private.json \\
        --datasets datasets --patches rhodes.dream,mallets.sun_pan --id afrobeat-soft --name "Afrobeat soft sounds" --out <pack folder>

    # the list of what a pack folder holds
    python3 -I player/build_pack.py library --out <pack folder>

A pack folder looks like
    songs/<id>/song.json, master.ogg, stems/<part>.ogg, band.mid
    instruments/<id>/instrument.json, samples/<n>.ogg, ir/<n>.ogg
The player reads these folders; library.json is only a convenience for servers (the player also finds the folders by itself when
the pack is opened with "Open folder").

The samples of private-tier instruments stay out of git: write packs outside the repository, or into a folder that is ignored.
"""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audio-engine"))
sys.path.insert(0, HERE)          # python -I leaves the script folder out of the path

from sampler.fx import reverb_ir  # noqa: E402

from library import PACK_FORMAT, scan_library  # noqa: E402

STEM_QUALITY = 4          # libvorbis -q: 4 is about 128 kbit/s, 5 about 160
MASTER_QUALITY = 6
SAMPLE_QUALITY = 5
IR_QUALITY = 6


def ffmpeg_vorbis(src_wav, dst, quality):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src_wav, "-c:a", "libvorbis", "-q:a", str(quality), dst]
    subprocess.run(cmd, check=True)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False)
        fh.write("\n")


# ------------------------------------------------------------------------------------------------ songs
def build_song(song_dir, stems_dir, master, song_id, out, title=None, master_lufs=-14.0, mix_lufs=None, jobs=4):
    with open(os.path.join(song_dir, "song.json"), encoding="utf-8") as fh:
        sheet = json.load(fh)
    dest = os.path.join(out, "songs", song_id)
    os.makedirs(os.path.join(dest, "stems"), exist_ok=True)
    tracks, tasks = [], []
    for key, part in sheet["parts"].items():
        src = os.path.join(stems_dir, part["part"].lower() + ".wav")
        if not os.path.exists(src):
            raise SystemExit(f"no stem for {key}: {src}")
        tracks.append({"key": key, "name": part["part"], "patch": part["patch"], "midi_channel": part["midi_channel"],
                       "file": f"stems/{key}.ogg"})
        tasks.append((src, os.path.join(dest, "stems", f"{key}.ogg"), STEM_QUALITY))
    tasks.append((master, os.path.join(dest, "master.ogg"), MASTER_QUALITY))
    lengths = {sf.info(t[0]).frames for t in tasks}
    if len(lengths) != 1:
        raise SystemExit(f"the stems and the master must have the same length: {sorted(lengths)}")
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        list(pool.map(lambda t: ffmpeg_vorbis(*t), tasks))
    # the stems add up to the unmastered mix, which is quieter than the master: the player lifts them by the difference
    stems_gain = 0.0
    if mix_lufs is not None:
        stems_gain = round(master_lufs - mix_lufs, 2)
    midi = os.path.join(song_dir, "band.mid")
    if os.path.exists(midi):
        shutil.copy(midi, os.path.join(dest, "band.mid"))
    info = sf.info(master)
    out_sheet = {
        "format": PACK_FORMAT, "kind": "song", "id": song_id, "title": title or sheet.get("title", song_id),
        "genre": sheet.get("genre", ""), "bpm": sheet["bpm"], "key": sheet["key"], "bars": sheet["bars"],
        "seconds": round(info.frames / info.samplerate, 2), "sections": sheet["sections"], "tracks": tracks,
        "master": "master.ogg", "stems_gain_db": stems_gain, "midi": "band.mid" if os.path.exists(midi) else None,
    }
    write_json(os.path.join(dest, "song.json"), out_sheet)
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(dest) for f in fs)
    print(f"song {song_id}: {len(tracks)} stems + master, {size / 1e6:.1f} MB")
    return out_sheet


# ------------------------------------------------------------------------------------------------ instruments
def zone_needs(zones, max_s):
    """For each sample file: how many seconds of it any zone can use (looped zones need their loop end)."""
    need = {}
    for z in zones:
        if z.get("loop"):
            want = float(z["loop"][1]) + 0.05
        elif z.get("d"):                       # a whole phrase or hook that plays to its end
            want = float(z["d"])
        else:
            want = max_s
        need[z["s"]] = max(need.get(z["s"], 0.0), want)
    return need


def encode_sample(src, dst, seconds, quality):
    data, sr = sf.read(src, dtype="float32", always_2d=True)
    if data.shape[1] > 2:
        data = data[:, :2]
    keep = min(data.shape[0], int(math.ceil(seconds * sr)))
    trimmed = keep < data.shape[0]
    data = data[:keep]
    if trimmed:               # a note held longer than this has gone quiet anyway; end it without a click
        n = min(int(0.04 * sr), keep // 4)
        if n > 1:
            data = data.copy()
            data[keep - n:] *= np.linspace(1.0, 0.0, n, dtype=np.float32)[:, None]
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "s.wav")
        sf.write(wav, data, sr, subtype="PCM_24")
        ffmpeg_vorbis(wav, dst, quality)
    return keep / sr


def reverb_key(fx):
    keys = ("decay_s", "predelay_ms", "damping", "width", "early", "seed", "low_cut_hz", "high_cut_hz")
    return json.dumps({k: fx.get(k) for k in keys}, sort_keys=True)


def build_instrument(manifest_path, datasets, patch_ids, inst_id, name, out, max_s=8.0, jobs=4, sr_ir=44100, genre=None, reuse=False):
    with open(manifest_path, encoding="utf-8") as fh:
        man = json.load(fh)
    by_id = {p["id"]: p for p in man["patches"]}
    wanted = []
    for pid in patch_ids:
        if pid not in by_id:
            raise SystemExit(f"no patch {pid} in {manifest_path}")
        for q in [pid] + [layer["patch"] for layer in by_id[pid].get("stack") or []]:
            if q not in wanted:
                wanted.append(q)
    dest = os.path.join(out, "instruments", inst_id)
    os.makedirs(dest, exist_ok=True)

    # samples: one Ogg file per distinct source file, named by a hash of the source path
    need = {}
    for pid in wanted:
        for path, secs in zone_needs(by_id[pid].get("zones") or [], max_s).items():
            need[path] = max(need.get(path, 0.0), secs)
    names = {path: hashlib.sha1(path.encode()).hexdigest()[:12] + ".ogg" for path in need}
    tasks = [(os.path.join(datasets, path), os.path.join(dest, "samples", names[path]), secs) for path, secs in need.items()]
    if reuse:                  # a sample already encoded by an earlier build of the same sources is kept
        tasks = [t for t in tasks if not os.path.exists(t[1])]

    def work(t):
        return encode_sample(t[0], t[1], t[2], SAMPLE_QUALITY)
    os.makedirs(os.path.join(dest, "samples"), exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        list(pool.map(work, tasks))

    # reverbs: the impulse response the reference engine would use, one per distinct reverb setting
    irs = {}
    patches = []
    for pid in wanted:
        raw = by_id[pid]
        p = {k: v for k, v in raw.items() if k not in ("zones",)}
        p["zones"] = []
        for z in raw.get("zones") or []:
            z2 = dict(z)
            z2["s"] = "samples/" + names[z["s"]]
            p["zones"].append(z2)
        for fx in raw.get("fx") or []:
            if fx["type"] == "reverb":
                key = reverb_key(fx)
                if key not in irs:
                    irs[key] = "ir/" + hashlib.sha1(key.encode()).hexdigest()[:12] + ".ogg"
                    with tempfile.TemporaryDirectory() as tmp:
                        wav = os.path.join(tmp, "ir.wav")
                        sf.write(wav, reverb_ir(fx, sr_ir), sr_ir, subtype="PCM_24")
                        ffmpeg_vorbis(wav, os.path.join(dest, irs[key]), IR_QUALITY)
                p["reverb_ir"] = irs[key]
        if any(f["type"] == "limiter" for f in raw.get("fx") or []) or (raw.get("voice") or {}).get("glide_s"):
            p["note"] = (p.get("note", "") + " (The player has no limiter or glide yet; this patch plays without them.)").strip()
        patches.append(p)
    listed = [{"id": pid, "name": by_id[pid].get("name", pid), "group": by_id[pid].get("group", ""), "note": by_id[pid].get("note", "")}
              for pid in patch_ids]
    manifest = {"format": "catchy-instrument/1", "kind": "instrument", "id": inst_id, "name": name,
                "genre": genre or man.get("genre", ""), "default_patch": patch_ids[0], "patches": patches, "listed": listed,
                "credits": man.get("credits", [])}
    write_json(os.path.join(dest, "instrument.json"), manifest)
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(dest) for f in fs)
    print(f"instrument {inst_id}: {len(wanted)} patches, {len(need)} samples, {len(irs)} reverbs, {size / 1e6:.1f} MB")
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("song")
    s.add_argument("--song-dir", required=True)
    s.add_argument("--stems-dir", required=True)
    s.add_argument("--master", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--title")
    s.add_argument("--mix-lufs", type=float, help="loudness of the unmastered mix (the stems), to level the stems with the master")
    s.add_argument("--master-lufs", type=float, default=-14.0)
    s.add_argument("--out", required=True)
    i = sub.add_parser("instrument")
    i.add_argument("--instrument", required=True)
    i.add_argument("--datasets", default="datasets")
    i.add_argument("--patches", required=True, help="comma-separated patch ids; the first is the default")
    i.add_argument("--id", required=True)
    i.add_argument("--name", required=True)
    i.add_argument("--genre")
    i.add_argument("--max-seconds", type=float, default=8.0)
    i.add_argument("--out", required=True)
    lib = sub.add_parser("library")
    lib.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "song":
        build_song(a.song_dir, a.stems_dir, a.master, a.id, a.out, a.title, a.master_lufs, a.mix_lufs)
    elif a.cmd == "instrument":
        build_instrument(a.instrument, a.datasets, a.patches.split(","), a.id, a.name, a.out, a.max_seconds, genre=a.genre)
    write_json(os.path.join(a.out, "library.json"), scan_library(a.out))


if __name__ == "__main__":
    main()
