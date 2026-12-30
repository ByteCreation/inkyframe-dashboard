"""800x480 btop-style dashboard renderer for the Inky Frame 7.3" (v2).

render(metrics, nonce, ts) -> PIL RGB Image, deterministic for a given
(metrics, nonce, ts). ASCII-TUI aesthetic: box-drawing frames, bracketed
section headers, sparkline history (5-min windows), status colours, 7-colour
ACeP palette only. The fixed top-right nonce block is drawn last so the
vision verifier can always read it.

Metrics contract (dashboard/metrics.py sample()): cpu_total, cpu_cores,
cpu_temp, loadavg, mem, disk, net, gpus[2], processes, uptime_s,
hist{cpu,mem,gpu0_util,gpu0_mem,gpu1_util,gpu1_mem}, agents[{machine,group,
index,status,summary}].
"""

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


# herdr agent_status -> dot colour
def _agent_color(status):
    s = (status or "").lower()
    if s in ("working", "busy", "running"):
        return YELLOW
    if s in ("idle", "done", "ready"):
        return GREEN
    if s in ("error", "failed", "stalled"):
        return RED
    return BLUE


def _fmt_pct(v):
    return "n/a" if v is None else "%d%%" % round(v)


def _fmt_gb(mb):
    return "n/a" if mb is None else "%.1fG" % (mb / 1024.0)


def _fmt_uptime(secs):
    if secs is None:
        return None
    secs = int(secs)
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    if d:
        return "%dd %dh" % (d, h)
    if h:
        return "%dh %dm" % (h, m)
    return "%dm" % m


# --------------------------------------------------------------------------
# Primitives
# --------------------------------------------------------------------------

def _box(draw, x0, y0, x1, y1, title):
    """Framed section with a bracketed header knocked out of the top border.

    Width-2 rules: 1px lines break up under ACeP dither (review v2 rec 7).
    """
    draw.rectangle([x0, y0, x1, y1], outline=BLACK, width=2)
    f = _font(12, bold=True)
    t = "[%s]" % title
    tw = draw.textlength(t, font=f)
    draw.rectangle([x0 + 6, y0 - 6, x0 + 8 + tw, y0 + 7], fill=WHITE)
    draw.text((x0 + 7, y0 - 6), t, font=f, fill=BLACK)


def _spark(draw, x, y, w, h, vals, color):
    """btop-style vertical bar sparkline; None values render as 0."""
    vals = list(vals)
    if not vals:
        return
    n = len(vals)
    bw = max(1.0, w / n)
    for i, v in enumerate(vals):
        frac = 0.0 if v is None else max(0.0, min(1.0, v / 100.0))
        bh = h * frac
        draw.rectangle([x + i * bw, y + h - bh, x + (i + 1) * bw - 1, y + h],
                       fill=color)
    draw.rectangle([x, y, x + w, y + h], outline=BLACK, width=2)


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


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------

def _draw_cpu(draw, m):
    # CPU left; CORES right but starting BELOW the nonce block (fixed
    # verifier geometry (592,8)-(792,68) — v2 layout, review pass 1).
    _box(draw, 8, 30, 300, 148, "CPU")
    total = m.get("cpu_total")
    draw.text((16, 40), _fmt_pct(total), font=_font(40, bold=True), fill=BLACK)
    hist = (m.get("hist") or {}).get("cpu") or []
    _spark(draw, 16, 92, 276, 28, hist, _status_color(total))
    draw.text((200, 80), "last 5m", font=_font(12), fill=BLACK)
    la = m.get("loadavg")
    line = "load %.2f %.2f %.2f" % tuple(la[:3]) if la else "load n/a"
    if m.get("cpu_temp") is not None:
        line += " · %.0f°C" % m["cpu_temp"]
    draw.text((16, 126), line, font=_font(12), fill=BLACK)

    _box(draw, 308, 76, 792, 148, "CORES")
    cores = m.get("cpu_cores") or []
    cols = 4
    cw = (792 - 308 - 16) // cols
    for i, pct in enumerate(cores[:cols * 4]):
        cx = 316 + (i % cols) * cw
        cy = 90 + (i // cols) * 14
        draw.text((cx, cy), "%2d" % i, font=_font(12), fill=BLACK)
        _bar(draw, cx + 24, cy + 1, cw - 62, 8,
             None if pct is None else pct / 100.0)
        draw.text((cx + cw - 34, cy), _fmt_pct(pct), font=_font(12), fill=BLACK)


def _draw_mem(draw, m):
    _box(draw, 8, 154, 792, 198, "RAM")
    mem = m.get("mem")
    if not mem:
        draw.text((16, 166), "n/a", font=_font(20, bold=True), fill=BLACK)
        return
    _bar(draw, 16, 164, 380, 20, mem.get("used_pct", 0) / 100.0)
    txt = "%s/%s (%s)" % (_fmt_gb(mem.get("used_mb")), _fmt_gb(mem.get("total_mb")),
                          _fmt_pct(mem.get("used_pct")))
    draw.text((404, 166), txt, font=_font(14), fill=BLACK)
    hist = (m.get("hist") or {}).get("mem") or []
    _spark(draw, 560, 158, 224, 32, hist, _status_color(mem.get("used_pct")))


def _draw_gpu(draw, m, idx, x0):
    x1 = x0 + 388
    g = (m.get("gpus") or [None, None])[idx]
    _box(draw, x0, 204, x1, 302, "GPU %d" % idx)
    if g is None:
        draw.text((x0 + 12, 240), "n/a", font=_font(28, bold=True), fill=BLACK)
        return
    util = g.get("util")
    draw.text((x0 + 12, 218), _fmt_pct(util), font=_font(28, bold=True), fill=BLACK)
    temp = g.get("temp_c")
    if temp is not None:
        t_s = "%.0f°C" % temp
        tw = draw.textlength(t_s, font=_font(14))
        draw.text((x1 - 12 - tw, 222), t_s, font=_font(14), fill=BLACK)
    hist_u = (m.get("hist") or {}).get("gpu%d_util" % idx) or []
    _spark(draw, x0 + 110, 220, 150, 28, hist_u, _status_color(util))
    mu, mt = g.get("mem_used_mb"), g.get("mem_total_mb")
    frac = round(100.0 * mu / mt, 1) / 100.0 if mu and mt else None
    _bar(draw, x0 + 12, 256, 200, 14, frac, color=BLUE)
    draw.text((x0 + 12, 274), "VRAM %s/%s %s" % (_fmt_gb(mu), _fmt_gb(mt),
              _fmt_pct(frac * 100 if frac is not None else None)),
              font=_font(12), fill=BLACK)
    hist_m = (m.get("hist") or {}).get("gpu%d_mem" % idx) or []
    _spark(draw, x0 + 220, 252, 150, 20, hist_m, _status_color(
        frac * 100 if frac is not None else None))


def _draw_agents(draw, m):
    _box(draw, 8, 308, 792, 414, "AGENTS")
    agents = m.get("agents")
    if agents is None:
        draw.text((16, 322), "agents: n/a (host bridge not writing agents.json)",
                  font=_font(12), fill=BLACK)
        return
    if not agents:
        # empty list = bridge alive with zero agents (review F3), not "missing"
        draw.text((16, 322), "agents: none reported (bridge alive)",
                  font=_font(12), fill=BLACK)
        return
    # stale bridge -> don't show dead agents as active (review v2-2)
    ts = m.get("agents_ts")
    if ts is not None and time.time() - ts > 120.0:
        draw.text((16, 322), "agents: n/a (bridge stale)", font=_font(12),
                  fill=BLACK)
        return
    y = 318
    cap = 6                      # box fits six rows at 14px pitch
    for a in agents[:cap]:
        color = _agent_color(a.get("status"))
        draw.ellipse([16, y + 3, 24, y + 11], fill=color, outline=BLACK)
        head = "%s·%s·%s %s" % (a.get("machine", "?"), a.get("group", ""),
                                a.get("index", "?"), a.get("status", "?"))
        draw.text((32, y), head, font=_font(12, bold=True), fill=BLACK)
        summ = a.get("summary") or ""
        if summ:
            # summary on the same line, after the head, clipped to the box
            hx = 32 + draw.textlength(head, font=_font(12, bold=True)) + 8
            avail = 784 - hx
            while summ and draw.textlength("— " + summ, font=_font(12)) > avail:
                summ = summ[:-1]
            draw.text((hx, y), "— " + summ, font=_font(12), fill=BLACK)
        y += 14
    if len(agents) > cap:
        more = "+%d more" % (len(agents) - cap)
        tw = draw.textlength(more, font=_font(12))
        # y-2, not y+2: y+2 ink crosses the box bottom border (review F1)
        draw.text((784 - tw, y - 2), more, font=_font(12), fill=BLACK)


def _draw_sys(draw, m):
    _box(draw, 8, 420, 792, 474, "SYS")
    f = _font(12)
    # pitch 12 from y=426: last ink ~471 clears the 473 box border (F1)
    y = 426
    lx = 16
    for d in (m.get("disk") or [])[:2]:
        _bar(draw, lx, y + 2, 120, 8, (d.get("pct") or 0) / 100.0)
        draw.text((lx + 126, y), "%s %s/%sG %s" % (d["mount"], d["used_gb"],
                  d["total_gb"], _fmt_pct(d.get("pct"))), font=f, fill=BLACK)
        y += 12
    net = m.get("net")
    if net and net.get("iface"):
        draw.text((lx, y), "net %s dn %s up %s KB/s" % (net["iface"],
                  net.get("rx_kbs"), net.get("tx_kbs")), font=f, fill=BLACK)
    else:
        draw.text((lx, y), "net n/a", font=f, fill=BLACK)
    up = _fmt_uptime(m.get("uptime_s"))
    if up:
        draw.text((lx, y + 12), "up " + up, font=f, fill=BLACK)
    rx0 = 420
    for i, p in enumerate((m.get("processes") or [])[:3]):
        draw.text((rx0, 426 + i * 13), "%5.1f%% %s" % (p["cpu_pct"], p["name"]),
                  font=f, fill=BLACK)


def _draw_nonce(draw, nonce, ts):
    """Fixed top-right freshness block: white bg, black text, drawn LAST.

    Geometry is pinned by the vision verifier contract: tools/verify.py
    NONCE_RECT=(592,8,792,68) / TIME_RECT=(592,34,792,66) mirror these
    coordinates; do not move, and keep no load-bearing content under the
    block (review v2-1).
    """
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
    draw.rectangle([2, 2, W - 2, H - 2], outline=BLACK, width=2)
    draw.text((10, 8), "inkyframe · batoubot", font=_font(14, bold=True),
              fill=BLACK)

    _draw_cpu(draw, m)
    _draw_mem(draw, m)
    _draw_gpu(draw, m, 0, 8)
    _draw_gpu(draw, m, 1, 404)
    _draw_agents(draw, m)
    _draw_sys(draw, m)
    _draw_nonce(draw, nonce, ts)  # last: always on top for the verifier

    return img