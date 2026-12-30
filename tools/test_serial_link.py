#!/usr/bin/env python3
"""Pty fake-board test for the dashboard USB-serial link (server half).

Spawns dashboard/server.py against a pty and plays the frame client half of
the handshake. Representative of the POST-fix board (review P0-A/P1-H): on
NEW it sends GET "-" (the NEW cycle must stream), then checks the equal-hash
skip (up-to-date GET gets no stream).

Usage: python3 tools/test_serial_link.py [http-port]
Exit 0 = pass.
"""
import hashlib
import os
import pty
import select
import subprocess
import sys
import time
import urllib.request

PORT = sys.argv[1] if len(sys.argv) > 1 else "8097"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
master, slave = os.openpty()
env = dict(os.environ)
env["INKYFRAME_SERIAL"] = os.ttyname(slave)
env["PORT"] = PORT
srv = subprocess.Popen(
    [sys.executable, os.path.join(REPO, "dashboard", "server.py")],
    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
os.set_blocking(master, False)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen("http://127.0.0.1:%s/health" % PORT, timeout=1)
            break
        except Exception:
            time.sleep(0.2)

    buf = b""
    new_hash = None
    streamed_md5 = None
    phase = "await-new"      # await-new -> stream-check -> skip-check
    skip_deadline = None
    t0 = time.time()
    while time.time() - t0 < 60:
        r, _, _ = select.select([master], [], [], 0.5)
        if r:
            buf += os.read(master, 65536)
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            line = line.strip()
            if phase == "skip-check" and line.startswith(b"INKY "):
                print("SKIP-CHECK FAIL: streamed for up-to-date GET")
                sys.exit(1)
            if phase == "await-new":
                if line.startswith(b"NEW "):
                    new_hash = line[4:].decode().strip()
                    # Post-P0-A board behaviour: a NEW-carrying cycle sends
                    # GET "-" ("send whatever is current"), NOT GET <new_hash>
                    # (the equal-hash skip would swallow that).
                    os.write(master, b"GET -\n")
                    phase = "stream-check"
            elif phase == "stream-check":
                if line.startswith(b"INKY "):
                    n = int(line.split(b" ")[1])
                    streamed_md5 = line.split(b" ")[2].decode()
                    hex_deadline = time.time() + 30
                    while b"\n" not in buf and time.time() < hex_deadline:
                        r, _, _ = select.select([master], [], [], 1)
                        if r:
                            buf += os.read(master, 65536)
                    if b"\n" not in buf:
                        print("STREAM FAIL: hex payload truncated")
                        sys.exit(1)
                    hx, buf = buf.split(b"\n", 1)
                    data = bytes.fromhex(hx.decode())
                    truth = urllib.request.urlopen(
                        "http://127.0.0.1:%s/latest.jpg" % PORT, timeout=5).read()
                    ok = (len(data) == n
                          and hashlib.md5(data).hexdigest() == streamed_md5
                          and data == truth and streamed_md5 == new_hash)
                    print("NEW-carrying GET: streamed, len_ok=%s md5_ok=%s "
                          "truth_ok=%s fresh=%s"
                          % (len(data) == n,
                             hashlib.md5(data).hexdigest() == streamed_md5,
                             data == truth, streamed_md5 == new_hash))
                    if not ok:
                        sys.exit(1)
                    os.write(master, ("GET %s\n" % streamed_md5).encode())
                    phase = "skip-check"
                    skip_deadline = time.time() + 5
        if phase == "skip-check" and skip_deadline and time.time() > skip_deadline:
            print("up-to-date GET skipped: pass")
            sys.exit(0)
        if phase == "await-new" and time.time() - t0 > 30:
            print("TIMEOUT waiting for NEW")
            sys.exit(1)
    print("TIMEOUT phase=%s" % phase)
    sys.exit(1)
finally:
    srv.kill()