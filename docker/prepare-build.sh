#!/usr/bin/env bash
# Bootstrap for the inkyframe-dev image build (run before `docker compose build`):
#   1. fetch herdr per https://herdr.dev/latest.json (linux-x86_64), sha256-verify
#      against the manifest, place into docker/bin/herdr (gitignored).
#      JSON parsing uses python3 — jq is NOT guaranteed on the host.
#   2. create the host state dirs under /mnt/data/inkyframe (herdr socket dir,
#      metrics drops, ssh keys) with the right ownership.
# Env overrides:
#   HERDR_BIN=/path/to/herdr  use this binary instead of downloading
#   HERDR_FORCE=1             force re-download even if bin/herdr matches
set -euo pipefail
cd "$(dirname "$0")"

LATEST_URL="https://herdr.dev/latest.json"

# prints: <version> <asset-url> <sha256>
parse_latest() {
  python3 -c '
import json, sys
d = json.load(sys.stdin)
a, s = d["assets"], d["sha256"]
print(d["version"], a["linux-x86_64"], s["linux-x86_64"])
'
}

download_herdr() {
  local ver url sha
  read -r ver url sha < <(curl -fsSL -m 30 "$LATEST_URL" | parse_latest)
  echo "herdr: downloading $ver from $url"
  curl -fsSL -m 300 -o bin/herdr.tmp "$url"
  echo "$sha  bin/herdr.tmp" | sha256sum -c - > /dev/null
  echo "herdr: sha256 verified ($sha)"
  mv bin/herdr.tmp bin/herdr
}

mkdir -p bin

if [[ -n "${HERDR_BIN:-}" ]]; then
  [[ -x "$HERDR_BIN" ]] || { echo "error: HERDR_BIN not executable: $HERDR_BIN" >&2; exit 1; }
  cp "$HERDR_BIN" bin/herdr
  echo "herdr: using HERDR_BIN override ($HERDR_BIN)"
elif [[ ! -f bin/herdr || "${HERDR_FORCE:-0}" == "1" ]]; then
  download_herdr
else
  # Existing binary: re-download if it no longer matches the latest manifest
  # (best-effort: offline hosts keep whatever they have)
  if meta=$(curl -fsSL -m 30 "$LATEST_URL" 2>/dev/null); then
    read -r _ver _url sha < <(printf '%s' "$meta" | parse_latest)
    got=$(sha256sum bin/herdr | cut -d " " -f1)
    if [[ "$got" != "$sha" ]]; then
      echo "herdr: bin/herdr is stale (sha $got != latest $sha) — re-downloading"
      download_herdr
    fi
  fi
fi

chmod +x bin/herdr
echo "herdr: bin/herdr ready — sha256=$(sha256sum bin/herdr | cut -d " " -f1)"
./bin/herdr --version 2>/dev/null || true

# Host state dirs (uid 1000 == container dev user == host adam)
STATE=/mnt/data/inkyframe
mkdir -p "$STATE/herdr" "$STATE/metrics" "$STATE/ssh/host-keys"
if [[ "$(id -u)" != "1000" ]]; then
  sudo chown 1000:1000 "$STATE/herdr" "$STATE/metrics" || true
fi
if [[ ! -f "$STATE/ssh/authorized_keys" ]]; then
  touch "$STATE/ssh/authorized_keys"
  [[ "$(id -u)" != "1000" ]] && sudo chown 1000:1000 "$STATE/ssh/authorized_keys"
  chmod 600 "$STATE/ssh/authorized_keys"
fi
echo "state dirs: $STATE/{herdr,metrics,ssh} ready"