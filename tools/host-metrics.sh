#!/bin/sh
# Host-side GPU metrics drop for the inkyframe dashboard renderer.
#
# There is no nvidia container toolkit on batoubot, so the container cannot run
# nvidia-smi itself; this helper bridges: it writes gpu0.json / gpu1.json
# ({util, mem_used_mb, mem_total_mb, temp_c}) into the metrics dir every 10s,
# which dashboard/metrics.py picks up. Convert to a systemd user unit in P6.
#
# Usage: nohup sh tools/host-metrics.sh >/dev/null 2>&1 &
set -eu
OUT=/mnt/data/inkyframe/metrics
mkdir -p "$OUT"
while true; do
  nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu \
      --format=csv,noheader,nounits 2>/dev/null | \
    awk -F', ' -v out="$OUT" '{
      i = NR - 1
      printf "{\"util\": %s, \"mem_used_mb\": %s, \"mem_total_mb\": %s, \"temp_c\": %s}\n", \
             $1, $2, $3, $4 > (out "/gpu" i ".json")
    }'
  sleep 10
done