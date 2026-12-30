#!/bin/sh
# inkyframe-ssh sidecar entrypoint: ensure persisted sshd host keys, then run
# sshd in the foreground (master as root; user sessions drop to dev).
#
# Host keys live in the mounted volume (/etc/ssh/host-keys) so fingerprints
# survive container rebuilds. NOTE: generated explicitly per type — `ssh-keygen
# -A -f X` writes to X/etc/ssh/ssh_host_* (verified live on downlink), which is
# NOT the volume layout we want.
set -eu

HOSTKEY_DIR=/etc/ssh/host-keys
mkdir -p "$HOSTKEY_DIR" /run/sshd

if [ ! -f "$HOSTKEY_DIR/ssh_host_ed25519_key" ] || [ ! -f "$HOSTKEY_DIR/ssh_host_rsa_key" ]; then
  echo "sshd-entrypoint: generating host keys into $HOSTKEY_DIR"
  ssh-keygen -q -t ed25519 -N "" -f "$HOSTKEY_DIR/ssh_host_ed25519_key"
  ssh-keygen -q -t rsa -b 3072 -N "" -f "$HOSTKEY_DIR/ssh_host_rsa_key"
fi
chmod 600 "$HOSTKEY_DIR"/ssh_host_*_key
chmod 644 "$HOSTKEY_DIR"/ssh_host_*.pub

echo "sshd-entrypoint: starting sshd (port 2222, key-only)"
# Config sanity check first (fails fast with a clear message on config typos)
/usr/sbin/sshd -t
# Absolute path required: sshd re-execs itself for privilege separation and
# refuses relative/PATH lookups ("sshd re-exec requires execution with an
# absolute path").
exec /usr/sbin/sshd -D