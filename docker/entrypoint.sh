#!/bin/sh
# inkyframe-dev main container entrypoint: guarded herdr server start +
# dashboard service supervisor.
#
# Mirrors the downlink-dev entrypoint (host systemd-unit semantics): this
# herdr build exits 1 when a server is already running, so guard on the
# LISTENING unix socket instead — a stale socket file after a crash has no
# listener, so the guard correctly starts a fresh server. (`herdr status
# server` is NOT a usable guard: it exits 0 for stopped sessions too.)
#
# Crash semantics: herdr dies -> this process exits -> container restarts
# (restart: unless-stopped) -> stale socket removed -> server restarts.
set -eu

HERDR_DIR="${HERDR_DIR:-$HOME/.config/herdr}"
SOCK="$HERDR_DIR/herdr.sock"

mkdir -p "$HERDR_DIR"

# First-run config seed (mirrors the host config: skip onboarding, headless grid)
if [ ! -f "$HERDR_DIR/config.toml" ]; then
  cat > "$HERDR_DIR/config.toml" <<'EOF'
onboarding = false

[ui.toast]
delivery = "terminal"

[server]
headless_cols = 200
headless_rows = 50
EOF
  echo "entrypoint: seeded $HERDR_DIR/config.toml"
fi

# Dashboard service (P3): supervised loop while the file exists, so the
# container boots fine before the renderer lands and picks it up on restart.
if [ -f /workspace/inkyframe/dashboard/server.py ]; then
  (
    while true; do
      python3 /workspace/inkyframe/dashboard/server.py || echo "entrypoint: dashboard exited, retrying in 5s"
      sleep 5
    done
  ) &
fi

# sshd (in-container, key-only, port 2222): laptop `ssh inkyframe-dev` lands
# directly in this dev shell (the old alpine sidecar stranded users without
# opencode; owner directive 2026-12-30: dev happens here). Runs as dev on an
# unprivileged port; host keys + authorized_keys come from host mounts.
HK=/etc/ssh/host-keys
mkdir -p "$HK"
if [ ! -f "$HK/ssh_host_ed25519_key" ]; then
  echo "entrypoint: generating sshd host keys into $HK"
  ssh-keygen -q -t ed25519 -N "" -f "$HK/ssh_host_ed25519_key"
  ssh-keygen -q -t rsa -b 3072 -N "" -f "$HK/ssh_host_rsa_key"
fi
if [ -s /home/dev/.ssh/authorized_keys ]; then
  echo "entrypoint: starting sshd (port 2222, key-only)"
  /usr/sbin/sshd || echo "entrypoint: sshd failed to start"
else
  echo "entrypoint: no authorized_keys — sshd not started"
fi

# Guard: never start a second server against a live socket
if ss -xl 2>/dev/null | grep -qF "$SOCK"; then
  echo "entrypoint: herdr server already listening on $SOCK — keeping container alive"
  exec sleep infinity
fi

# Stale socket files from a crashed/previous instance have no listener — safe
# to remove. BOTH sockets: herdr trips "already running" and exit-1s on a
# leftover client socket in the mounted state dir (crash-loop observed
# 2026-12-30 after container recreation over a dirty mount).
rm -f "$SOCK" "$HERDR_DIR/herdr-client.sock"

echo "entrypoint: starting herdr server (socket $SOCK)"
exec herdr server