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

# Guard: never start a second server against a live socket
if ss -xl 2>/dev/null | grep -qF "$SOCK"; then
  echo "entrypoint: herdr server already listening on $SOCK — keeping container alive"
  exec sleep infinity
fi

# Stale socket file from a crashed server has no listener — safe to remove
rm -f "$SOCK"

echo "entrypoint: starting herdr server (socket $SOCK)"
exec herdr server