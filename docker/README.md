# inkyframe-dev — docker setup

Mirrors the downlink-dev pattern: main dev container (herdr server + opencode +
dashboard service) + sshd sidecar sharing the herdr socket dir. See `../README.md`
for the project itself.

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
then `herdr --remote inkyframe-dev` (client >= 0.9.5).

## Ports / devices
| Resource | Value |
|---|---|
| Dashboard HTTP | 192.168.0.23:8090 (Inky Frame thin client fetches here) |
| ssh sidecar | 192.168.0.23:2225 → 2222 (herdr remote attach) |
| Frame serial | /dev/ttyACM0 passthrough (mpremote flashing) |
| Webcam | /dev/video0 passthrough (C920 vision loop) |
| Host metrics | /proc + /sys read-only mounts; metrics/ for GPU JSON drops |

## Secrets (public remote)

`ssh/`, `secrets.py`, `*.pem`, `*.key`, `.env*` are gitignored; `docker/git-hooks/pre-push`
scans pushed trees and blocks credential-shaped content (install: `sh tools/install-hooks.sh`).
Rules + audit note: `../README.md` § "Public repo — secrets rules".

## GitHub
Live: **github.com/ByteCreation/inkyframe-dashboard** (public). Push auth = deploy key
at `/mnt/data/github-keys/inkyframe/` (write access, added by owner 2026-12-30; first
push `4c290ee`). Repo-local `core.sshCommand` points at that key. The pre-push hook
(§ Secrets) guards every push.