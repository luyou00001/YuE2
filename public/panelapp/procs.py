"""Find, run and kill the job processes; restart the panel when git moves."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from . import system
from .config import CURRENT, JOBS, LOCK, LOG_DIR, ROOT, STATE


def script_path(job):
    name = job["script"]
    if job.get("at_root"):
        return ROOT / name
    return ROOT / "public" / name


def named_pids(pattern, fresh=False):
    """Pids whose command line matches `pattern` (a regex), from one cached `ps` snapshot."""
    me = os.getpid()
    rows = system.process_table(0.0 if fresh else 1.5)
    found = []
    for pid, args in rows:
        if pid != me and re.search(pattern, args):
            found.append(pid)
    return found


def sheetsage_pids():
    return named_pids("suno12w_sheetsage.py")


def semantic_pids():
    return named_pids("suno12w_semantic.py")


def copy_pids():
    return named_pids("copy_files_from_s3_roma_sh.py")


def retrain_pids():
    return named_pids("yue2_retrain.py")


PIDS_BY_LABEL = {
    "sheetsage_12w": "suno12w_sheetsage.py",
    "semantic_12w": "suno12w_semantic.py",
    "copy_yue2_files": "copy_files_from_s3_roma_sh.py",
    "retrain_50k": "yue2_retrain.py",
}


def pids_for(label, fresh=False):
    pattern = PIDS_BY_LABEL.get(label)
    return named_pids(pattern, fresh) if pattern else []


def kill_named(pids, label):
    for child in pids:
        try:
            os.kill(child, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(20):
        if not pids_for(label, fresh=True):
            break
        time.sleep(0.25)
    for child in pids_for(label, fresh=True):
        try:
            os.kill(child, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return 200, {"stopped": label}


def observed_job():
    with LOCK:
        job = CURRENT["job"]
    if job:
        return job
    if sheetsage_pids():
        return "sheetsage_12w"
    if semantic_pids():
        return "semantic_12w"
    if copy_pids():
        return "copy_yue2_files"
    if retrain_pids():
        return "retrain_50k"
    return None


def watch_git():
    while True:
        time.sleep(3)
        with LOCK:
            busy = CURRENT["job"] is not None
        if busy or sheetsage_pids() or semantic_pids() or copy_pids() or retrain_pids() or not STATE["head"]:
            continue
        head = system.git_text(["rev-parse", "HEAD"])
        if head and head != STATE["head"]:
            print("git moved, restarting panel", flush=True)
            STATE["restart"] = True
            if STATE["server"] is not None:
                STATE["server"].shutdown()
            return


def run_job(job_id, log_name, args=None):
    job = JOBS[job_id]
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name
    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    env["PYTHONUNBUFFERED"] = "1"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    command = [sys.executable, str(script_path(job))]
    if args:
        command.extend(str(item) for item in args)
    with log_path.open("w", encoding="utf-8") as handle:
        handle.write(f"job {job_id}\n")
        if args:
            handle.write("args " + " ".join(str(item) for item in args) + "\n")
        handle.flush()
        proc = subprocess.Popen(
            command,
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT,
            start_new_session=True)
        with LOCK:
            CURRENT["proc"] = proc
            CURRENT["pid"] = proc.pid
        code = proc.wait()
    with LOCK:
        if CURRENT.get("pid") == proc.pid:
            CURRENT["exit"] = code
            CURRENT["finished_id"] = job_id
            CURRENT["proc"] = None
            CURRENT["pid"] = None
            if CURRENT["log"] == log_name:
                CURRENT["job"] = None


def stop_job():
    with LOCK:
        proc = CURRENT.get("proc")
        pid = CURRENT.get("pid")
        job = CURRENT.get("job")
    if proc is None or pid is None:
        if semantic_pids() and not sheetsage_pids() and not copy_pids():
            return kill_named(semantic_pids(), "semantic_12w")
        if copy_pids() and not sheetsage_pids():
            return kill_named(copy_pids(), "copy_yue2_files")
        if retrain_pids():
            return kill_named(retrain_pids(), "retrain_50k")
        pids = sheetsage_pids()
        if not pids:
            return 409, {"error": "no job"}
        return kill_named(pids, "sheetsage_12w")
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)
    with LOCK:
        if CURRENT.get("pid") == pid:
            CURRENT["exit"] = proc.returncode
            CURRENT["finished_id"] = job
            CURRENT["proc"] = None
            CURRENT["pid"] = None
            CURRENT["job"] = None
    return 200, {"stopped": job}
