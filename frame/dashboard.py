# Inky Frame 7.3" thin client — btop dashboard display.
#
# Pimoroni launcher contract (see /main.py on the board): the launcher injects
# `graphics`, `WIDTH`, `HEIGHT` and calls update() then draw() every
# UPDATE_INTERVAL minutes. Boot into this app with state.json
# {"run": "dashboard"}; hold A+E + Reset returns to the stock launcher.
#
# Per cycle:
#   update(): poll SERVER/state.json; ONLY when the hash changed, stream
#             SERVER/latest.jpg to a staging file in 1KB chunks (RAM-tight —
#             same pattern as the stock xkcd example). On failure keep the
#             last good image; never crash the loop.
#   draw():   jpegdec straight into the PSRAM framebuffer, then update().
#
# Staging: /sd/dash.jpg when an SD card is present, else /dash.jpg on the
# internal user FS (~240KB free; JPEG target <=80KB, single generation).
# The hash persists across machine.reset() cycles in /dash-hash.txt.

import gc
import time

try:
    import machine
    import uos
    from sdcard import SDCard
    HAVE_SD = True
except ImportError:
    HAVE_SD = False

from urllib import urequest

SERVER = "http://192.168.0.23:8090"
UPDATE_INTERVAL = 5          # minutes; the hash gate makes this a floor, not a cost
HASH_FILE = "/dash-hash.txt"
CHUNK = 1024

# injected by the launcher (main.py)
graphics = None
WIDTH = None
HEIGHT = None

_sd_mounted = False
_staged = None               # path of the currently-displayed image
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


def _extract_hash(body):
    """Minimal JSON scrape: value of the first "hash" key (hex, no quotes inside)."""
    i = body.find(b'"hash"')
    if i < 0:
        return None
    i = body.find(b':', i)
    if i < 0:
        return None
    i = body.find(b'"', i)
    if i < 0:
        return None
    j = body.find(b'"', i + 1)
    if j < 0:
        return None
    return body[i + 1:j].decode()


def _fetch(path, dest):
    """Stream a URL to `dest` in CHUNK pieces (xkcd-example pattern, partial-safe)."""
    sock = urequest.urlopen(path)
    with open(dest, "wb") as f:
        buf = bytearray(CHUNK)
        while True:
            n = sock.readinto(buf)
            if n == 0:
                break
            f.write(buf[:n])
    sock.close()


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


def _ensure_ip(wait_s=25):
    """Wait for a DHCP lease: association alone isn't routable. The first
    post-boot cycle raced DHCP and died EHOSTUNREACH, then idled 5 min."""
    try:
        import network
        w = network.WLAN(network.STA_IF)
        for _ in range(wait_s):
            if w.ifconfig()[0] != "0.0.0.0":
                return True
            time.sleep(1)
    except Exception:
        pass
    return False


def update():
    global _staged, _fail_count
    gc.collect()
    if not _ensure_ip():
        _fail_count += 1
        print("dashboard: no dhcp lease yet — retrying next cycle")
        return
    try:
        sock = urequest.urlopen(SERVER + "/state.json")
        body = sock.read(512)
        sock.close()
        h = _extract_hash(body)
        if h is None:
            raise OSError("no hash in state.json")
        if h == _read_hash():
            _fail_count = 0            # content unchanged: no refresh needed
            return
        dest = _stage_path()
        _fetch(SERVER + "/latest.jpg", dest)
        _write_hash(h)
        _staged = dest
        _fail_count = 0
    except OSError as e:
        _fail_count += 1
        print("dashboard: fetch failed (%s) — keeping last good image" % e)
        if _fail_count >= 3:
            _warn_led(True)


def draw():
    if _staged is None:
        _draw_waiting()               # nothing fetched yet
        return
    import jpegdec
    gc.collect()
    graphics.set_pen(1)
    graphics.clear()
    jpeg = jpegdec.JPEG(graphics)
    jpeg.open_file(_staged)
    jpeg.decode()
    graphics.update()
    _warn_led(False)