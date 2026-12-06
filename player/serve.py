#!/usr/bin/env python3
"""Serve the Catchy Player on this computer, so that a browser can open it at http://localhost:8765.

    python3 player/serve.py                 # the pack is the folder this file is in (the downloaded Catchy Player folder)
    python3 player/serve.py <pack folder>   # the app from here, the songs and instruments from another folder

Nothing leaves your computer. The page needs no server when you open index.html and use "Open pack folder"; this is for people who
prefer the address bar (it also remembers nothing and needs no folder picking).
"""
import functools
import http.server
import json
import mimetypes
import os
import sys
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("audio/ogg", ".ogg")
mimetypes.add_type("audio/midi", ".mid")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("image/jpeg", ".jpg")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, pack=None, **kwargs):
        self.pack = pack
        super().__init__(*args, directory=HERE, **kwargs)

    def translate_path(self, path):
        # a file of the pack folder wins over the app's own file of the same name
        rel = super().translate_path(path)[len(HERE):].lstrip(os.sep)
        for base in (self.pack, HERE):
            cand = os.path.join(base, rel)
            if os.path.isfile(cand) or (os.path.isdir(cand) and os.path.exists(os.path.join(cand, "index.html"))):
                return cand
        return os.path.join(HERE, rel)

    def do_GET(self):
        if self.path.split("?")[0] == "/library.json":
            from library import scan_library
            body = json.dumps(scan_library(self.pack)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


def main():
    pack = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else HERE
    port = int(os.environ.get("PORT", "8765"))
    server = None
    for p in range(port, port + 20):            # another copy may already be running: take the next free port
        try:
            server = http.server.ThreadingHTTPServer(("127.0.0.1", p), functools.partial(Handler, pack=pack))
            port = p
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit(f"No free port from {port} to {port + 19}.")
    url = f"http://localhost:{port}/"
    print(f"Catchy Player is running at {url}  (press Ctrl+C to stop)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
