#!/usr/bin/env python3
"""Draw build/icon.png (512 x 512) from the player's logo. Needs Playwright with Chromium (python3 -I desktop/build/make_icon.py)."""
import os
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 30 30">
<rect width="30" height="30" rx="7" fill="#E27396"/><rect x="7" y="12" width="3.4" height="8" rx="1.7" fill="#12100E"/>
<rect x="13.3" y="7" width="3.4" height="16" rx="1.7" fill="#12100E"/><rect x="19.6" y="10" width="3.4" height="11" rx="1.7" fill="#12100E"/></svg>"""

with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 512, "height": 512})
    pg.set_content(f"<body style='margin:0;background:transparent'>{SVG}</body>")
    pg.screenshot(path=os.path.join(HERE, "icon.png"), omit_background=True)
    b.close()
print("wrote", os.path.join(HERE, "icon.png"))
