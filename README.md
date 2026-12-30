# inkyframe — btop-style dashboard on a Pimoroni Inky Frame 7.3"

Server-rendered dashboard for the Inky Frame 7.3" (Pico 2 W, 800×480 7-colour
ACeP e-paper), developed autonomously with a webcam feedback loop: a C920 looks
at the display so the dev agent can verify every render without a human.

## Layout
| Path | What |
|---|---|
| `docker/` | inkyframe-dev container (herdr + opencode dev env) + ssh sidecar, mirroring downlink-dev; also hosts the dashboard HTTP service (:8090) |
| `dashboard/` | renderer (P3): host metrics → 800×480 palette-dithered JPEG + nonce block; HTTP `/state.json`, `/latest.jpg` |
| `frame/` | MicroPython thin client for the board (P4): USB serial transport (PING/NEW/GET + hex JPEG handshake with the dashboard service), refresh-on-change + nightly taupe clear; deploys via mpremote over /dev/ttyACM0 |
| `tools/capture.sh` | vision capture with locked camera focus (focus_absolute=40, AF off) |
| `captures/`, `metrics/` | run artifacts (gitignored) |

## Hardware ground truth (verified on the bench 2026-12-30)
- Panel 800×480, 7-colour ACeP + taupe dither; **full-frame refresh 25–40 s, no
  partial mode**; refresh-on-change + nightly taupe-clear against ghosting.
- Pico 2 W / RP2350: 520 KB SRAM, 4 MB flash (2 MB user FS, ~240 KB free),
  8 MB PSRAM dedicated to the display framebuffer (144 KB @ 3 bpp).
- MicroPython (Pimoroni build); USB enumerates as **CDC serial only** → deploy
  via mpremote/Thonny, not USB copy.
- SD slot optional: FAT32/MBR card verified mountable frame-side; internal-flash
  staging is the default path (card used only if present).

## Public repo — secrets rules

The remote (`github.com/ByteCreation/inkyframe-dashboard`) is **public**. Hard rules:

- **Never commit credentials**: board `secrets.py` (WiFi SSID/password), private keys, tokens.
  `ssh/`, `secrets.py`, `*.pem`, `*.key`, `.env*` are gitignored. The push deploy key lives
  **outside** the repo at `/mnt/data/github-keys/inkyframe/`.
- **pre-push secret scan**: `docker/git-hooks/pre-push` greps every pushed tree for
  credential-shaped content (real-valued password/SSID assignments, private-key blocks,
  GitHub token shapes) and refuses the push on a hit. Docs naming these variables are fine;
  only values match. Install per clone: `sh tools/install-hooks.sh`.
- History audited clean 2026-12-30 (no creds ever committed).

## Phase status
- [x] P0 host prep (groups, v4l-utils, camera focus lock, SD card, research)
- [x] P1 container up (inkyframe-dev + inkyframe-ssh, herdr server, device passthrough)
- [x] P2 laptop herdr attach (ssh chain + shared-socket mechanism verified; user TUI test pending)
- [x] P3 renderer v1 (800×480 GPU-first layout, 68KB non-progressive JPEG + nonce)
- [x] P4 frame client first light (waiting-screen proof). 2026-12-30: WiFi dropped
  per owner (board docked via USB); client switched to USB serial transport.
- [ ] P5 vision verifier loop
- [ ] P3b dashboard v2: btop-style TUI + herdr agents panel + 5-min history windows
      (brief: AGENTS.md "Dashboard v2 brief"; host bridge tools/host-agents.sh)
- [ ] P6 docs + tuning