#!/usr/bin/env python3
"""Find and fetch instrument photos from Wikimedia Commons, with their licences, for the player's photo slots.

Runs on a GitHub runner (the sandbox this was written in cannot reach Commons). Two steps:

  candidates   for each slot in player/photo_slots.json: search Commons, keep only files under CC0, public domain or CC BY
               (no share-alike, no non-commercial), leave out photos with people, and download small previews of the best few.
               Writes photo-work/<slot>.jpg (a contact sheet with numbered previews) and photo-work/candidates.json.
  final        read player/photo_choice.json ({slot: "File:Title.jpg"}), download each at up to 1800 px wide, save as
               player/photos/<slot>.jpg (no metadata) and player/photos/credits.json (author, licence, link).

    python3 scripts/fetch_photos.py candidates [slot,slot,...]    (only the named slots, to try new queries)
    python3 scripts/fetch_photos.py final
    python3 scripts/fetch_photos.py credits-md                    (no network: writes player/photos/CREDITS.md from credits.json)
"""
import io
import json
import math
import os
import re
import sys
import time

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLOTS = os.path.join(ROOT, "player", "photo_slots.json")
CHOICE = os.path.join(ROOT, "player", "photo_choice.json")
OUT_FINAL = os.path.join(ROOT, "player", "photos")
OUT_WORK = os.path.join(ROOT, "photo-work")
API = "https://commons.wikimedia.org/w/api.php"
UA = "CatchyInstrumentsPhotoFetch/0.1 (https://github.com/richid-stack/Catchy-instruments; noreply@anthropic.com) python-requests"
S = requests.Session()
S.headers["User-Agent"] = UA

# titles that point at people or events: the photo slot shows the instrument alone
PEOPLE = re.compile(r"\b(player|playing|plays|played|musician|musicians|band|concert|festival|performance|performing|live|orchestra|"
                    r"man|men|woman|women|girl|boy|child|children|kid|kids|student|students|teacher|portrait|wedding|street|"
                    r"parade|crowd|audience|lesson|class|busker|jazz club|solo|duo|trio|quartet|ensemble|dancer|singer|group)\b", re.I)


def get(url, **kw):
    for attempt in range(6):
        r = S.get(url, timeout=60, **kw)
        if r.status_code in (429, 503):
            time.sleep(2 + attempt * 3)
            continue
        r.raise_for_status()
        return r
    r.raise_for_status()
    return r


def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&amp;", "&").replace("&quot;", '"').replace("&#039;", "'").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", s).strip()


def licence_rank(short):
    """2 = no conditions, 1 = credit needed, 0 = not used (share-alike, non-commercial, unknown)."""
    t = (short or "").upper().replace("-", " ").strip()
    if t.startswith("CC0") or "PUBLIC DOMAIN" in t or t in ("PD", "PDM") or t.startswith("PD "):
        return 2
    if re.match(r"^CC BY( [0-9.]+)?( [A-Z]{2,3})?$", t) and "SA" not in t.split() and "NC" not in t.split() and "ND" not in t.split():
        return 1
    return 0


def query(q, limit=30, width=800):
    params = {
        "action": "query", "format": "json", "generator": "search", "gsrsearch": q + " filetype:bitmap", "gsrnamespace": 6,
        "gsrlimit": limit, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": width,
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Credit|ObjectName|ImageDescription|Restrictions",
    }
    pages = get(API, params=params).json().get("query", {}).get("pages", {})
    out = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [None])[0]
        if not ii:
            continue
        md = ii.get("extmetadata", {})
        out.append({
            "title": p["title"], "index": p.get("index", 999), "w": ii.get("width", 0), "h": ii.get("height", 0), "mime": ii.get("mime", ""),
            "thumb": ii.get("thumburl"), "url": ii.get("url"), "page": ii.get("descriptionurl"),
            "licence": md.get("LicenseShortName", {}).get("value", ""), "licence_url": md.get("LicenseUrl", {}).get("value", ""),
            "author": strip_html(md.get("Artist", {}).get("value", "")), "credit": strip_html(md.get("Credit", {}).get("value", "")),
            "description": strip_html(md.get("ImageDescription", {}).get("value", ""))[:200],
            "restrictions": strip_html(md.get("Restrictions", {}).get("value", "")),
        })
    return out


def score(c):
    aspect = c["w"] / max(1, c["h"])
    s = licence_rank(c["licence"]) * 2.0
    s += 1.0 if 1.3 <= aspect <= 2.3 else (0.3 if 1.0 <= aspect < 1.3 else 0.0)
    s += min(2.0, math.log10(max(1, c["w"] * c["h"])) - 5.5)
    s -= c["index"] * 0.03                                   # keep a little of Commons' own relevance order
    return s


def candidates():
    slots = json.load(open(SLOTS))
    only = [x for x in (sys.argv[2].split(",") if len(sys.argv) > 2 else []) if x.strip()]
    if only:
        slots = {k: v for k, v in slots.items() if k in only}
    os.makedirs(OUT_WORK, exist_ok=True)
    result = {}
    for slot, spec in slots.items():
        seen, pool = set(), []
        for q in spec["queries"]:
            try:
                found = query(q)
            except Exception as e:                           # one failed search must not stop the others
                print(f"  ! {slot}: {q!r}: {e}")
                continue
            time.sleep(0.5)
            for c in found:
                if c["title"] in seen:
                    continue
                seen.add(c["title"])
                if licence_rank(c["licence"]) == 0 or c["restrictions"]:
                    continue
                if PEOPLE.search(c["title"].rsplit(".", 1)[0]) or PEOPLE.search(c["description"][:120]):
                    continue
                if not c["mime"].startswith("image/jp") and c["mime"] != "image/png":
                    continue
                if c["w"] < 1200 or c["h"] < 700 or not c["thumb"]:
                    continue
                pool.append(c)
        pool.sort(key=score, reverse=True)
        top = pool[:4]
        print(f"{slot}: {len(seen)} found, {len(pool)} usable, keeping {len(top)}")
        previews = []
        for c in top:
            try:
                im = Image.open(io.BytesIO(get(c["thumb"]).content)).convert("RGB")
                previews.append(im)
                time.sleep(0.4)
            except Exception as e:
                print(f"  ! preview {c['title']}: {e}")
                previews.append(None)
        result[slot] = [{k: c[k] for k in ("title", "page", "licence", "author", "w", "h", "description")} for c in top]
        if any(previews):
            sheet(slot, spec["label"], top, previews)
    json.dump(result, open(os.path.join(OUT_WORK, "candidates.json"), "w"), indent=1, ensure_ascii=False)
    missing = [s for s, c in result.items() if not c]
    print("slots without any usable photo:", missing or "none")


def sheet(slot, label, cands, previews):
    cw, ch = 520, 340
    W, H = cw * 2 + 30, ch * 2 + 70
    img = Image.new("RGB", (W, H), (24, 22, 20))
    d = ImageDraw.Draw(img)
    try:
        f1 = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
        f2 = ImageFont.truetype("DejaVuSans.ttf", 13)
    except Exception:
        f1 = f2 = ImageFont.load_default()
    d.text((10, 8), f"{slot}: {label}", fill=(241, 233, 223), font=f1)
    for i, (c, im) in enumerate(zip(cands, previews)):
        x, y = 10 + (i % 2) * (cw + 10), 42 + (i // 2) * (ch + 10)
        if im:
            t = im.copy()
            t.thumbnail((cw, ch - 38))
            img.paste(t, (x + (cw - t.width) // 2, y))
        d.rectangle([x, y, x + 34, y + 30], fill=(226, 115, 150))
        d.text((x + 10, y + 4), str(i + 1), fill=(18, 16, 14), font=f1)
        name = c["title"].replace("File:", "")[:62]
        d.text((x, y + ch - 36), f"{name}", fill=(241, 233, 223), font=f2)
        d.text((x, y + ch - 20), f"{c['licence']} | {c['author'][:40]} | {c['w']}x{c['h']}", fill=(163, 150, 137), font=f2)
    img.save(os.path.join(OUT_WORK, f"{slot}.jpg"), quality=78)


def final():
    choice = json.load(open(CHOICE))
    os.makedirs(OUT_FINAL, exist_ok=True)
    credits, failed = {}, []
    for slot, title in choice.items():
        try:
            found = [c for c in query_title(title) if c["title"] == title]
            if not found:
                raise RuntimeError("title not found")
            c = found[0]
            if licence_rank(c["licence"]) == 0:
                raise RuntimeError(f"licence not allowed: {c['licence']}")
            im = Image.open(io.BytesIO(get(c["thumb"]).content)).convert("RGB")
            im.save(os.path.join(OUT_FINAL, slot + ".jpg"), quality=80, optimize=True, progressive=True)
            credits[slot] = {"title": c["title"], "page": c["page"], "author": c["author"], "licence": c["licence"],
                             "licence_url": c["licence_url"], "source": "Wikimedia Commons", "width": im.width, "height": im.height}
            print(f"{slot}: {c['title']} ({c['licence']}), {im.width}x{im.height}")
            time.sleep(0.5)
        except Exception as e:
            failed.append(slot)
            print(f"  ! {slot}: {title}: {e}")
    json.dump(credits, open(os.path.join(OUT_FINAL, "credits.json"), "w"), indent=1, ensure_ascii=False)
    if failed:
        print("FAILED:", failed)
        sys.exit(1)


def credits_md():
    credits = json.load(open(os.path.join(OUT_FINAL, "credits.json")))
    lines = ["# Photo credits", "",
             "Instrument photographs from Wikimedia Commons, used under the licence shown. Only CC0, public domain and CC BY files are used.", "",
             "| Picture | Photographer | Licence | Source |", "|---|---|---|---|"]
    for slot, c in sorted(credits.items()):
        title = c["title"].replace("File:", "").replace("|", "/")
        lic = f"[{c['licence']}]({c['licence_url']})" if c.get("licence_url") else c["licence"]
        lines.append(f"| {slot} | {c['author'].replace('|', '/') or 'Unknown'} | {lic} | [{title}]({c['page']}) |")
    open(os.path.join(OUT_FINAL, "CREDITS.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("wrote", os.path.join(OUT_FINAL, "CREDITS.md"))


def query_title(title):
    params = {
        "action": "query", "format": "json", "titles": title, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1800,
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Credit|ObjectName|ImageDescription|Restrictions",
    }
    pages = get(API, params=params).json().get("query", {}).get("pages", {})
    out = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [None])[0]
        if not ii:
            continue
        md = ii.get("extmetadata", {})
        out.append({"title": p["title"], "thumb": ii.get("thumburl") or ii.get("url"), "page": ii.get("descriptionurl"),
                    "licence": md.get("LicenseShortName", {}).get("value", ""), "licence_url": md.get("LicenseUrl", {}).get("value", ""),
                    "author": strip_html(md.get("Artist", {}).get("value", ""))})
    return out


if __name__ == "__main__":
    {"candidates": candidates, "final": final, "credits-md": credits_md}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
