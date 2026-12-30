#!/bin/sh
# Deploy the frame client and boot the board into it.
# Run on the host (adam in dialout) or inside inkyframe-dev (has /dev/ttyACM0
# passthrough + mpremote in /opt/venv).
#
#   mpremote cp  -> dashboard.py onto the board's user FS
#   state.json   -> {"run": "dashboard"} so main.py boots straight into it
#   mpremote reset -> reboot into the app
#
# Escape hatch on the board: hold A+E, press Reset -> stock launcher.
set -eu
PORT=${PORT:-/dev/ttyACM0}
cd "$(dirname "$0")"

mpremote connect "$PORT" cp dashboard.py :dashboard.py
mpremote connect "$PORT" exec "import json; open('/state.json','w').write(json.dumps({'run':'dashboard'}))"
mpremote connect "$PORT" reset
echo "deployed: frame boots into dashboard.py (interval ${UPDATE_INTERVAL:-5} min)"