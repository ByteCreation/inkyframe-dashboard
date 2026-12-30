"""800x480 btop-style dashboard renderer for the Inky Frame 7.3".

render(metrics, nonce, ts) -> PIL RGB Image, deterministic for a given
(metrics, nonce, ts). White background, black frames/text, palette colours
only for bars/accents. A fixed top-right nonce block (white bg, black text)
is drawn last so the vision verifier can always read it.
"""

import math
import os
import time

from PIL import Image, ImageDraw, ImageFont

from palette import BLACK, WHITE, RED, GREEN, BLUE, YELLOW, ORANGE

W, H = 800, 480

# --------------------------------------------------------------------------
# Fonts: bundled TTF first, system fallback, default last.
# --------------------------------------------------------------------------
_FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
_REGULAR_CANDIDATES = [
    os.path.join(_FONT_DIR, "DejaVuSansMono.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]
_BOLD_CANDIDATES = [
    os.path.join(_FONT_DIR, "DejaVuSansMono-Bold.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
]
SIZES = (12, 14, 20, 28, 40)
_fonts = {}


def _font(size, bold=False):
    key = (size, bold)
    if key not in _fonts:
        f = None
        for path in (_BOLD_CANDIDATES if bold else _REGULAR_CANDIDATES):
            if os.path.exists(path):
                try:
                    f = ImageFont.truetype(path, size)
                    break
                except OSError:
                    pass
        _fonts[key] = f if f is not None else ImageFont.load_default(size=size)
    return _fonts[key]


# Status colour for a 0-100 percentage: red >80, orange >60, yellow >40,
# green otherwise. Blue is reserved for informational accents.
def _status_color(pct):
    if pct is None:
        return BLACK
    if pct > 80:
        return RED
    if pct > 60:
        return ORANGE
    if pct > 40:
        return YELLOW
    return GREEN


def _fmt_pct(v):
    return "n/a" if v is None else "%d%%" % round(v)


def _fmt_gb(mb):
    return "n/a" if mb is None else "%.1fG" % (mb / 1024.0)


def _bar(draw, x, y, w, h, frac, color=None):
    """Thin black-framed horizontal bar filled to frac (0..1)."""
    draw.rectangle([x, y, x + w, y + h], outline=BLACK, width=1)
    if frac is None:
        return
    frac = max(0.0, min(1.0, frac))
    if color is None:
        color = _status_color(frac * 100.0)
    iw = int((w - 4) * frac)
    if iw > 0:
        draw.rectangle([x + 2, y + 2, x + 2 + iw, y + h - 2], fill=color)


def _frame(draw, x0, y0, x1, y1):
    draw.rectangle([x0, y0, x1, y1], outline=BLACK, width=2)


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------


def _draw_gpu(draw, m, top=8, bottom=214):
    """Top ~45%: one panel per GPU side by side (stacked if >2)."""
    _frame(draw, 8, top, W - 8, bottom)
    draw.text((16, top + 6), "GPU", font=_font(20, bold=True), fill=BLACK)

    gpus = m.get("gpus") or [None, None]
    gpus = list(gpus)
    while len(gpus) < 2:
        gpus.append(None)

    area_top = top + 34
    area_h = bottom - area_top - 6

    if all(g is None for g in gpus):
        # Single n/a panel, centred.
        draw.text((W // 2 - 90, area_top + area_h // 2 - 20), "GPU: n/a",
                  font=_font(28, bold=True), fill=BLACK)
        return

    stacked = len(gpus) > 2
    n = len(gpus)
    for i, g in enumerate(gpus[:max(2, n)]):
        if stacked:
            px, py = 14, area_top + i * (area_h // n)
            pw, ph = W - 28, area_h // n - 4
        else:
            pw = (W - 28 - 8) // 2
            px = 14 + i * (pw + 8)
            py, ph = area_top, area_h

        draw.text((px + 4, py + 2), "GPU %d" % i, font=_font(20, bold=True),
                  fill=BLACK)

        if g is None:
            draw.text((px + 4, py + 34), "n/a", font=_font(40, bold=True),
                      fill=BLACK)
            continue

        # Big util % + temp on the right.
        util = g.get("util")
        draw.text((px + 4, py + 26), _fmt_pct(util if util is not None else None),
                  font=_font(40, bold=True), fill=BLACK)
        temp = g.get("temp_c")
        temp_s = "n/a" if temp is None else "%.0f°C" % temp
        tw = draw.textlength(temp_s, font=_font(20))
        draw.text((px + pw - 8 - tw, py + 40), temp_s, font=_font(20), fill=BLACK)

        # Util bar (label above the bar so it stays legible on any fill).
        by = py + 84
        draw.text((px + 4, by - 15), "UTIL", font=_font(12), fill=BLACK)
        _bar(draw, px + 4, by, pw - 8, 14,
             None if util is None else util / 100.0)

        # VRAM bar.
        vy = py + 116
        mu, mt = g.get("mem_used_mb"), g.get("mem_total_mb")
        frac = None
        if mu is not None and mt:
            frac = mu / mt
        used_s = _fmt_gb(mu)
        tot_s = _fmt_gb(mt)
        draw.text((px + 4, vy - 15), "VRAM %s/%s" % (used_s, tot_s),
                  font=_font(12), fill=BLACK)
        _bar(draw, px + 4, vy, pw - 8, 14, frac, color=BLUE)


def _draw_cpu(draw, m, top=220, bottom=336):
    """Middle ~25%: total %, per-core bars, load averages."""
    _frame(draw, 8, top, W - 8, bottom)
    draw.text((16, top + 4), "CPU", font=_font(20, bold=True), fill=BLACK)

    total = m.get("cpu_total")
    draw.text((16, top + 30), _fmt_pct(total), font=_font(40, bold=True),
              fill=BLACK)

    # Load averages + CPU temp under the big number.
    la = m.get("loadavg")
    load_s = "n/a" if not la else "load %.2f %.2f %.2f" % tuple(la[:3])
    draw.text((16, top + 78), load_s, font=_font(12), fill=BLACK)
    temp = m.get("cpu_temp")
    temp_s = "n/a" if temp is None else "cpu %.1f°C" % temp
    draw.text((16, top + 94), temp_s, font=_font(12), fill=BLACK)

    # Per-core thin horizontal bars, compact grid.
    cores = m.get("cpu_cores") or []
    n = len(cores)
    if n == 0:
        draw.text((220, top + 50), "cores: n/a", font=_font(14), fill=BLACK)
        return
    cols = 1 if n <= 8 else (2 if n <= 16 else 4)
    rows = math.ceil(n / cols)
    ax0, ax1 = 200, W - 16
    ay0, ay1 = top + 8, bottom - 8
    col_w = (ax1 - ax0) // cols
    row_h = min(14, (ay1 - ay0) // max(1, rows))
    bar_h = min(10, row_h - 3)
    for i, pct in enumerate(cores):
        cx = ax0 + (i % cols) * col_w
        cy = ay0 + (i // cols) * row_h
        if cy + bar_h > ay1:
            break  # not enough room for the rest; drop gracefully
        draw.text((cx, cy - 1), str(i), font=_font(12), fill=BLACK)
        _bar(draw, cx + 18, cy, col_w - 26, bar_h,
             None if pct is None else pct / 100.0)


def _draw_ram(draw, m, top=342, bottom=396):
    """RAM used/available bar + swap if present."""
    _frame(draw, 8, top, W - 8, bottom)
    mem = m.get("mem")
    draw.text((16, top + 4), "RAM", font=_font(20, bold=True), fill=BLACK)
    if not mem:
        draw.text((90, top + 8), "n/a", font=_font(20), fill=BLACK)
        return

    used_pct = mem.get("used_pct")
    frac = None if used_pct is None else used_pct / 100.0
    _bar(draw, 90, top + 8, 420, 20, frac)
    txt = "%s/%s (%s)" % (_fmt_gb(mem.get("used_mb")),
                          _fmt_gb(mem.get("total_mb")), _fmt_pct(used_pct))
    draw.text((520, top + 10), txt, font=_font(14), fill=BLACK)

    # Swap row.
    swap_pct = mem.get("swap_pct")
    if swap_pct is None:
        draw.text((90, top + 36), "swap: none", font=_font(12), fill=BLACK)
    else:
        sfrac = swap_pct / 100.0
        _bar(draw, 140, top + 34, 370, 14, sfrac)
        draw.text((16, top + 35), "SWAP", font=_font(12), fill=BLACK)
        stxt = "%s/%s (%s)" % (_fmt_gb(mem.get("swap_used_mb")),
                               _fmt_gb(mem.get("swap_total_mb")),
                               _fmt_pct(swap_pct))
        draw.text((520, top + 34), stxt, font=_font(12), fill=BLACK)


def _fmt_uptime(secs):
    if secs is None:
        return None
    secs = int(secs)
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    mi = rem // 60
    if d:
        return "%dd %dh" % (d, h)
    if h:
        return "%dh %dm" % (h, mi)
    return "%dm" % mi


def _draw_bottom(draw, m, top=402, bottom=472):
    """Bottom strip ~18%: left = disks/net/temps/uptime, right = top-5 procs."""
    _frame(draw, 8, top, W - 8, bottom)
    f12 = _font(12)
    lh = 13
    y = top + 5

    # Left column.
    lx = 16
    lines = []
    for d in (m.get("disk") or [])[:2]:
        lines.append("%s %s/%sG %s" % (d["mount"], d["used_gb"], d["total_gb"],
                                       _fmt_pct(d.get("pct"))))
    net = m.get("net")
    if net and net.get("iface"):
        rx = net.get("rx_kbs")
        tx = net.get("tx_kbs")
        rx_s = "n/a" if rx is None else "%.0f" % rx
        tx_s = "n/a" if tx is None else "%.0f" % tx
        lines.append("net %s dn %s up %s KB/s" % (net["iface"], rx_s, tx_s))
    else:
        lines.append("net n/a")
    temps = []
    for i, g in enumerate(m.get("gpus") or []):
        if g and g.get("temp_c") is not None:
            temps.append("g%d %.0f" % (i, g["temp_c"]))
    if temps:
        lines.append(" ".join(temps))
    up = _fmt_uptime(m.get("uptime_s"))
    if up:
        lines.append("up " + up)
    for i, line in enumerate(lines[:5]):
        draw.text((lx, y + i * lh), line[:46], font=f12, fill=BLACK)

    # Right column: top-5 processes by CPU (omitted gracefully if absent).
    rx0 = W // 2 + 4
    procs = m.get("processes")
    if procs:
        for i, p in enumerate(procs[:5]):
            draw.text((rx0, y + i * lh),
                      "%5.1f%% %s" % (p["cpu_pct"], p["name"]),
                      font=f12, fill=BLACK)


def _draw_nonce(draw, nonce, ts):
    """Fixed top-right freshness block: white bg, black text, drawn last."""
    x0, y0, x1, y1 = W - 208, 8, W - 8, 68
    draw.rectangle([x0, y0, x1, y1], fill=WHITE, outline=BLACK, width=2)
    n = str(nonce)
    if len(n) > 22:
        n = n[:22]
    draw.text((x0 + 8, y0 + 5), n, font=_font(14, bold=True), fill=BLACK)
    hhmm = time.strftime("%H:%M", time.localtime(ts))
    draw.text((x0 + 8, y0 + 26), hhmm, font=_font(28, bold=True), fill=BLACK)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def render(metrics, nonce, ts):
    """Render the full dashboard; returns an RGB PIL Image (800x480).

    Deterministic: same (metrics, nonce, ts) -> identical image.
    """
    m = metrics or {}
    img = Image.new("RGB", (W, H), WHITE)
    draw = ImageDraw.Draw(img)

    _draw_gpu(draw, m)
    _draw_cpu(draw, m)
    _draw_ram(draw, m)
    _draw_bottom(draw, m)
    _draw_nonce(draw, nonce, ts)  # last: always on top for the verifier

    return img