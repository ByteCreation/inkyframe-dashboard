#!/usr/bin/env python3
"""Renderer smoke test: fixture metrics -> dithered JPEG, no server needed.

Usage: python3 tools/render-smoke.py [out.jpg]
Writes a representative 800x480 render (hist windows + agents populated) for
eyeball/verifier use; exit 0 on success.
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "dashboard"))
import metrics  # noqa: E402
import render  # noqa: E402
import palette  # noqa: E402

random.seed(7)

m = metrics.empty()
m["cpu_total"] = 42.0
m["cpu_cores"] = [random.uniform(0, 100) for _ in range(16)]
m["cpu_temp"] = 58.3
m["loadavg"] = [1.2, 0.9, 0.8]
m["mem"] = {"used_mb": 9216, "total_mb": 32768, "available_mb": 23552,
            "used_pct": 28.1, "swap_used_mb": 0, "swap_total_mb": 0,
            "swap_pct": None}
m["disk"] = [{"mount": "/", "used_gb": 123.4, "total_gb": 500.0, "pct": 24.7},
             {"mount": "/mnt/data", "used_gb": 1.2, "total_gb": 2000.0,
              "pct": 0.1}]
m["net"] = {"iface": "eth0", "rx_kbs": 128.0, "tx_kbs": 42.0}
m["gpus"] = [
    {"util": 61.0, "mem_used_mb": 5324.0, "mem_total_mb": 24576.0,
     "temp_c": 63.0},
    {"util": 23.0, "mem_used_mb": 1024.0, "mem_total_mb": 24576.0,
     "temp_c": 55.0},
]
m["processes"] = [
    {"pid": 1, "name": "chrome", "cpu_pct": 12.3},
    {"pid": 2, "name": "opencode", "cpu_pct": 8.1},
    {"pid": 3, "name": "herdr", "cpu_pct": 1.2},
]
m["uptime_s"] = 2 * 86400 + 3 * 3600
hist = {"cpu": [], "mem": [], "gpu0_util": [], "gpu0_mem": [],
        "gpu1_util": [], "gpu1_mem": []}
for i in range(20):
    hist["cpu"].append(round(random.uniform(20, 80), 1))
    hist["mem"].append(round(random.uniform(25, 35), 1))
    hist["gpu0_util"].append(round(random.uniform(40, 90), 1))
    hist["gpu0_mem"].append(round(random.uniform(20, 25), 1))
    hist["gpu1_util"].append(round(random.uniform(5, 40), 1))
    hist["gpu1_mem"].append(round(random.uniform(3, 6), 1))
m["hist"] = hist
m["agents"] = [
    {"machine": "batoubot", "group": "Core", "index": 1, "status": "working",
     "summary": "refactoring orchestrator roster"},
    {"machine": "batoubot", "group": "Core", "index": 2, "status": "idle",
     "summary": "waiting for input"},
    {"machine": "downlink-dev", "group": "downlink", "index": 1,
     "status": "working", "summary": "flashing bootloader v3"},
    {"machine": "downlink-dev", "group": "downlink", "index": 2,
     "status": "idle", "summary": ""},
    {"machine": "inkyframe-dev", "group": "~", "index": 1, "status": "working",
     "summary": "dashboard v2 btop renderer"},
    {"machine": "inkyframe-dev", "group": "~", "index": 2, "status": "working",
     "summary": "reviewing serial link fixes with reviewer agent"},
]

mode = os.environ.get("SMOKE_MODE", "normal")
if mode == "empty":
    m["agents"] = None
    m["agents_ts"] = None
elif mode == "stale":
    m["agents_ts"] = time.time() - 300
elif mode == "single":
    m["gpus"] = [m["gpus"][0], None]
elif mode == "cap":
    m["agents"] = m["agents"] * 4   # 24 agents -> cap + "+N more"

img = render.render(m, "abc12345", time.time())
img = palette.dither(img)
out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/opencode/render-smoke.jpg"
quality = int(sys.argv[2]) if len(sys.argv) > 2 else 64
img.save(out, format="JPEG", quality=quality, progressive=False)
print(out, os.path.getsize(out), "bytes @q%d mode=%s" % (quality, mode))