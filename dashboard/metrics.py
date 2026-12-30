"""Stdlib-only system metrics collector (no psutil) for the dashboard.

Reads procfs/sysfs directly. Roots are configurable via env so the service can
run inside a container with the host mounted:

  PROC_ROOT  default /host/proc if that dir exists, else /proc
  SYS_ROOT   default /host/sys  if that dir exists, else /sys
  METRICS_DIR default /workspace/inkyframe/metrics (gpuN.json sidecar files)

All values are best-effort: anything unreadable becomes None and the renderer
shows 'n/a'.
"""

import glob
import json
import os
import shutil
import threading
import time
from collections import deque

# --------------------------------------------------------------------------
# Roots (TUNABLE via env)
# --------------------------------------------------------------------------


def _root(env_name, host_path, fallback):
    v = os.environ.get(env_name)
    if v:
        return v
    return host_path if os.path.isdir(host_path) else fallback


PROC_ROOT = _root("PROC_ROOT", "/host/proc", "/proc")
SYS_ROOT = _root("SYS_ROOT", "/host/sys", "/sys")
METRICS_DIR = os.environ.get("METRICS_DIR", "/workspace/inkyframe/metrics")

# Seconds between the two /proc/stat samples used for CPU%.
SAMPLE_INTERVAL = 1.0
# Cache TTL: sample() re-uses a fresh result instead of re-sampling.
CACHE_TTL = 10.0

_cache = {"ts": 0.0, "data": None}
_lock = threading.Lock()
# Previous-snapshot state for delta-based collectors (net, processes).
_prev_net = None
_prev_procs = None


def _read(path):
    try:
        with open(path, "r") as f:
            return f.read()
    except OSError:
        return None


# --------------------------------------------------------------------------
# CPU
# --------------------------------------------------------------------------


def _cpu_snapshot():
    """Return ((total_ticks, total_idle), [(core_ticks, core_idle), ...]).

    Ticks are (user+nice+system+idle+iowait+irq+softirq+steal) sums as per
    /proc/stat. Missing file -> (None, []).
    """
    text = _read(os.path.join(PROC_ROOT, "stat"))
    if text is None:
        return None, []
    total = None
    cores = []
    for line in text.splitlines():
        if not line.startswith("cpu"):
            break
        parts = line.split()
        label = parts[0]
        vals = [int(v) for v in parts[1:]]
        # Fields: user nice system idle iowait irq softirq steal ...
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        ticks = sum(vals)
        if label == "cpu":
            total = (ticks, idle)
        else:
            cores.append((ticks, idle))
    return total, cores


def _cpu_pct(sample1, sample2):
    """Usage % between two (ticks, idle) snapshot tuples; None if impossible."""
    if sample1 is None or sample2 is None:
        return None
    t1, i1 = sample1
    t2, i2 = sample2
    dt = t2 - t1
    if dt <= 0:
        return None
    return round(100.0 * (dt - (i2 - i1)) / dt, 1)


def _cpu_temps():
    """CPU temperature in °C: zone whose type contains 'cpu'/'x86', else zone0."""
    zones = sorted(glob.glob(os.path.join(SYS_ROOT, "class/thermal/thermal_zone*")))
    fallback = None
    for z in zones:
        ztype = (_read(os.path.join(z, "type")) or "").strip().lower()
        raw = _read(os.path.join(z, "temp"))
        if raw is None:
            continue
        try:
            temp = int(raw.strip()) / 1000.0
        except ValueError:
            continue
        if ("cpu" in ztype) or ("x86" in ztype) or ("pkg" in ztype):
            return round(temp, 1)
        if fallback is None:
            fallback = temp  # first zone in sorted order ~ zone0
    return fallback


def _loadavg():
    text = _read(os.path.join(PROC_ROOT, "loadavg"))
    if text is None:
        return None
    try:
        return [float(x) for x in text.split()[:3]]
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Memory
# --------------------------------------------------------------------------


def _mem():
    text = _read(os.path.join(PROC_ROOT, "meminfo"))
    if text is None:
        return None
    kv = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            try:
                kv[parts[0].rstrip(":")] = int(parts[1])  # kB
            except ValueError:
                pass
    total = kv.get("MemTotal")
    avail = kv.get("MemAvailable")
    if total is None:
        return None
    used = total - (avail if avail is not None else 0)
    out = {
        "total_mb": round(total / 1024.0),
        "used_mb": round(used / 1024.0),
        "available_mb": round((avail or 0) / 1024.0),
        "used_pct": round(100.0 * used / total, 1) if total else None,
    }
    stotal = kv.get("SwapTotal", 0)
    sfree = kv.get("SwapFree", 0)
    if stotal and stotal > 0:
        sused = stotal - sfree
        out["swap_total_mb"] = round(stotal / 1024.0)
        out["swap_used_mb"] = round(sused / 1024.0)
        out["swap_pct"] = round(100.0 * sused / stotal, 1)
    else:
        out["swap_total_mb"] = 0
        out["swap_used_mb"] = 0
        out["swap_pct"] = None
    return out


# --------------------------------------------------------------------------
# Disk
# --------------------------------------------------------------------------

DISK_MOUNTS = ["/", "/mnt/data"]


def _disk():
    out = []
    for mount in DISK_MOUNTS:
        try:
            du = shutil.disk_usage(mount)
        except OSError:
            continue
        total_gb = du.total / 1e9
        used_gb = (du.total - du.free) / 1e9
        out.append({
            "mount": mount,
            "used_gb": round(used_gb, 1),
            "total_gb": round(total_gb, 1),
            "pct": round(100.0 * (du.total - du.free) / du.total, 1) if du.total else None,
        })
    return out


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------


def _net_snapshot():
    """{iface: (rx_bytes, tx_bytes)} from /proc/net/dev, lo excluded."""
    text = _read(os.path.join(PROC_ROOT, "net/dev"))
    if text is None:
        return None
    snap = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        iface, _, rest = line.partition(":")
        iface = iface.strip()
        if iface == "lo":
            continue
        f = rest.split()
        if len(f) < 9:
            continue
        try:
            snap[iface] = (int(f[0]), int(f[8]))  # rx bytes, tx bytes
        except ValueError:
            continue
    return snap


def _net(now, prev):
    """Rates in KB/s for the default interface (first non-lo with nonzero
    delta, else first non-lo). Returns None on the very first sample."""
    snap = _net_snapshot()
    if snap is None:
        return None
    dt = now - prev["ts"] if prev else 0.0
    chosen = None
    nonzero = False
    for iface in snap:  # dict preserves /proc/net/dev order
        if prev and iface in prev["snap"]:
            drx = snap[iface][0] - prev["snap"][iface][0]
            dtx = snap[iface][1] - prev["snap"][iface][1]
            if drx or dtx:
                chosen, nonzero = iface, True
                break
        elif chosen is None:
            chosen = iface
    if chosen is None:
        return None
    if not prev or dt <= 0:
        return {"iface": chosen, "rx_kbs": None, "tx_kbs": None}
    drx = snap[chosen][0] - prev["snap"].get(chosen, (0, 0))[0]
    dtx = snap[chosen][1] - prev["snap"].get(chosen, (0, 0))[1]
    return {
        "iface": chosen,
        "rx_kbs": round(max(0, drx) / 1024.0 / dt, 1),
        "tx_kbs": round(max(0, dtx) / 1024.0 / dt, 1),
    }


# --------------------------------------------------------------------------
# GPU (sidecar JSON written by the host-side GPU poller)
# --------------------------------------------------------------------------


def _gpu(idx):
    """Read METRICS_DIR/gpuN.json -> {util, mem_used_mb, mem_total_mb,
    temp_c} or None if missing/unparseable."""
    path = os.path.join(METRICS_DIR, "gpu%d.json" % idx)
    try:
        with open(path, "r") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    out = {}
    for key in ("util", "mem_used_mb", "mem_total_mb", "temp_c"):
        v = d.get(key)
        out[key] = float(v) if isinstance(v, (int, float)) else None
    return out


# --------------------------------------------------------------------------
# Processes (top by CPU, delta between the two samples)
# --------------------------------------------------------------------------


def _proc_snapshot():
    """{pid: (name, utime+stime ticks)} for all readable processes."""
    snap = {}
    try:
        pids = os.listdir(PROC_ROOT)
    except OSError:
        return snap
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(PROC_ROOT, pid, "stat"), "rb") as f:
                raw = f.read().decode("utf-8", "replace")
            # comm can contain spaces/parens: take the LAST ')' as separator
            lpar = raw.find("(")
            rpar = raw.rfind(")")
            if lpar < 0 or rpar < lpar:
                continue
            name = raw[lpar + 1:rpar]
            fields = raw[rpar + 2:].split()
            # stat fields after comm: state(0) ppid(1) ... utime(11) stime(12)
            ticks = int(fields[11]) + int(fields[12])
            snap[pid] = (name, ticks)
        except (OSError, ValueError, IndexError):
            continue
    return snap


def _procs(now, prev, cpu_delta_ticks, ncpu):
    """Top-5 processes by CPU% since the previous snapshot, or None."""
    snap = _proc_snapshot()
    if prev is None or cpu_delta_ticks is None or cpu_delta_ticks <= 0:
        return None
    rows = []
    for pid, (name, ticks) in snap.items():
        pname, pticks = prev.get(pid, (None, None))
        if pname is None:
            continue
        dt = ticks - pticks
        if dt <= 0:
            continue
        # cpu_delta_ticks is summed over all cores; normalise to per-core
        # percent so one fully-busy thread reads ~100% (btop-style).
        pct = 100.0 * dt / cpu_delta_ticks * ncpu
        if pct > 0.05:
            rows.append((pct, pid, name))
    rows.sort(reverse=True)
    return [
        {"pid": pid, "name": name[:14], "cpu_pct": round(pct, 1)}
        for pct, pid, name in rows[:5]
    ]


# --------------------------------------------------------------------------
# Uptime
# --------------------------------------------------------------------------


def _uptime():
    text = _read(os.path.join(PROC_ROOT, "uptime"))
    if text is None:
        return None
    try:
        return float(text.split()[0])
    except (ValueError, IndexError):
        return None


# --------------------------------------------------------------------------
# History (5-min windows for the v2 btop-style dashboard; dashboard v2 brief)
# --------------------------------------------------------------------------
# Sampler thread @HIST_INTERVAL keeps a 5-min ring so the renderer can show
# trends over the refresh cadence, not just instants.
HIST_INTERVAL = 14.0  # +1s internal double-sample -> 15s period, 20 = 5 min
HIST_LEN = 20

_hist_keys = ("cpu", "mem", "gpu0_util", "gpu0_mem", "gpu1_util", "gpu1_mem")
_hist = {k: deque(maxlen=HIST_LEN) for k in _hist_keys}
_hist_lock = threading.Lock()
_hist_started = False


def _hist_sample_once():
    cpu1 = _cpu_snapshot()
    time.sleep(SAMPLE_INTERVAL)
    cpu2 = _cpu_snapshot()
    cpu_pct = _cpu_pct(cpu1[0] if cpu1 else None, cpu2[0] if cpu2 else None)
    mem = _mem()
    g0, g1 = _gpu(0), _gpu(1)
    with _hist_lock:
        _hist["cpu"].append(cpu_pct)
        _hist["mem"].append(mem["used_pct"] if mem else None)
        _hist["gpu0_util"].append(g0["util"] if g0 else None)
        _hist["gpu0_mem"].append(
            round(100.0 * g0["mem_used_mb"] / g0["mem_total_mb"], 1)
            if g0 and g0.get("mem_total_mb") else None)
        _hist["gpu1_util"].append(g1["util"] if g1 else None)
        _hist["gpu1_mem"].append(
            round(100.0 * g1["mem_used_mb"] / g1["mem_total_mb"], 1)
            if g1 and g1.get("mem_total_mb") else None)


def _hist_loop():
    while True:
        try:
            _hist_sample_once()
        except Exception:
            pass
        time.sleep(HIST_INTERVAL)


def start_history():
    """Idempotent; called by server.py main."""
    global _hist_started
    if _hist_started:
        return
    _hist_started = True
    threading.Thread(target=_hist_loop, daemon=True).start()


def history():
    with _hist_lock:
        return {k: list(v) for k, v in _hist.items()}


# --------------------------------------------------------------------------
# Agents (host-bridge sidecar: METRICS_DIR/agents.json)
# --------------------------------------------------------------------------
# Written on the host by tools/host-agents.sh: [{machine, group, index,
# status, summary}]. Missing file -> None -> renderer shows n/a.


AGENTS_STALE_S = 120.0


def read_agents():
    """(agents_list_or_None, ts_or_None).

    Schema (v2, see AGENTS.md): {"ts": epoch, "agents": [{machine, group,
    index, status, summary}, ...]} — written atomically by tools/host-agents.sh.
    A bare list is accepted (ts=None). Parse errors -> (None, None); the
    renderer treats ts older than AGENTS_STALE_S as "bridge stale".
    """
    path = os.path.join(METRICS_DIR, "agents.json")
    try:
        with open(path, "r") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None, None
    ts = None
    if isinstance(d, dict):
        ts = d.get("ts")
        rows = d.get("agents")
    else:
        rows = d
    if not isinstance(rows, list):
        return None, None
    out = []
    for a in rows:
        if not isinstance(a, dict):
            continue
        out.append({
            "machine": str(a.get("machine", "?"))[:16],
            "group": str(a.get("group", ""))[:12],
            "index": a.get("index"),
            "status": str(a.get("status", "?"))[:10],
            # panel line budget is ~60 chars (review v2-5); render clips too
            "summary": str(a.get("summary", ""))[:64],
        })
    try:
        ts = float(ts) if ts is not None else None
    except (TypeError, ValueError):
        ts = None
    return out, ts


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def empty():
    """All-None metrics dict for the BOOT placeholder render."""
    return {
        "cpu_total": None,
        "cpu_cores": [],
        "cpu_temp": None,
        "loadavg": None,
        "mem": None,
        "disk": [],
        "net": None,
        "gpus": [None, None],
        "processes": None,
        "uptime_s": None,
        "hist": {k: [] for k in _hist_keys},
        "agents": None,
        "agents_ts": None,
    }


def sample():
    """Collect all metrics. Does the ~1 s double-sample for CPU/net/procs at
    most once per CACHE_TTL seconds (cached between calls)."""
    with _lock:
        now = time.time()
        if _cache["data"] is not None and now - _cache["ts"] < CACHE_TTL:
            return _cache["data"]

        global _prev_net, _prev_procs
        prev_net, prev_procs = _prev_net, _prev_procs

        cpu1 = _cpu_snapshot()
        t0 = time.time()
        time.sleep(SAMPLE_INTERVAL)
        cpu2 = _cpu_snapshot()
        now = time.time()

        ncpu = len(cpu2[1]) if cpu2[1] else (os.cpu_count() or 1)
        cpu_delta = None
        if cpu1 and cpu2:
            cpu_delta = cpu2[0][0] - cpu1[0][0]

        agents, agents_ts = read_agents()
        data = {
            "cpu_total": _cpu_pct(cpu1[0] if cpu1 else None,
                                  cpu2[0] if cpu2 else None),
            "cpu_cores": [
                _cpu_pct(cpu1[1][i] if i < len(cpu1[1]) else None,
                         cpu2[1][i] if i < len(cpu2[1]) else None)
                for i in range(len(cpu2[1]))
            ] if cpu1 and cpu2 else [],
            "cpu_temp": _cpu_temps(),
            "loadavg": _loadavg(),
            "mem": _mem(),
            "disk": _disk(),
            "net": _net(now, prev_net),
            "gpus": [_gpu(0), _gpu(1)],
            "processes": _procs(now, prev_procs, cpu_delta, ncpu),
            "uptime_s": _uptime(),
            "hist": history(),
            "agents": agents,
            "agents_ts": agents_ts,
        }

        # Store second-half snapshots as the baseline for the next delta.
        _prev_net = {"ts": now, "snap": _net_snapshot() or {}}
        _prev_procs = _proc_snapshot()

        _cache["ts"] = now
        _cache["data"] = data
        return data