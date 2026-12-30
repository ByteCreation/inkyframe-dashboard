"""Tiny stdlib HTTP service that serves the rendered dashboard JPEG.

Endpoints:
  GET /            minimal HTML page with <img src="/latest.jpg"> (debug)
  GET /state.json  {"hash": md5, "ts": epoch}
  GET /latest.jpg  the current JPEG (application/octet-stream)
  GET /health      "ok"

A background thread re-renders every REFRESH_INTERVAL seconds (env, default
300). Before the first real render completes, requests are served a
placeholder render (empty metrics, nonce 'BOOT').

Run: python3 dashboard/server.py   (listens on :8090, env PORT overrides)
"""

import hashlib
import io
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Make sibling imports work no matter the CWD.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import metrics  # noqa: E402
import render  # noqa: E402
import palette  # noqa: E402

PORT = int(os.environ.get("PORT", "8090"))
REFRESH_INTERVAL = float(os.environ.get("REFRESH_INTERVAL", "300"))
JPEG_QUALITY = 78

# Current state: {"jpeg": bytes, "hash": str, "ts": float} guarded by _state_lock.
_state = None
_state_lock = threading.Lock()


def render_to_jpeg(metrics_dict, nonce, ts):
    """metrics dict -> palette-dithered non-progressive JPEG bytes."""
    img = render.render(metrics_dict, nonce, ts)
    img = palette.dither(img)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=JPEG_QUALITY, progressive=False)
    return buf.getvalue()


def render_once():
    """One full render cycle; updates _state and logs one line."""
    t0 = time.time()
    nonce = os.urandom(4).hex()
    ts = time.time()
    m = metrics.sample()
    jpeg = render_to_jpeg(m, nonce, ts)
    digest = hashlib.md5(jpeg).hexdigest()
    global _state
    with _state_lock:
        _state = {"jpeg": jpeg, "hash": digest, "ts": ts}
    print("[render] ts=%.0f hash=%s %d bytes (%.1f KB) took %.2fs nonce=%s"
          % (ts, digest, len(jpeg), len(jpeg) / 1024.0, time.time() - t0, nonce),
          flush=True)


def placeholder_state():
    """BOOT placeholder used until the first real render finishes."""
    ts = time.time()
    jpeg = render_to_jpeg(metrics.empty(), "BOOT", ts)
    return {"jpeg": jpeg, "hash": hashlib.md5(jpeg).hexdigest(), "ts": ts}


def get_state():
    with _state_lock:
        if _state is not None:
            return _state
    # First request before first render completes: serve placeholder.
    print("[render] serving BOOT placeholder", flush=True)
    return placeholder_state()


def render_loop():
    while True:
        try:
            render_once()
        except Exception as exc:  # keep the loop alive; restart loop is backup
            print("[render] ERROR: %r" % (exc,), flush=True)
        time.sleep(REFRESH_INTERVAL)


class Handler(BaseHTTPRequestHandler):
    server_version = "inkyframe-dashboard/1.0"

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/state.json":
            st = get_state()
            body = ('{"hash": "%s", "ts": %.0f}' % (st["hash"], st["ts"])).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/latest.jpg":
            st = get_state()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(st["jpeg"])))
            self.end_headers()
            self.wfile.write(st["jpeg"])
        elif path == "/health":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/":
            body = (
                "<!doctype html><html><head><title>inkyframe dashboard</title>"
                "</head><body style='background:#222'>"
                "<img src='/latest.jpg' style='max-width:100%'>"
                "</body></html>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        # One-line request log instead of the verbose default.
        print("[http] %s %s" % (self.address_string(), fmt % args), flush=True)


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("[dashboard] listening on port %d (refresh every %.0fs)"
          % (PORT, REFRESH_INTERVAL), flush=True)
    t = threading.Thread(target=render_loop, daemon=True)
    t.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()