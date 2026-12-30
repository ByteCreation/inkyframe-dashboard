"""ACeP palette + Floyd-Steinberg dithering for the Inky Frame 7.3".

The panel supports 7 colours (plus an unused taupe dither colour). Colours
below are sensible approximations of the ACeP primaries — tune freely.
"""

from PIL import Image

# --------------------------------------------------------------------------
# TUNABLE: ACeP 7-colour palette as RGB tuples (approximations, measured on
# the bench panel 2026-12-30; adjust if the renders look off).
# --------------------------------------------------------------------------
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
RED = (196, 48, 52)
GREEN = (24, 156, 57)
BLUE = (25, 63, 143)
YELLOW = (255, 220, 0)
ORANGE = (242, 116, 40)

# Full palette used for dithering (taupe deliberately excluded).
PALETTE = [BLACK, WHITE, RED, GREEN, BLUE, YELLOW, ORANGE]


def _nearest(r, g, b, pal):
    """Index of the palette entry closest (squared RGB distance) to (r,g,b)."""
    best_i = 0
    best_d = None
    for i, (pr, pg, pb) in enumerate(pal):
        dr = r - pr
        dg = g - pg
        db = b - pb
        d = dr * dr + dg * dg + db * db
        if best_d is None or d < best_d:
            best_d = d
            best_i = i
    return best_i


def dither(img, palette=None):
    """Floyd-Steinberg error diffusion of *img* onto the ACeP palette.

    Returns a new RGB PIL image whose pixels are palette colours, ready for
    JPEG encoding. Pure-Python scanline loop (384k px, ~1-2 s) — cheap enough
    for a 5-minute render cadence.
    """
    pal = [tuple(c) for c in (palette or PALETTE)]
    src_im = img.convert("RGB")
    w, h = src_im.size
    src = src_im.load()
    out = Image.new("RGB", (w, h))
    dst = out.load()

    # Error buffers: err_cur accumulates diffusion landing on the current
    # scanline; err_next collects error destined for the following line.
    err_cur = [[0.0, 0.0, 0.0] for _ in range(w)]
    err_next = [[0.0, 0.0, 0.0] for _ in range(w)]

    for y in range(h):
        for x in range(w):
            r0, g0, b0 = src[x, y]
            e = err_cur[x]
            r = r0 + e[0]
            g = g0 + e[1]
            b = b0 + e[2]
            if r < 0.0:
                r = 0.0
            elif r > 255.0:
                r = 255.0
            if g < 0.0:
                g = 0.0
            elif g > 255.0:
                g = 255.0
            if b < 0.0:
                b = 0.0
            elif b > 255.0:
                b = 255.0

            pr, pg, pb = pal[_nearest(r, g, b, pal)]
            dst[x, y] = (pr, pg, pb)

            er = r - pr
            eg = g - pg
            eb = b - pb
            if er == 0.0 and eg == 0.0 and eb == 0.0:
                continue

            # Floyd-Steinberg kernel: 7/16 right, 3/16 down-left, 5/16 down,
            # 1/16 down-right.
            if x + 1 < w:
                t = err_cur[x + 1]
                t[0] += er * 0.4375
                t[1] += eg * 0.4375
                t[2] += eb * 0.4375
            if x - 1 >= 0:
                t = err_next[x - 1]
                t[0] += er * 0.1875
                t[1] += eg * 0.1875
                t[2] += eb * 0.1875
            t = err_next[x]
            t[0] += er * 0.3125
            t[1] += eg * 0.3125
            t[2] += eb * 0.3125
            if x + 1 < w:
                t = err_next[x + 1]
                t[0] += er * 0.0625
                t[1] += eg * 0.0625
                t[2] += eb * 0.0625

        err_cur, err_next = err_next, err_cur
        for row in err_next:
            row[0] = row[1] = row[2] = 0.0

    return out