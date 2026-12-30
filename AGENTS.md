# AGENTS.md — inkyframe project (orientation for any agent working here)

You are developing the **inkyframe** project: a server-rendered btop-style dashboard
displayed on a Pimoroni **Inky Frame 7.3"** e-paper panel, verified autonomously through a
webcam pointed at the panel. Full state: `README.md` (phases) + `docker/README.md`.

## Architecture (thin client — panel physics demand it)

- `dashboard/` — renderer + HTTP :8090 (`/state.json` hash-gate, `/latest.jpg`,
  `/health`). 800×480, 7-colour ACeP dithered, non-progressive JPEG ≤80KB, nonce block
  top-right (vision verifier's freshness token). GPU-first layout per owner.
- `frame/dashboard.py` — MicroPython thin client on the board (Pimoroni app contract:
  `update()`/`draw()`/`UPDATE_INTERVAL`=1 min). **USB serial transport** (owner
  directive 2026-12-30: board docked to dev machine, WiFi dropped): handshake
  PING/NEW/GET + hex JPEG with the dashboard service (`dashboard/server.py`
  serial-link threads), refresh-on-change + nightly 03:00 taupe clear. Deploy:
  `sh frame/deploy.sh` (mpremote over /dev/ttyACM0).
- `docker/` — `inkyframe-dev` (this container: herdr server + opencode + dashboard
  service) + `inkyframe-ssh` sidecar (laptop `herdr --remote inkyframe-dev`).
- `tools/capture.sh` — camera capture with **locked focus** (focus_absolute=40, AF off;
  re-applied every capture) and 180° orientation (`vflip,hflip`). `tools/frame-diag.py` —
  board network diagnostic (run in the post-boot awake window). `tools/verify.py` —
  P5 vision verifier: calibrated panel crop (`tools/panel-crop.json`) + ground-truth
  diff (content NCC + nonce/clock block) vs `:8090/latest.jpg`; exit 0 PASS / 1 FAIL.

## Hardware ground truth

- Panel 800×480, 7-colour ACeP + taupe dither; **full-frame refresh 25–40 s, no partial
  mode**; ghosting at frequent refresh → refresh-on-change + nightly taupe-clear.
- Pico 2 W / RP2350: 520KB SRAM, 4MB flash (2MB user FS), 8MB PSRAM = framebuffer only.
- MicroPython (Pimoroni build); USB = **CDC serial only** → deploy via mpremote, not USB copy.
- Board WiFi creds live in the board's `/secrets.py` — **never** in this repo.
  (Moot since the USB-transport switch 2026-12-30; the client no longer uses WiFi.)

## Verification loop (how you see the panel)

1. Change renderer → restart dashboard service (container entrypoint supervises it).
2. Deploy client if frame code changed; reset board.
3. Wait for a refresh cycle (25–40 s panel update; 5 min cadence floor).
4. `sh tools/capture.sh out.png` → read the PNG → compare against `curl :8090/latest.jpg`
   (same bytes the frame shows); nonce block confirms freshness.
5. Iterate. Camera = C920 on /dev/video0, focus locked, whole panel in frame.

## Rules

- **Public repo** (`ByteCreation/inkyframe-dashboard`): never commit secrets — board
  `secrets.py`, WiFi creds, private keys, tokens. `ssh/`, `secrets.py`, `*.pem`, `*.key`,
  `.env*` are gitignored; `docker/git-hooks/pre-push` blocks credential-shaped content
  (install per clone: `sh tools/install-hooks.sh`). Deploy key mounted ro at
  `/run/secrets/inkyframe-keys`.
- Git: commit per coherent change; `git log --oneline` for history. Never commit
  `captures/`, `metrics/`, `herdr/`, `docker/bin/`.
- Committer identity is baked in the image (batoubot-adam).

## Gotchas

- **mpremote stalls while the board sleeps** (5-min cycles; REPL input buffered during
  `time.sleep`). Deploy right after boot/reset, or expect the stall to clear on wake.
- **ttyACM minor flips on every board replug** (Pico CDC takes a new minor). Never pin
  container `devices:` to a fixed ttyACM node — compose mounts host /dev at /host/dev
  with a `c 166:*` cgroup rule; server + deploy.sh probe candidates. Compose changes
  need `docker compose up -d --force-recreate` on the host (opencode sessions survive
  via the mounted state volume).
- Board USB is CDC-only; if the REPL stops answering entirely, the board needs a physical
  power cycle (owner bench task) — no software recovery exists.
- `/opt/venv` is first on PATH and root-owned: install python deps there as root at build.
- ffmpeg `transpose=2` misbehaved (8.0.1); use `vflip,hflip` for the 180° fix.
- Dashboard service auto-starts only when `dashboard/server.py` exists (entrypoint guard).
- First post-boot fetch races DHCP; client waits for a lease (`_ensure_ip`).

## Dashboard v2 brief (owner, 2026-12-30)

The panel dashboard becomes a btop-style ASCII TUI (800×480, 7-colour ACeP) showing:

- **AGENTS**: herdr active agents (machine · group · index, status dot) each with a
  one-line activity summary. Source: **host-side bridge** (`tools/host-agents.sh`,
  host-metrics.sh pattern) writing `agents.json` into the shared metrics dir;
  summaries via the herdr agent-read terminal-tail heuristic (owner decision — no
  helper agent). The container-local herdr server only sees inkyframe-dev agents;
  the bridge is what makes the global view possible.
  Schema: `{"ts": epoch, "agents": [{machine, group, index, status, summary}]}`,
  written atomically (temp + rename). The renderer treats `ts` older than 120 s as
  stale and shows "agents: n/a (bridge stale)" instead of dead agents as active.
- **5-minute windows**: GPU0/GPU1 VRAM + util, CPU activity, RAM usage trended over
  the last 5 min (the refresh cadence) — sparkline/bar history, not just instants.
- **Other btop parts** if space allows: per-core bars, disk, net, top procs, uptime.
- Visual target: ASCII box-drawing, section headers, status colours — beautiful TUI.

## Current state (2026-12-30, latest)

P0–P4 done; **WiFi dropped per owner** (board docked via USB): frame client + dashboard
speak a USB serial handshake (PING/NEW/GET + hex JPEG), pty test green, link self-heals
across replugs/power cycles (review P0-A..D fixed + re-reviewed). **Dashboard v2**
(btop TUI + AGENTS panel + 5-min windows) built and reviewer-approved through ba05327
— code side complete. P5 verifier ready; live-glass run pending.

Blocked on host-side steps (owner): (1) `docker compose up -d --force-recreate` for the
/host/dev serial passthrough; (2) install `tools/host-agents.sh` on batoubot (bridge).
Then pre-deploy checklist: real-board replug EOF test, reboot-with-image restore test,
`sh frame/deploy.sh` + first live verify with `tools/verify.py --save-diff`, then
refresh-cadence tuning on real glass. Code + plan review runs through the reviewer
session over the OpenCode API (IDs in the orchestrator brief).