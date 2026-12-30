#!/usr/bin/env python3
"""P5 vision verifier — camera capture vs dashboard ground truth.

Compares what the C920 sees on the Inky Frame panel against the exact bytes
the frame fetches (GET SERVER/latest.jpg). Two scores:

  content  — NCC of blurred grayscale over the whole panel crop. High when
             the panel shows the same layout/content as the server.
  nonce    — NCC over the fixed top-right nonce block (render.py draws it at
             (592,8)-(792,68): 8-hex nonce + HH:MM, white bg, black text).
             The block is the freshness token: if the panel is stale (older
             render) or showing the waiting screen, the nonce region diverges.

Verdict PASS requires both >= thresholds (defaults 0.90 / 0.80, tunable).

Calibration: tools/panel-crop.json holds the panel active-area rect in
1920x1080 capture coordinates (measured from captures/live-dashboard-8.png
with a 25px grid; aspect 956x570 ~= 800/480 confirms). Recalibrate if the
camera or panel moves; the rect is axis-aligned and ignores the ~0.3deg
panel tilt (absorbed by the resize).

Usage:
  python3 tools/verify.py                      # capture now + verify
  python3 tools/verify.py --capture p.png     # verify an existing capture
  python3 tools/verify.py --server http://192.168.0.23:8090
  python3 tools/verify.py --save-diff out.png # side-by-side + diff for eyeballing

Exit: 0 PASS, 1 FAIL, 2 error.
"""
import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CROP_DEFAULT = os.path.join(HERE, "panel-crop.json")
# the verifier runs INSIDE the container; 192.168.0.23 is the host LAN alias
# the board uses. Same service, container-local address (review P1-C).
SERVER_DEFAULT = "http://127.0.0.1:8090"
PANEL_W, PANEL_H = 800, 480
# nonce block, mirrors dashboard/render.py _draw_nonce()
NONCE_RECT = (592, 8, 792, 68)
TIME_RECT = (592, 34, 792, 66)


def load_crop(path):
    with open(path) as f:
        c = json.load(f)
    return (c["left"], c["top"], c["right"], c["bottom"])


def panel_crop(cap_path, crop_rect):
    im = Image.open(cap_path).convert("RGB")
    return im.crop(crop_rect).resize((PANEL_W, PANEL_H), Image.LANCZOS)


def fetch_truth(server):
    with urllib.request.urlopen(server + "/latest.jpg", timeout=10) as r:
        buf = r.read()
    return Image.open(io.BytesIO(buf)).convert("RGB")


def _gray(im):
    return np.asarray(im.convert("L"), dtype=np.float64)


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    da = np.sqrt((a * a).sum())
    db = np.sqrt((b * b).sum())
    if da == 0 or db == 0:
        return 0.0
    return float((a * b).sum() / (da * db))


def scores(cam_img, truth_img):
    cam_g = cam_img.filter(ImageFilter.GaussianBlur(2))
    truth_g = truth_img.filter(ImageFilter.GaussianBlur(2))
    content = _ncc(_gray(cam_g), _gray(truth_g))

    cam_n = cam_img.crop(NONCE_RECT)
    truth_n = truth_img.crop(NONCE_RECT)
    # binarized (ink vs paper) so e-paper gamma/color shift doesn't dominate
    cam_nb = np.asarray(cam_n.convert("L")) < 128
    truth_nb = np.asarray(truth_n.convert("L")) < 128
    nonce = _ncc(cam_nb.astype(np.float64), truth_nb.astype(np.float64))

    cam_t = np.asarray(cam_img.crop(TIME_RECT).convert("L")) < 128
    truth_t = np.asarray(truth_img.crop(TIME_RECT).convert("L")) < 128
    clock = _ncc(cam_t.astype(np.float64), truth_t.astype(np.float64))

    mae = float(np.abs(_gray(cam_g) - _gray(truth_g)).mean())
    return {"content_ncc": round(content, 4), "nonce_ncc": round(nonce, 4),
            "clock_ncc": round(clock, 4), "grayscale_mae": round(mae, 2)}


def save_diff(cam_img, truth_img, sc, path):
    w, h = PANEL_W, PANEL_H
    out = Image.new("RGB", (w * 3 + 20, h + 30), (30, 30, 30))
    out.paste(cam_img, (0, 30))
    out.paste(truth_img, (w + 10, 30))
    # abs diff, amplified
    d = np.abs(_gray(cam_img) - _gray(truth_img))
    amp = np.clip(d * 4, 0, 255).astype(np.uint8)
    out.paste(Image.fromarray(amp, "L").convert("RGB"), (w * 2 + 20, 30))
    dr = ImageDraw.Draw(out)
    dr.text((4, 6), "CAM | TRUTH | DIFF   content=%.3f nonce=%.3f clock=%.3f mae=%.1f"
            % (sc["content_ncc"], sc["nonce_ncc"], sc["clock_ncc"],
               sc["grayscale_mae"]), fill=(255, 255, 0))
    out.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--capture", help="existing capture PNG (default: run capture.sh)")
    ap.add_argument("--crop", default=CROP_DEFAULT)
    ap.add_argument("--server", default=SERVER_DEFAULT)
    ap.add_argument("--content-min", type=float, default=0.90)
    ap.add_argument("--nonce-min", type=float, default=0.80)
    ap.add_argument("--save-diff")
    args = ap.parse_args()

    if args.capture:
        cap = args.capture
    else:
        cap_dir = os.path.join(ROOT, "captures")
        if not os.access(cap_dir, os.W_OK):   # captures/ is root-owned on the
            cap_dir = os.path.join(tempfile.gettempdir(),   # bench; fall back
                                   "inkyframe-captures")    # (review P1-D)
        os.makedirs(cap_dir, exist_ok=True)
        out = os.path.join(cap_dir,
                           "cam-verify-%s.png" % __import__("time").strftime("%Y%m%d-%H%M%S"))
        r = subprocess.run(["sh", os.path.join(HERE, "capture.sh"), out],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            print("capture.sh failed:", r.stderr[-400:], file=sys.stderr)
            return 2
        cap = r.stdout.strip().splitlines()[-1]

    cam = panel_crop(cap, load_crop(args.crop))
    truth = fetch_truth(args.server)
    sc = scores(cam, truth)
    ok = sc["content_ncc"] >= args.content_min and sc["nonce_ncc"] >= args.nonce_min
    matched = "latest"
    if not ok:
        # nonce race (review P1-B): the panel can legitimately show the
        # previous render for ~100s of every 300s cycle — re-diff against
        # /latest-prev.jpg before calling FAIL.
        try:
            with urllib.request.urlopen(args.server + "/latest-prev.jpg",
                                        timeout=10) as r:
                prev = Image.open(io.BytesIO(r.read())).convert("RGB")
        except Exception:
            prev = None
        if prev is not None:
            sc2 = scores(cam, prev)
            if sc2["content_ncc"] >= args.content_min and \
                    sc2["nonce_ncc"] >= args.nonce_min:
                ok, matched, sc = True, "prev", sc2
    if args.save_diff:
        save_diff(cam, truth, sc, args.save_diff)
    print(json.dumps({"capture": cap, "server": args.server, "matched": matched,
                      "pass": ok, **sc}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())