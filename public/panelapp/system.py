"""Small system helpers: git, the process table, nvidia-smi and a timeout wrapper."""

from __future__ import annotations

import subprocess
import threading
import time
from .config import ROOT


def git_text(args):
    try:
        completed = subprocess.run(
            ["git", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, check=False, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


GIT_CACHE = {"at": 0.0, "info": {"head_full": "", "head": "unknown", "branch": "unknown", "dirty": 0}}
PROCESS_CACHE = {"at": 0.0, "rows": []}
GPU_CACHE = {"at": 0.0, "rows": []}
CACHE_LOCK = threading.Lock()


def git_summary(max_age=2.0):
    """{head_full, head, branch, dirty}: one `git status` call, cached for max_age seconds."""
    with CACHE_LOCK:
        if time.time() - GIT_CACHE["at"] < max_age:
            return GIT_CACHE["info"]
    text = git_text(["status", "--porcelain=v2", "--branch"])
    info = dict(GIT_CACHE["info"])
    if not text:
        # Old git without porcelain v2: three small calls instead of one.
        head_full = git_text(["rev-parse", "HEAD"])
        if head_full:
            info.update(head_full=head_full, head=head_full[:7], branch=git_text(["rev-parse", "--abbrev-ref", "HEAD"]) or "unknown",
                        dirty=sum(1 for line in git_text(["status", "--porcelain"]).splitlines() if line.strip()))
    if text:
        dirty = 0
        for line in text.splitlines():
            if line.startswith("# branch.oid "):
                info["head_full"] = line.split(" ", 2)[2].strip()
                info["head"] = info["head_full"][:7] or "unknown"
            elif line.startswith("# branch.head "):
                info["branch"] = line.split(" ", 2)[2].strip() or "unknown"
            elif line and not line.startswith("#"):
                dirty += 1
        info["dirty"] = dirty
    with CACHE_LOCK:
        GIT_CACHE["at"] = time.time()
        GIT_CACHE["info"] = info
    return info


def process_table(max_age=1.5):
    """[(pid, args)] for every process, from one `ps` call shared by all callers within max_age seconds."""
    with CACHE_LOCK:
        if max_age > 0 and time.time() - PROCESS_CACHE["at"] < max_age:
            return PROCESS_CACHE["rows"]
        try:
            completed = subprocess.run(
                ["ps", "-eo", "pid=,args="], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, timeout=3, check=False)
            text = completed.stdout
        except (OSError, subprocess.TimeoutExpired):
            return PROCESS_CACHE["rows"]
        rows = []
        for line in text.splitlines():
            head, _, args = line.strip().partition(" ")
            if head.isdigit():
                rows.append((int(head), args.strip()))
        PROCESS_CACHE["at"] = time.time()
        PROCESS_CACHE["rows"] = rows
        return rows


def gpu_rows(max_age=2.0):
    """nvidia-smi rows, cached for max_age seconds (it is called from several places per request)."""
    with CACHE_LOCK:
        if max_age > 0 and time.time() - GPU_CACHE["at"] < max_age:
            return GPU_CACHE["rows"]
    rows = read_gpu_rows()
    with CACHE_LOCK:
        GPU_CACHE["at"] = time.time()
        GPU_CACHE["rows"] = rows
    return rows


def read_gpu_rows():
    try:
        completed = subprocess.run(
            ["/usr/bin/nvidia-smi", "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    rows = []
    for line in completed.stdout.splitlines():
        parts = [item.strip() for item in line.split(",")]
        if len(parts) < 5:
            continue
        rows.append({
            "index": parts[0], "name": parts[1],
            "memory_used": parts[2], "memory_total": parts[3], "util": parts[4],
        })
    return rows


def with_timeout(seconds, func, *args):
    """Run func in a thread. OBS calls can hang; the page must not."""
    box = {}

    def work():
        try:
            box["value"] = func(*args)
        except Exception as exc:
            box["error"] = repr(exc)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        return None, f"超過 {seconds} 秒沒有回應"
    return box.get("value"), box.get("error", "")


def service_info():
    """What the status shows about the diagnostic thread: stuck in a stage, last answer, last error."""
    from .config import DIAG_SERVICE as service
    busy = int(time.time() - service["since"]) if service["stage"] != "idle" else 0
    return {"stage": service["stage"], "busy_s": busy, "last_stamp": service["last_stamp"],
            "last_done": service["last_done"], "error": service["error"], "error_at": service["error_at"]}


def memory_info(worker_pids=()):
    """Host memory in GB: total, available, and the summed RSS of the given worker processes."""
    values = {}
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            key, _, rest = line.partition(":")
            if key in ("MemTotal", "MemAvailable"):
                values[key] = int(rest.split()[0]) / 1048576
    except (OSError, ValueError, IndexError):
        return {}
    rss = 0.0
    biggest = 0.0
    for pid in worker_pids:
        try:
            for line in open(f"/proc/{pid}/status", encoding="utf-8"):
                if line.startswith("VmRSS:"):
                    size = int(line.split()[1]) / 1048576
                    rss += size
                    biggest = max(biggest, size)
                    break
        except (OSError, ValueError, IndexError):
            continue
    return {"total": round(values.get("MemTotal", 0), 1), "avail": round(values.get("MemAvailable", 0), 1),
            "workers_rss": round(rss, 2), "biggest": round(biggest, 2), "workers": len(list(worker_pids))}
