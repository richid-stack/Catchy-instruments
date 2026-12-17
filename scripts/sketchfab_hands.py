#!/usr/bin/env python3
"""Find and fetch Sketchfab hand models for the Catchy Player's real-hands stage.

Only models under CC0, CC-BY or CC-BY-SA are taken (no NC / ND / Standard licences), each with an ATTRIBUTION.txt.
  search    public search API, no token needed: candidates.json / candidates.md and small preview pictures of the best ones.
  download  needs SKETCHFAB_TOKEN (your Sketchfab account's API token): model files + ATTRIBUTION.txt + info.json per model.
  both      search, then download the best few.
Nothing here decides what is good: a person (or Claude) looks at candidates.md and the previews, then downloads chosen ids.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.sketchfab.com/v3"
API_HOST = "api.sketchfab.com"
UA = "game-assets-hands/1.0"
ALLOWED = {"cc0": "CC0", "by": "CC-BY", "by-sa": "CC-BY-SA"}
DEFAULT_QUERIES = ["hand rigged", "realistic human hand", "hand anatomy", "hand skeleton rig", "hand piano", "pair of hands rigged"]
RIG_WORDS = ("rigged", "skeleton", "armature", "bones", "skinned", " rig", "rig ")
MIN_FACES, MAX_FACES = 1500, 300000


def get(url, token=None, raw=False, maxmb=90):
    """GET json (or bytes). The token is only ever sent to the Sketchfab API host, never to the signed file hosts."""
    headers = {"User-Agent": UA}
    if token and urllib.parse.urlparse(url).hostname == API_HOST:
        headers["Authorization"] = f"Token {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as r:
        if raw:
            data = r.read(maxmb * 1024 * 1024 + 1)
            if len(data) > maxmb * 1024 * 1024:
                raise ValueError(f"file is bigger than {maxmb} MB")
            return data
        return json.loads(r.read())


def clean_token(raw):
    """The secret as pasted: drop spaces, quotes and a leading 'Token ' that people copy along with the key."""
    t = (raw or "").strip().strip("\"'").strip()
    if t.lower().startswith("token "):
        t = t[6:].strip()
    return t or None


def check_token(token):
    """Says (without ever printing the token) whether Sketchfab accepts it. Returns a short text."""
    if not token:
        return "SKETCHFAB_TOKEN: not set (or empty)"
    shape = f"{len(token)} characters, {'hex only' if all(c in '0123456789abcdef' for c in token.lower()) else 'not hex only'}"
    try:
        me = get(f"{API}/me", token)
        return f"SKETCHFAB_TOKEN: accepted ({shape}), account {me.get('username') or me.get('displayName') or '?'}"
    except Exception as exc:
        return f"SKETCHFAB_TOKEN: Sketchfab answered {getattr(exc, 'code', type(exc).__name__)} to /me ({shape})"


LABELS = {"cc0": "cc0", "cc0 public domain": "cc0", "public domain": "cc0",
          "cc attribution": "by", "cc-by": "by", "attribution": "by",
          "cc attribution-sharealike": "by-sa", "cc-by-sa": "by-sa", "attribution-sharealike": "by-sa"}


def licence_slug(model, fallback=""):
    """Sketchfab gives a slug (by, by-sa, cc0, by-nc ...) on a model's page but only a label ('CC Attribution') in search results."""
    lic = model.get("license")
    if isinstance(lic, dict):
        lic = lic.get("slug") or lic.get("label") or ""
    lic = str(lic or fallback or "").strip().lower()
    return LABELS.get(lic, lic)


def author_of(model):
    user = model.get("user") or {}
    return user.get("displayName") or user.get("username") or "unknown"


def tag_names(model):
    return [(t.get("name") if isinstance(t, dict) else str(t)).lower() for t in (model.get("tags") or [])]


def rig_hint(model):
    text = " " + (model.get("name") or "").lower() + " " + " ".join(tag_names(model)) + " "
    return any(w in text for w in RIG_WORDS)


def score(model):
    """Rough ranking: a hand that is rigged or animated and not too heavy comes first. It only orders the list."""
    name = (model.get("name") or "").lower()
    faces = model.get("faceCount") or 0
    s = 0.0
    if "hand" in name or "hand" in tag_names(model):
        s += 2
    if rig_hint(model):
        s += 3
    if (model.get("animationCount") or 0) > 0:
        s += 1.5
    if MIN_FACES <= faces <= MAX_FACES:
        s += 1
    if any(w in name for w in ("glove", "cartoon", "lowpoly", "low poly", "low-poly")):
        s -= 1.5
    return round(s + math.log10(1 + (model.get("likeCount") or 0)), 2)


def thumb_url(model):
    images = (model.get("thumbnails") or {}).get("images") or []
    images = [i for i in images if i.get("url")]
    if not images:
        return ""
    # the picture closest to 400 px wide is enough to judge the look
    return min(images, key=lambda i: abs((i.get("width") or 0) - 400))["url"]


def summarize(model, requested, query):
    uid = model["uid"]
    return {
        "uid": uid,
        "name": model.get("name") or uid,
        "author": author_of(model),
        "license": requested,
        "faces": model.get("faceCount"),
        "vertices": model.get("vertexCount"),
        "animations": model.get("animationCount") or 0,
        "likes": model.get("likeCount") or 0,
        "tags": tag_names(model)[:12],
        "rig_hint": rig_hint(model),
        "url": model.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}",
        "thumb": thumb_url(model),
        "score": score(model),
        "queries": [query],
    }


def search(queries, per_query, token=None, pause=0.7):
    found = {}
    for q in queries:
        for lic in ALLOWED:
            params = urllib.parse.urlencode({"type": "models", "q": q, "downloadable": "true", "license": lic,
                                             "sort_by": "-likeCount", "count": per_query})
            try:
                try:
                    data = get(f"{API}/search?{params}", token)
                except urllib.error.HTTPError as exc:
                    if exc.code != 401 or not token:
                        raise
                    data = get(f"{API}/search?{params}", None)  # public search needs no token: a bad token must not block it
            except Exception as exc:  # one failed query must not stop the others
                print(f"search failed for {q!r} / {lic}: {exc}", file=sys.stderr)
                continue
            for m in data.get("results") or []:
                if not m.get("uid"):
                    continue
                if m["uid"] in found:
                    if q not in found[m["uid"]]["queries"]:
                        found[m["uid"]]["queries"].append(q)
                    continue
                found[m["uid"]] = summarize(m, lic, q)
            time.sleep(pause)
    return sorted(found.values(), key=lambda c: (-c["score"], -c["likes"]))


def candidates_md(cands, limit=60):
    lines = ["# Sketchfab hand candidates", "",
             "Licences CC0 / CC-BY / CC-BY-SA only. `rig?` is a hint from the name and tags, not proof: check the model.", "",
             "| # | name | author | licence | faces | anim | rig? | likes | link |", "|---|---|---|---|---|---|---|---|---|"]
    for i, c in enumerate(cands[:limit], 1):
        name = c["name"].replace("|", "/")[:60]
        lines.append(f"| {i} | {name} | {c['author'].replace('|', '/')[:30]} | {ALLOWED.get(c['license'], c['license'])} | {c['faces'] or '?'} "
                     f"| {c['animations']} | {'yes' if c['rig_hint'] else ''} | {c['likes']} | [{c['uid'][:8]}]({c['url']}) |")
    return "\n".join(lines) + "\n"


def thumb_list(cands, count, extra=24):
    """The best `count`, plus models with 'hand' in the name further down (a plain hand may be unrigged but still useful)."""
    rest = [c for c in cands[count:] if "hand" in c["name"].lower()][:extra]
    return cands[:count] + rest


def save_thumbs(cands, out, count):
    os.makedirs(f"{out}/thumbs", exist_ok=True)
    for c in thumb_list(cands, count):
        if not c["thumb"]:
            continue
        try:
            open(f"{out}/thumbs/{c['uid']}.jpg", "wb").write(get(c["thumb"], raw=True, maxmb=3))
        except Exception as exc:
            print(f"no preview for {c['uid']}: {exc}", file=sys.stderr)
        time.sleep(0.2)


def download(uids, token, out, maxmb=90):
    """Returns (done, skipped): lists of strings for the report."""
    done, skipped = [], []
    for uid in uids:
        try:
            info = get(f"{API}/models/{uid}", token)
            lic = licence_slug(info)
            if lic not in ALLOWED:
                skipped.append(f"{uid}: licence {lic or 'unknown'!r} is not CC0 / CC-BY / CC-BY-SA")
                continue
            if info.get("isDownloadable") is False:
                skipped.append(f"{uid}: not downloadable")
                continue
            dl = get(f"{API}/models/{uid}/download", token)
            glb = (dl.get("glb") or {}).get("url")
            gltf = (dl.get("gltf") or {}).get("url")
            if not (glb or gltf):
                skipped.append(f"{uid}: download answer had no glb or gltf ({sorted(dl)})")
                continue
            data = get(glb or gltf, raw=True, maxmb=maxmb)
            d = f"{out}/hands/{uid}"
            os.makedirs(d, exist_ok=True)
            fname = "model.glb" if glb else "model.gltf.zip"
            open(f"{d}/{fname}", "wb").write(data)
            name, author = info.get("name") or uid, author_of(info)
            url = info.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"
            lic_info = info.get("license") if isinstance(info.get("license"), dict) else {}
            open(f"{d}/ATTRIBUTION.txt", "w").write(
                f'"{name}" by {author} ({url}) is licensed under {ALLOWED[lic]}'
                f'{" (" + lic_info["url"] + ")" if lic_info.get("url") else ""}.\n')
            json.dump({"uid": uid, "name": name, "author": author, "license": lic, "url": url, "faces": info.get("faceCount"),
                       "vertices": info.get("vertexCount"), "animations": info.get("animationCount"), "file": fname,
                       "bytes": len(data), "tags": tag_names(info)}, open(f"{d}/info.json", "w"), indent=1)
            done.append(f"{uid}: {name} by {author} ({ALLOWED[lic]}), {fname}, {len(data) // 1024} KB")
        except Exception as exc:
            code = getattr(exc, "code", "")
            if code == 401:
                skipped.append(f"{uid}: SKETCHFAB_TOKEN was rejected (401); check the secret")
            else:
                skipped.append(f"{uid}: {type(exc).__name__} {code} {exc}")
        time.sleep(1.0)
    return done, skipped


def report_md(done, skipped):
    out = ["# Download report", ""]
    out += [f"- downloaded {d}" for d in done] or ["- nothing downloaded"]
    out += [""] + [f"- skipped {s}" for s in skipped]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["search", "download", "both"], default="search")
    ap.add_argument("--out", default="out")
    ap.add_argument("--queries", default="|".join(DEFAULT_QUERIES), help="search texts separated by |")
    ap.add_argument("--per-query", type=int, default=24)
    ap.add_argument("--thumbs", type=int, default=24)
    ap.add_argument("--uids", default="", help="model ids separated by spaces (download mode)")
    ap.add_argument("--top", type=int, default=4, help="both mode: how many of the best to download")
    ap.add_argument("--max-mb", type=int, default=90)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    token = clean_token(os.environ.get("SKETCHFAB_TOKEN"))
    print(check_token(token))
    uids = [u for u in a.uids.split() if u]
    for u in uids:
        if not all(ch in "0123456789abcdef" for ch in u) or len(u) != 32:
            print(f"not a Sketchfab model id: {u!r}", file=sys.stderr)
            return 2
    if a.mode in ("search", "both"):
        queries = [q.strip() for q in a.queries.split("|") if q.strip()]
        cands = search(queries, a.per_query, token)
        json.dump(cands, open(f"{a.out}/candidates.json", "w"), indent=1)
        open(f"{a.out}/candidates.md", "w").write(candidates_md(cands))
        save_thumbs(cands, a.out, a.thumbs)
        print(f"{len(cands)} candidates")
        if a.mode == "both":
            uids = [c["uid"] for c in cands if MIN_FACES <= (c["faces"] or 0) <= MAX_FACES][: a.top]
    if a.mode in ("download", "both"):
        if not token:
            msg = "SKETCHFAB_TOKEN is not set: add it as a repository secret (Sketchfab > Settings > Password & API > API token)."
            open(f"{a.out}/download_report.md", "w").write(f"# Download report\n\n{msg}\n")
            print(msg, file=sys.stderr)
            return 0 if a.mode == "both" else 2
        if not uids:
            print("no model ids to download", file=sys.stderr)
            return 2
        done, skipped = download(uids, token, a.out, a.max_mb)
        open(f"{a.out}/download_report.md", "w").write(report_md(done, skipped))
        print(report_md(done, skipped))
        if not done and a.mode == "download":
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
