# Inky Frame 7.3" thin client — btop dashboard display over USB serial.
#
# Pimoroni launcher contract (see /main.py on the board): the launcher injects
# `graphics`, `WIDTH`, `HEIGHT` and calls update() then draw() every
# UPDATE_INTERVAL minutes. Boot into this app with state.json
# {"run": "dashboard"}; hold A+E + Reset returns to the stock launcher.
#
# Transport: USB CDC serial (the same wire the REPL lives on), NOT WiFi — the
# board is permanently docked to the dev machine and WiFi was flaky at -75dBm.
# Protocol (server side: dashboard/server.py serial-link threads):
#   server -> board: "PING\n" every 2s (keeps the bounded drain below moving),
#                    "NEW <md5>\n" when the render hash changes
#   board  -> server: "GET <md5>\n" when NEW differs from the local hash
#   server -> board: "INKY <nbytes> <md5>\n" + "<hex>\n" (JPEG as hex)
# The server streams only after GET, so the board's RX buffer never overflows;
# PING/NEW lines are tiny and persist in the firmware RX buffer until read.
# JPEG travels hex-encoded (~2x bytes, ~12s at 115200) because MicroPython
# sys.stdin is a text stream — raw binary would risk UTF-8 mangling.
#
# Per cycle (UPDATE_INTERVAL = 1 min):
#   update(): drain serial for a bounded window; on a changed NEW, GET +
#             receive the hex JPEG to /dash.jpg (or /sd/dash.jpg with a
#             card), persist the hash in /dash-hash.txt, set the dirty flag.
#             Never crash the loop.
#   draw():   ONLY when dirty (refresh-on-change, ghosting control): jpegdec
#             into the PSRAM framebuffer + update(). Nightly 03:00 taupe clear.

import gc
import os
import sys
import time

try:
    import machine
    import uos
    from sdcard import SDCard
    HAVE_SD = True
except ImportError:
    HAVE_SD = False

from ubinascii import unhexlify

HASH_FILE = "/dash-hash.txt"
DRAIN_WINDOW = 5        # seconds of serial draining per update() call
STREAM_TIMEOUT = 45     # seconds to receive a full hex JPEG once streaming
TAUPE_PEN = 6           # ACeP taupe; verify on glass (7th pen)

UPDATE_INTERVAL = 1     # minutes; the hash gate makes this a floor, not a cost

# injected by the launcher (main.py)
graphics = None
WIDTH = None
HEIGHT = None

_sd_mounted = False
_staged = None          # path of the currently-displayed image
_dirty = False
_cleared_day = None
_waiting_drawn = False
_fail_count = 0


def _stage_path():
    """Mount /sd on first use if a card is present; else internal flash."""
    global _sd_mounted
    if HAVE_SD and not _sd_mounted:
        try:
            spi = machine.SPI(0, sck=machine.Pin(18), mosi=machine.Pin(19),
                              miso=machine.Pin(16))
            sd = SDCard(spi, machine.Pin(22))
            uos.mount(sd, "/sd")
            _sd_mounted = True
        except OSError:
            _sd_mounted = False          # no card: fall back to internal flash
    return "/sd/dash.jpg" if _sd_mounted else "/dash.jpg"


def _read_hash():
    try:
        with open(HASH_FILE) as f:
            return f.read().strip() or None
    except OSError:
        return None


def _write_hash(h):
    with open(HASH_FILE, "w") as f:
        f.write(h)


def _readline(deadline):
    """Blocking-with-deadline readline on stdin. Returns (bytes, ok).

    PING (~1Hz) guarantees bytes arrive, so read(1) never hangs past the
    deadline; read(1)-per-char is the portable MicroPython floor.
    """
    line = bytearray()
    while time.time() < deadline:
        c = sys.stdin.read(1)
        if c is None or c == "":
            continue
        if c == "\n":
            return bytes(line), True
        if c != "\r":
            line += c.encode()
    return None, False


def _md5(data):
    try:
        from uhashlib import md5
        return md5(data).digest().hex()
    except (ImportError, ValueError):
        return None


def _warn_led(on):
    try:
        import inky_helper as ih
        if on:
            ih.led_warn.on()
        else:
            ih.led_warn.off()
    except Exception:
        pass


def _draw_waiting():
    graphics.set_pen(1)          # white
    graphics.clear()
    graphics.set_pen(0)          # black
    graphics.set_font("bitmap8")
    msg = "waiting for dashboard server"
    w = graphics.measure_text(msg, 2)
    graphics.text(msg, (WIDTH - w) // 2, HEIGHT // 2 - 10, WIDTH, 2)
    graphics.update()


def _adopt_or_reset():
    """Boot adoption (review P0-B): a valid /dash.jpg on flash survives resets,
    so adopt it instead of showing the waiting screen until the next NEW. If the
    image is gone but a hash file lingers, clear the hash so the next GET is
    "-" (forces a stream)."""
    global _staged, _dirty   # _dirty MUST be global: a function-local
    if _staged is not None:  # assignment leaves draw() skipping the adopt
        return
    path = _stage_path()
    try:
        if os.path.getsize(path) > 0:
            _staged = path
            _dirty = True
            return
    except OSError:
        pass
    try:
        os.remove(HASH_FILE)
    except OSError:
        pass


def update():
    """Drain the serial handshake; fetch a new JPEG when the server offers one."""
    global _staged, _dirty, _fail_count
    gc.collect()
    try:
        _adopt_or_reset()
        lines = []
        deadline = time.time() + DRAIN_WINDOW
        while time.time() < deadline:
            line, ok = _readline(deadline)
            if not ok:
                break
            lines.append(line)

        new_hash = None
        for line in lines:
            if line.startswith(b"NEW "):
                h = line[4:].decode().strip()
                if h and h != _read_hash():
                    new_hash = h
        # Per-cycle sync GET. A NEW-carrying GET means "I do not have this,
        # send it" -> always "-" so the equal-hash skip never swallows it
        # (review P0-A). An up-to-date board GETs its local hash so the server
        # skips the pointless ~160KB stream. Fresh boot: hash file cleared by
        # _adopt_or_reset -> "-" -> stream.
        want = "-" if new_hash else (_read_hash() or "-")
        sys.stdout.write("GET %s\n" % want)
        sys.stdout.flush()
        # server replies "INKY <nbytes> <md5>\n" + "<hex>\n", or stays silent
        # (we are up to date). PING lines may interleave; wait briefly for
        # the header, skip anything else, and return cleanly when silent.
        hdr = None
        t_end = time.time() + 6
        while time.time() < t_end and hdr is None:
            line, ok = _readline(t_end)
            if ok and line.startswith(b"INKY "):
                hdr = line
        if hdr is None:
            return
        parts = hdr.split(b" ")
        if len(parts) < 3:
            raise OSError("bad INKY header")
        n = int(parts[1])
        want_md5 = parts[2].decode()
        hexline, ok = _readline(time.time() + STREAM_TIMEOUT)
        if not ok:
            raise OSError("no hex payload")
        data = unhexlify(hexline)
        if len(data) != n:
            raise OSError("short stream %d/%d" % (len(data), n))
        got = _md5(data)
        if want_md5 and got and got != want_md5:
            raise OSError("md5 mismatch")
        dest = _stage_path()
        with open(dest, "wb") as f:
            f.write(data)
        # persist the DATA's md5 (header), not the NEW hash: the server may
        # have re-rendered between NEW and GET — storing want_md5 keeps the
        # hash gate honest.
        _write_hash(want_md5)
        _staged = dest
        _dirty = True
        _fail_count = 0
        _warn_led(False)
    except (OSError, ValueError) as e:
        # ValueError: int()/unhexlify()/decode() on a malformed stream —
        # the loop must never crash (review P0-D).
        _fail_count += 1
        print("dashboard: serial fetch failed (%s) — keeping last good image" % e)
        if _fail_count >= 3:
            _warn_led(True)


def draw():
    """Panel update ONLY when a new image arrived (refresh-on-change)."""
    global _dirty, _cleared_day, _waiting_drawn
    if _staged is None:
        if not _waiting_drawn:
            _draw_waiting()
            _waiting_drawn = True   # one draw, then idle: repeated identical
        return                      # ACeP refreshes wear the panel (P2-H)
    lt = time.localtime()
    if lt.tm_hour == 3 and _cleared_day != lt.tm_yday:
        # nightly taupe clear (ghosting control); forces one extra refresh
        graphics.set_pen(TAUPE_PEN)
        graphics.clear()
        graphics.update()
        _cleared_day = lt.tm_yday
        return
    if not _dirty:
        return
    import jpegdec
    gc.collect()
    graphics.set_pen(1)
    graphics.clear()
    jpeg = jpegdec.JPEG(graphics)
    jpeg.open_file(_staged)
    jpeg.decode()
    graphics.update()
    _dirty = False