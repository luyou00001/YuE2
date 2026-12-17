"""Find, run and kill the job processes; restart the panel when git moves."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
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






def copy_pids():
    return named_pids("copy_files_from_s3_roma_sh.py")


def retrain_pids():
    return named_pids("yue2_retrain.py")


def lisi_pids():
    return named_pids("lisi_abc_v9.py")


PIDS_BY_LABEL = {
    "copy_yue2_files": "copy_files_from_s3_roma_sh.py",
    "retrain_50k": "yue2_retrain.py",
    "lisi_abc_v9": "lisi_abc_v9.py",
    "sync_code_north": "sync_code_north.py",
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


def train_pids():
    return named_pids(r"h200_llm_train\.py")


def listen_pids():
    return named_pids(r"train_step_listen\.py")


def observed_job():
    with LOCK:
        job = CURRENT["job"]
    if job:
        return job
    if copy_pids():
        return "copy_yue2_files"
    if retrain_pids():
        return "retrain_50k"
    if lisi_pids():
        return "lisi_abc_v9"
    if train_pids():
        return "suno_train"
    return None


def watch_git():
    while True:
        time.sleep(3)
        with LOCK:
            busy = CURRENT["job"] is not None
        if busy or copy_pids() or retrain_pids() or lisi_pids() or train_pids() or listen_pids() or not STATE["head"]:
            continue
        head = system.git_text(["rev-parse", "HEAD"])
        if head and head != STATE["head"]:
            print("git moved, restarting panel", flush=True)
            STATE["restart"] = True
            if STATE["server"] is not None:
                STATE["server"].shutdown()
            return


def run_lisi_pkgs(log_name):
    """Install into the conda env. Leave CURRENT alone so a running extract is not replaced."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name
    script = ROOT / "public" / "install_lisi_pkgs.sh"
    with log_path.open("w", encoding="utf-8") as handle:
        handle.write("job lisi_pkgs\n")
        handle.flush()
        proc = subprocess.Popen(
            ["bash", str(script)],
            cwd=ROOT, env=os.environ.copy(), stdout=handle, stderr=subprocess.STDOUT,
            start_new_session=True)
        proc.wait()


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


def shell_cwd_file():
    from .config import panel_path
    return panel_path("shell_cwd.txt")


def read_shell_cwd():
    try:
        text = shell_cwd_file().read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    chosen = Path(text) if text else ROOT
    try:
        chosen = chosen.resolve()
    except OSError:
        chosen = ROOT
    if not chosen.is_dir():
        chosen = ROOT
    return chosen


def write_shell_cwd(path):
    file = shell_cwd_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(str(path) + "\n", encoding="utf-8")


def run_shell(log_name, script_path):
    """Run a shell script from the remembered directory. A cd inside it is kept."""
    from .config import panel_path
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name
    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    env["PYTHONUNBUFFERED"] = "1"
    cwd = read_shell_cwd()
    nxt = panel_path("shell_cwd_next.txt")
    wrapper = panel_path("shell_run.sh")
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        "cd " + _shell_quote(str(cwd)) + " || exit 1\n"
        "set +e\n"
        "source " + _shell_quote(str(script_path)) + "\n"
        "code=$?\n"
        "pwd > " + _shell_quote(str(nxt)) + "\n"
        "exit $code\n",
        encoding="utf-8")
    with log_path.open("w", encoding="utf-8") as handle:
        handle.write("job panel_shell\n")
        handle.write("cwd " + str(cwd) + "\n")
        try:
            preview = Path(script_path).read_text(encoding="utf-8")
        except OSError:
            preview = ""
        handle.write(preview)
        if preview and not preview.endswith("\n"):
            handle.write("\n")
        handle.write("---\n")
        handle.flush()
        proc = subprocess.Popen(
            ["bash", str(wrapper)],
            cwd=str(cwd), env=env, stdout=handle, stderr=subprocess.STDOUT,
            start_new_session=True)
        with LOCK:
            CURRENT["proc"] = proc
            CURRENT["pid"] = proc.pid
        code = proc.wait()
    with LOCK:
        if CURRENT.get("pid") == proc.pid:
            CURRENT["exit"] = code
            CURRENT["finished_id"] = "panel_shell"
            CURRENT["proc"] = None
            CURRENT["pid"] = None
            if CURRENT["log"] == log_name:
                CURRENT["job"] = None
    try:
        text = nxt.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    if text:
        landed = Path(text)
        if landed.is_dir():
            write_shell_cwd(landed.resolve())


def _shell_quote(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def stop_job():
    with LOCK:
        proc = CURRENT.get("proc")
        pid = CURRENT.get("pid")
        job = CURRENT.get("job")
    if proc is None or pid is None:
        if copy_pids():
            return kill_named(copy_pids(), "copy_yue2_files")
        if retrain_pids():
            return kill_named(retrain_pids(), "retrain_50k")
        if lisi_pids():
            return kill_named(lisi_pids(), "lisi_abc_v9")
        return 409, {"error": "no job"}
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
