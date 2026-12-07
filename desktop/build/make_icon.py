#!/usr/bin/env python3
"""Draw build/icon.png (512 x 512) and build/icon.ico (16 to 256 px) from the player's logo. Needs Playwright with Chromium and Pillow
(python3 -I desktop/build/make_icon.py). The same drawing is in player/index.html (header and tab icon): change both together."""
import io
import os
from playwright.sync_api import sync_playwright
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 32 32"><defs>
  <linearGradient id="lg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#F6A0BE"/><stop offset=".55" stop-color="#E9809F"/><stop offset="1" stop-color="#E8A33D"/></linearGradient>
  <linearGradient id="gl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".30"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
</defs>
<rect width="32" height="32" rx="8" fill="url(#lg)"/>
<path d="M0 8a8 8 0 0 1 8-8h16a8 8 0 0 1 8 8v8H0z" fill="url(#gl)"/>
<rect x=".25" y=".25" width="31.5" height="31.5" rx="7.75" fill="none" stroke="#fff" stroke-opacity=".22" stroke-width=".5"/>
<g fill="#14100E"><rect x="5.1" y="12.5" width="2.6" height="7" rx="1.3"/><rect x="9.9" y="9.5" width="2.6" height="13" rx="1.3"/><rect x="14.7" y="6" width="2.6" height="20" rx="1.3"/><rect x="19.5" y="10.5" width="2.6" height="11" rx="1.3"/><rect x="24.3" y="13" width="2.6" height="6" rx="1.3"/></g></svg>"""

with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 512, "height": 512})
    pg.set_content(f"<body style='margin:0;background:transparent'>{SVG}</body>")
    png = pg.screenshot(omit_background=True)
    b.close()
img = Image.open(io.BytesIO(png)).convert("RGBA")
img.save(os.path.join(HERE, "icon.png"))
img.save(os.path.join(HERE, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote icon.png and icon.ico in", HERE)
