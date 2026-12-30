#!/bin/sh
# Deploy the frame client and boot the board into it.
# Run inside inkyframe-dev (has USB passthrough + mpremote in /opt/venv).
#
#   mpremote cp  -> dashboard.py onto the board's user FS
#   state.json   -> {"run": "dashboard"} so main.py boots straight into it
#   mpremote reset -> reboot into the app
#
# Escape hatch on the board: hold A+E, press Reset -> stock launcher.
#
# Port auto-detect: the Pico CDC re-enumerates with a new ttyACM minor on
# every replug, so probe candidates (host /dev mount first) and pick the
# first that actually opens. PORT=<path> overrides.
set -eu
PORT=${PORT:-}
if [ -z "$PORT" ]; then
  for p in /host/dev/ttyACM0 /host/dev/ttyACM1 /host/dev/ttyACM2 /host/dev/ttyACM3 \
           /dev/ttyACM0 /dev/ttyACM1 /dev/ttyACM2 /dev/ttyACM3; do
    if python3 -c "import os,sys; fd=os.open(sys.argv[1], os.O_RDWR|os.O_NOCTTY); os.close(fd)" "$p" 2>/dev/null; then
      PORT=$p
      break
    fi
  done
fi
[ -n "$PORT" ] || { echo "deploy: no openable ttyACM port found" >&2; exit 1; }
echo "deploy: using $PORT"
cd "$(dirname "$0")"

mpremote connect "$PORT" cp dashboard.py :dashboard.py
mpremote connect "$PORT" exec "import json; open('/state.json','w').write(json.dumps({'run':'dashboard'}))"
mpremote connect "$PORT" reset
echo "deployed: frame boots into dashboard.py over USB serial (interval 1 min)"