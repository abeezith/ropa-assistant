"""Fallback UI host: serves the same page in the default browser on 127.0.0.1 (used if WebView2 is unavailable)."""
from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .settings import resource_path

PUBLIC = None  # set of callable method names


def public_methods(api):
    return sorted(n for n in dir(api) if not n.startswith("_") and callable(getattr(api, n)) and n not in ("window", "transport"))


def make_handler(api, token):
    names = set(public_methods(api))
    with open(resource_path("ui", "index.html"), "r", encoding="utf-8") as fh:
        page = fh.read().replace("<script>", f"<script>window.ROPA_TOKEN={json.dumps(token)};</script>\n<script>", 1)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            body = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            # custom header + no CORS response => other websites cannot call this API
            if self.headers.get("X-ROPA-Token") != token or not self.path.startswith("/api/"):
                self.send_error(403)
                return
            name = self.path[5:]
            n = int(self.headers.get("Content-Length") or 0)
            try:
                args = json.loads(self.rfile.read(n) or b"[]")
                if name not in names:
                    raise ValueError("unknown method")
                res = getattr(api, name)(*args)
                out = json.dumps(res, default=str)
            except Exception as e:
                out = json.dumps({"__error": f"{type(e).__name__}: {e}"})
            body = out.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return H


def serve(api, port=0, open_browser=True):
    token = secrets.token_urlsafe(24)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(api, token))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if open_browser:
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    return srv, url
