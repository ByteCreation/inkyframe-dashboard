#!/bin/sh
# inkyframe vision capture — grab an oriented frame from the C920 pointed at the
# Inky Frame 7.3" display.
#
# Focus lock (measured 2026-12-30): C920 focus_absolute=40, autofocus OFF.
# Chosen via a Laplacian-variance sharpness sweep over focus_absolute 0..250
# (peak 488 at F=40 vs 244 at 45, 140 at 35 — very sensitive lens, close-range).
# V4L2 controls reset on camera unplug/reboot, so they are RE-APPLIED on every
# capture. Note the two-call order: focus_absolute is rejected while
# focus_automatic_continuous=1 (single combined batch fails with EACCES).
#
# Usage: capture.sh [outfile]   (default: captures/cam-<timestamp>.png)
# Needs video-group access to /dev/video0 (sudo until group membership applies).
set -eu

FOCUS=${FOCUS:-40}
OUT=${1:-/mnt/data/inkyframe/captures/cam-$(date +%Y%m%d-%H%M%S).png}
mkdir -p "$(dirname "$OUT")"

v4l2-ctl -d /dev/video0 -c focus_automatic_continuous=0 2>/dev/null || true
v4l2-ctl -d /dev/video0 -c focus_absolute="$FOCUS" 2>/dev/null || true

# let auto-exposure settle, then grab one oriented frame (scene captures 180° flipped)
ffmpeg -f v4l2 -video_size 1920x1080 -i /dev/video0 -t 1.2 -f null - 2>/dev/null
ffmpeg -f v4l2 -video_size 1920x1080 -i /dev/video0 -frames:v 1 -vf vflip,hflip -y "$OUT" 2>/dev/null

echo "$OUT"