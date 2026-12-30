#!/bin/sh
# Host-side herdr agents bridge for the inkyframe dashboard (v2 brief).
#
# The container-local herdr server only sees its own agents; the owner's
# global view (machine · group · index) lives on the host. This bridge runs
# on the batoubot host and drops agents.json into the shared metrics dir,
# same pattern as tools/host-metrics.sh (GPU sidecars).
#
# Scheduling (review v2-3): run as a long loop (nohup, as below) OR install a
# host cron/systemd timer with AGENTS_INTERVAL >= the loop period; the
# renderer treats data older than 120s as stale and shows "bridge stale".
#
#   nohup sh tools/host-agents.sh >/dev/null 2>&1 &
#
# Output schema (consumed by dashboard/metrics.py read_agents; documented in
# AGENTS.md): {"ts": epoch, "agents": [{machine, group, index, status,
# summary}]} — written atomically (temp + os.replace).
#
# Machine fan-out: labels from `herdr machine list`, each probed with a 5s
# connect timeout so a dead remote cannot block the loop (review v2-3).
set -eu
OUT=${AGENTS_OUT:-}
INTERVAL=${AGENTS_INTERVAL:-30}
while true; do
  # || echo: a transient python failure must not kill the daemon loop
  # (set -eu would exit the shell); the panel degrades to "bridge stale".
  python3 - "$OUT" <<'PYEOF' || echo "host-agents: iteration failed" >&2
import json
import os
import re
import socket
import subprocess
import sys
import time

out_arg = sys.argv[1]
local = socket.gethostname().split(".")[0]

# metrics dir as seen from THIS side: container mount (/workspace/...) or
# host path (/mnt/data/...); METRICS_DIR overrides both (review v2-8).
if not out_arg:
    base = os.environ.get("METRICS_DIR")
    if not base:
        base = "/mnt/data/inkyframe/metrics"
        if not os.path.isdir(base):
            base = "/workspace/inkyframe/metrics"
    out = os.path.join(base, "agents.json")
else:
    out = out_arg
os.makedirs(os.path.dirname(out), exist_ok=True)

ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b[()][0-9a-zA-Z]|\x1b\][^\x07]*\x07")


def run(args, timeout=20):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.stdout
    except Exception:
        return ""


def snapshot(label):
    args = ["herdr", "api", "snapshot"]
    if label != local:
        args = ["herdr", "--machine", label, "api", "snapshot"]
    try:
        d = json.loads(run(args, timeout=5 if label != local else 20))
        return d["result"]["snapshot"]
    except Exception:
        return {}


def clean(line):
    """Strip ANSI + control chars; keep printable text (review v2-4)."""
    line = ANSI.sub("", line).replace("\t", " ")
    line = "".join(c for c in line if c.isprintable())
    return line.strip()


def tail_summary(pane_id):
    """Last meaningful terminal line. --source visible: a working agent's
    alt-screen history is not readable (agent_not_idle) and the visible
    screen is exactly "what are they doing now". Skip TUI chrome (status
    bars, keybinding hints, glyph-only spinner/progress lines) by requiring
    >=3 alphanumerics."""
    txt = run(["herdr", "agent", "read", pane_id, "--lines", "60",
               "--source", "visible", "--format", "text"])
    for line in reversed(txt.splitlines()):
        line = clean(line)
        if len(line) < 4:
            continue
        if any(c in line for c in ("esc", "interrupt", "ctrl+", "⬝", "┃",
                                   "╭", "╰", "│", "─")):
            continue
        if sum(c.isalnum() for c in line) < 3:
            continue
        return line[:60]
    return ""


machines = [local]
try:
    ml = json.loads(run(["herdr", "machine", "list", "--format", "json"],
                        timeout=5))
    for m in ml.get("machines") or ml.get("result", {}).get("machines", []) or []:
        label = m.get("label") or m.get("name")
        if label and label not in machines:
            machines.append(label)
except Exception:
    pass

rows = []
for machine in machines:
    snap = snapshot(machine)
    ws_label = {w.get("workspace_id"): w.get("label") or w.get("workspace_id")
                for w in snap.get("workspaces") or []}
    counters = {}
    for a in snap.get("agents") or []:
        ws = a.get("workspace_id") or "?"
        counters[ws] = counters.get(ws, 0) + 1
        rows.append({
            "machine": machine,
            "group": ws_label.get(ws, ws),
            "index": counters[ws],
            "status": a.get("agent_status", "?"),
            "summary": tail_summary(a.get("pane_id", "")),
        })

tmp = out + ".tmp"
with open(tmp, "w") as f:
    json.dump({"ts": time.time(), "agents": rows}, f)
os.replace(tmp, out)   # atomic: reader never sees half-written JSON (v2-2)
PYEOF
  sleep "$INTERVAL"
done