# inkyframe-dev — docker setup

Single dev container (herdr server + opencode + dashboard service + in-container
sshd). The original downlink-style sshd sidecar was removed 2026-12-30: it
stranded `ssh inkyframe-dev` users in an alpine shell with no opencode, and the
owner directive is that dev happens in this container. See `../README.md` and
`../AGENTS.md` for the project itself.

## One-time host prep
1. `./prepare-build.sh` — fetches the herdr bootstrap binary into `bin/`
   (gitignored, sha256-verified) and creates `/mnt/data/inkyframe/{herdr,metrics,ssh/host-keys}`.
2. Laptop public key → `ssh/authorized_keys` (chmod 600, uid 1000). The file bind
   mount is **inode-pinned**: edit in place only, never replace/sed -i the file.
3. `docker compose up -d --build`

## Laptop attach
`~/.ssh/config`:
```
Host inkyframe-dev
  HostName 192.168.0.23
  Port 2225
  User dev
  IdentityFile <the laptop batoubot key>
```
`ssh inkyframe-dev` = dev shell in the main container; `herdr --remote inkyframe-dev`
(client >= 0.9.5) attaches to the container's herdr server over the same path.
(If a stale known_hosts entry from the removed sidecar exists: `ssh-keygen -R "[192.168.0.23]:2225"`.)

## Ports / devices
| Resource | Value |
|---|---|
| Dashboard HTTP | 192.168.0.23:8090 (Inky Frame thin client fetches here) |
| ssh (in-container) | 192.168.0.23:2225 → 2222 (dev shell + herdr remote attach) |
| Frame serial | /dev/ttyACM0 passthrough (mpremote flashing) |
| Webcam | /dev/video0 passthrough (C920 vision loop) |
| Host metrics | /proc + /sys read-only mounts; metrics/ for GPU JSON drops |

## Rebuild from zero

1. **Host:** docker + free ports 8090/2225; deploy key (write access) at
   `/mnt/data/github-keys/inkyframe/`; laptop pubkey in `ssh/authorized_keys`;
   host user in `dialout`+`video` groups (host-side serial/camera tools).
2. `git clone git@github.com:ByteCreation/inkyframe-dashboard.git /mnt/data/inkyframe`
   (or reuse an existing clone at that path).
3. `sh docker/prepare-build.sh` (herdr bootstrap + host state dirs) and
   `sh tools/install-hooks.sh` (pre-push secret scan).
4. `cd docker && docker compose up -d --build` — main container only (sshd inside).
5. **Board:** Pimoroni MicroPython firmware preflashed; put `WIFI_SSID`/`WIFI_PASSWORD`
   in the board's `/secrets.py`; `sh frame/deploy.sh` while the board is awake; SD card
   optional (FAT32/MBR, mounted at `/sd` if present).
6. **Camera:** C920 on `/dev/video0` aimed at the panel; `tools/capture.sh` re-applies the
   focus lock (`focus_absolute=40`, AF off) on every capture.
7. **Verify:** `curl :8090/health`; then the capture loop in `../AGENTS.md`.

## Secrets (public remote)

`ssh/`, `secrets.py`, `*.pem`, `*.key`, `.env*` are gitignored; `docker/git-hooks/pre-push`
scans pushed trees and blocks credential-shaped content (install: `sh tools/install-hooks.sh`).
Rules + audit note: `../README.md` § "Public repo — secrets rules".

## GitHub
Live: **github.com/ByteCreation/inkyframe-dashboard** (public). Push auth = deploy key
at `/mnt/data/github-keys/inkyframe/` (write access, added by owner 2026-12-30; first
push `4c290ee`). Repo-local `core.sshCommand` points at that key. The pre-push hook
(§ Secrets) guards every push.