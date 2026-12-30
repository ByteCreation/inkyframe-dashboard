#!/usr/bin/env python3
"""Frame network diagnostic — run in the board's post-boot awake window.

The board sleeps 5 min between update cycles and the REPL is buffered while
sleeping, so this must run right after a power cycle / reset (awake ~60-90s).

Discriminates the failure modes seen on 2026-12-30 (fetch EHOSTUNREACH):
  1. no DHCP lease        -> ifconfig shows 0.0.0.0
  2. lease but no LAN     -> ping/gateway unreachable, internet also fails
  3. AP client isolation  -> internet OK but LAN peer (192.168.0.23) fails
  4. all fine             -> health endpoint answers

Usage: sudo -n python3 tools/frame-diag.py   (needs dialout access)
"""
import serial
import sys
import time

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyACM0"

s = serial.Serial(PORT, 115200, timeout=2)
s.write(b"\x03")
time.sleep(0.5)
s.read(65536)


def q(cmd, deadline=20.0, marker=">>> "):
    s.write(cmd.encode() + b"\r\n")
    buf = b""
    t0 = time.time()
    mb = marker.encode()
    while time.time() - t0 < deadline:
        chunk = s.read(65536)
        if chunk:
            buf += chunk
            if mb in buf:
                break
    return buf.decode(errors="replace")


print("== 1. interface / lease ==")
print(q("import network; w=network.WLAN(network.STA_IF); print('connected', w.isconnected(), w.ifconfig())"))

print("== 2. scan (is the AP even visible?) ==")
print(q("import network; w=network.WLAN(network.STA_IF); print([ (a[0], a[3], a[4]) for a in w.scan() if a[0] and b'SKY' in a[0] or True][:8])", 25))

print("== 3. LAN peer: dashboard server ==")
print(q("exec(\"try:\\n from urllib import urequest\\n r = urequest.urlopen('http://192.168.0.23:8090/health')\\n print('LAN-OK', r.read(32))\\nexcept Exception as e:\\n print('LAN-ERR', type(e).__name__, e)\")", 25))

print("== 4. internet (isolation discriminator) ==")
print(q("exec(\"try:\\n from urllib import urequest\\n r = urequest.urlopen('http://example.com/')\\n print('INET-OK', len(r.read(64)))\\nexcept Exception as e:\\n print('INET-ERR', type(e).__name__, e)\")", 25))

s.close()