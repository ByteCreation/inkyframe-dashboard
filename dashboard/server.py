"""Tiny stdlib HTTP service that serves the rendered dashboard JPEG.

Endpoints:
  GET /            minimal HTML page with <img src="/latest.jpg"> (debug)
  GET /state.json  {"hash": md5, "ts": epoch}
  GET /latest.jpg  the current JPEG (application/octet-stream)
  GET /health      "ok"

A background thread re-renders every REFRESH_INTERVAL seconds (env, default
300). Before the first real render completes, requests are served a
placeholder render (empty metrics, nonce 'BOOT').

USB serial link (frame transport, replaces WiFi): while /dev/ttyACM0 exists
(env INKYFRAME_SERIAL overrides), two daemon threads speak the handshake from
frame/dashboard.py — "PING" every 2s keeps the board's bounded drain moving,
"NEW <md5>" on render change, and the JPEG (hex-encoded, text-safe stdin on
the board) is streamed after the board's "GET <md5>". No board attached ->
the link idles silently.

Run: python3 dashboard/server.py   (listens on :8090, env PORT overrides)
"""

import binascii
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
# v2 renderer is content-dense; 64 keeps the worst-case render at the ~80KB
# target (measured 2026-12-30 with the smoke fixture).
JPEG_QUALITY = 64

# Current state: {"jpeg": bytes, "hash": str, "ts": float} guarded by _state_lock.
# _prev_state keeps the previous render served at /latest-prev.jpg so the
# vision verifier can PASS a panel that is one render stale (review P1-B).
_state = None
_prev_state = None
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
    global _state, _prev_state
    with _state_lock:
        _prev_state = _state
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
        elif path == "/latest-prev.jpg":
            with _state_lock:
                st = _prev_state
            if st is None:
                self.send_error(404)
                return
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


# --------------------------------------------------------------------------
# USB serial link (frame transport). See frame/dashboard.py for the protocol.
# --------------------------------------------------------------------------
_serial_fd = None
_serial_port = None
# RLock: _serial_write calls _serial_close on OSError while holding the lock
# (review P0-C) — a plain Lock would deadlock there.
_serial_lock = threading.RLock()
_last_notified = None

# Probe order: explicit env override, then the ro-mounted host /dev (survives
# replugs — the Pico CDC takes a new ttyACM minor each time), then the
# container-local nodes. Stale binds ENXIO and are skipped by the open test.
_SERIAL_CANDIDATES = (
    ([os.environ["INKYFRAME_SERIAL"]] if os.environ.get("INKYFRAME_SERIAL") else [])
    + ["/host/dev/ttyACM%d" % i for i in range(8)]
    + ["/dev/ttyACM%d" % i for i in range(8)]
)


def _serial_open():
    global _serial_fd, _serial_port
    if _serial_fd is not None:
        return True
    for cand in _SERIAL_CANDIDATES:
        try:
            fd = os.open(cand, os.O_RDWR | os.O_NOCTTY)
        except OSError:
            continue
        try:
            # raw mode: kernel tty defaults include ECHO, which would echo the
            # board's GET line back to it (review P1)
            import termios
            import tty as tty_mod
            tty_mod.setraw(fd)
        except Exception:
            pass
        _serial_fd = fd
        _serial_port = cand
        print("[serial] link up on %s" % cand, flush=True)
        return True
    return False              # silent: retried by the tick thread (board may
                              # be absent or mid power-cycle)


def _serial_close():
    global _serial_fd
    with _serial_lock:
        if _serial_fd is not None:
            try:
                os.close(_serial_fd)
            except OSError:
                pass
            _serial_fd = None
            print("[serial] link down (%s) — will retry" % _serial_port,
                  flush=True)


def _serial_write(data):
    if _serial_fd is None:
        return
    buf = data if isinstance(data, bytes) else data.encode()
    try:
        with _serial_lock:
            while buf:
                n = os.write(_serial_fd, buf)
                buf = buf[n:]
    except OSError:
        # dead fd (unplug/replug): drop it so the tick re-probes (P0-C).
        # RLock makes this re-entrant from the writer's own lock hold.
        _serial_close()


_serial_reader_thread = None


def _serial_reader():
    """Read board lines; answer GET <md5> with the current JPEG (hex line)."""
    buf = b""
    while True:
        try:
            chunk = os.read(_serial_fd, 256)
        except OSError:
            _serial_close()
            return
        if not chunk:
            # EOF (device unplugged): b"" here, not an OSError. Closing lets
            # the tick re-probe; "continue" would spin at 100% CPU (P0-C).
            _serial_close()
            return
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            line = line.strip()
            if not line.startswith(b"GET "):
                continue
            h = line[4:].decode(errors="replace").strip()
            with _state_lock:
                st = _state
            # skip when the board is already up to date (per-cycle sync GET);
            # "-" means "send whatever is current" (fresh board). A GET that
            # carries the CURRENT hash would mean "I do not have it" (NEW
            # cycle) and is sent by the board as "-" instead (review P0-A);
            # a non-"-" GET equal to current is therefore an up-to-date board.
            if st is None or not h or (h != "-" and h == st["hash"]):
                continue
            jpeg = st["jpeg"]
            _serial_write("INKY %d %s\n" % (len(jpeg), st["hash"]))
            _serial_write(binascii.hexlify(jpeg) + b"\n")
            print("[serial] streamed %d bytes (GET %s)" % (len(jpeg), h),
                  flush=True)


def _serial_tick():
    """PING heartbeat + NEW on render change; reconnects after power cycles."""
    global _last_notified
    while True:
        if _serial_fd is None and not _serial_open():
            time.sleep(2)
            continue
        _serial_start_readers()   # idempotent: covers first start + reconnect
        _serial_write("PING\n")
        with _state_lock:
            st = _state
        if st is not None and st["hash"] != _last_notified:
            _last_notified = st["hash"]
            _serial_write("NEW %s\n" % st["hash"])
            print("[serial] NEW %s" % st["hash"], flush=True)
        time.sleep(2)


def _serial_start_readers():
    global _serial_reader_thread
    if _serial_reader_thread is None or not _serial_reader_thread.is_alive():
        _serial_reader_thread = threading.Thread(target=_serial_reader, daemon=True)
        _serial_reader_thread.start()


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("[dashboard] listening on port %d (refresh every %.0fs)"
          % (PORT, REFRESH_INTERVAL), flush=True)
    t = threading.Thread(target=render_loop, daemon=True)
    t.start()
    metrics.start_history()
    _serial_open()
    threading.Thread(target=_serial_tick, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()