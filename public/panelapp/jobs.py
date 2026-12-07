"""Start, stop, rerun and fan out the jobs, and apply commands that arrive through OBS."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from datetime import datetime
from . import fleet, logs, machines, procs
from .config import COPY_ERROR, CURRENT, JOBS, LOCK, data_root, panel_path, standalone


def start_job(job_id, machine=""):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("start", machine)
    if job_id == "retrain_50k":
        return route_retrain("start", machine)
    return 404, {"error": "unknown job"}


def rerun_job(job_id, machine=""):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("rerun", machine)
    if job_id == "retrain_50k":
        return route_retrain("rerun", machine)
    return 404, {"error": "unknown job"}


def route_copy(action, machine=""):
    if machine and machine != machines.machine_id():
        return fleet.send_remote_command(action, "copy_yue2_files", machine)
    if any(row["id"] == machines.machine_id() for row in fleet.copy_rows()):
        if action == "stop":
            return stop_copy_local()
        if action == "rerun":
            stop_copy_local()
        return start_copy_local()
    return fan_copy(action)


def fan_copy(action):
    rows = fleet.copy_rows()
    if not rows:
        COPY_ERROR["text"] = "清單裡沒有要複製的服務器"
        return 409, {"error": COPY_ERROR["text"]}
    failed = []
    for row in rows:
        code, _payload = fleet.send_remote_command(action, "copy_yue2_files", row["id"])
        if code >= 400:
            failed.append(row["name"])
    if failed and len(failed) == len(rows):
        COPY_ERROR["text"] = "送不到新服務器：" + "、".join(failed)
        return 502, {"error": COPY_ERROR["text"]}
    COPY_ERROR["text"] = ""
    names = [row["name"] for row in rows if row["name"] not in failed]
    return 202, {"action": action, "job": "copy_yue2_files", "machines": names, "failed": failed}


def fan_copy_all():
    """One click: run copy_files_from_s3_roma_sh.py on every machine in the list, this one included."""
    if standalone():
        return 409, {"error": "這個按鈕只在 V100 面板上用"}
    rows = machines.machine_catalog()
    if not rows:
        return 409, {"error": "清單裡沒有服務器"}
    here = machines.machine_id()
    started, already, failed = [], [], []
    for row in rows:
        name = row.get("label") or row.get("name") or row["id"]
        if row["id"] == here:
            code, payload = start_copy_local()
            if code < 400:
                started.append(name)
            elif str(payload.get("error", "")).startswith("copy is already running"):
                already.append(name)
            else:
                failed.append(f"{name}（{payload.get('job') or payload.get('error') or code}）")
            continue
        code, payload = fleet.send_remote_command("start", "copy_yue2_files", row["id"])
        if code < 400:
            started.append(name)
        else:
            failed.append(f"{name}（{payload.get('error') or code}）")
    parts = []
    if started:
        parts.append("已送到 " + "、".join(started) + "，約 10 秒內開始")
    if already:
        parts.append("已在複製：" + "、".join(already))
    if failed:
        parts.append("沒送成功：" + "、".join(failed))
    note = "。".join(parts)
    COPY_ERROR["text"] = "" if started or already else note
    if not started and not already:
        return 502, {"error": note}
    return 202, {"job": "copy_yue2_files", "machines": started, "already": already, "failed": failed, "note": note}


def start_copy_local():
    with LOCK:
        if CURRENT["job"] not in (None, "copy_yue2_files") or procs.copy_pids():
            return 409, {"error": "copy is already running", "job": CURRENT["job"] or "copy_yue2_files"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_copy_yue2_files.log"
        CURRENT["job"] = "copy_yue2_files"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    threading.Thread(target=procs.run_job, args=("copy_yue2_files", log_name), daemon=True).start()
    return 202, {"started": "copy_yue2_files", "log": log_name}


def stop_copy_local():
    with LOCK:
        job = CURRENT.get("job")
        proc = CURRENT.get("proc") if job == "copy_yue2_files" else None
        pid = CURRENT.get("pid") if job == "copy_yue2_files" else None
    if proc is not None and pid is not None:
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
                CURRENT["finished_id"] = "copy_yue2_files"
                CURRENT["proc"] = None
                CURRENT["pid"] = None
                CURRENT["job"] = None
        return 200, {"stopped": "copy_yue2_files"}
    if procs.copy_pids():
        return procs.kill_named(procs.copy_pids(), "copy_yue2_files")
    return 200, {"stopped": "copy_yue2_files"}


























def route_retrain(action, machine=""):
    rows = fleet.retrain_rows()
    if not rows:
        return 409, {"error": "清單裡沒有可生成的機器"}
    shards = len(rows)
    own = machines.machine_id()
    if machine and not any(row["id"] == machine for row in rows):
        return 404, {"error": "這台不參與 5 萬首生成"}
    picked = [(index, row) for index, row in enumerate(rows) if not machine or row["id"] == machine]
    failed = []
    names = []
    for index, row in picked:
        if row["id"] == own:
            code, _payload = apply_retrain_local(action, index, shards)
        else:
            extra = {"shard": index, "shards": shards}
            if action == "rerun":
                extra["fresh"] = True
            code, _payload = fleet.send_remote_command(
                action, "retrain_50k", row["id"], extra)
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names) + "。34456 的轉譜不停。"
    else:
        note = "已送到 " + "、".join(names) + "。每台 1 萬首，34456 的轉譜不停。"
    return 202, {"action": action, "job": "retrain_50k", "machines": names, "failed": failed, "note": note}


def apply_retrain_local(action, shard, shards, fresh=False):
    if action == "stop":
        return stop_retrain_local()
    if action == "rerun":
        stop_retrain_local()
        fresh = True
    return start_retrain_local(shard, shards, fresh=fresh)


def start_retrain_local(shard, shards, fresh=False):
    if "34456" in machines.machine_id():
        return 409, {"error": "34456 繼續轉譜，不在這台生成"}
    with LOCK:
        if CURRENT["job"] not in (None, "retrain_50k"):
            return 409, {"error": "a job is already running", "job": CURRENT["job"]}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_retrain_50k.log"
        CURRENT["job"] = "retrain_50k"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    threading.Thread(
        target=procs.run_job,
        args=("retrain_50k", log_name, ["--machine", str(shard), "--machines", str(shards)] + (["--fresh"] if fresh else [])),
        daemon=True,
    ).start()
    return 202, {"started": "retrain_50k", "log": log_name, "shard": f"{shard}/{shards}"}


def stop_retrain_local():
    if procs.observed_job() != "retrain_50k" and not procs.retrain_pids():
        return 200, {"stopped": "retrain_50k"}
    return procs.stop_job()


def apply_remote_command():
    mid = machines.machine_id()
    if standalone() or not data_root().is_dir() or not logs.safe_log_part(mid):
        return
    try:
        import moxing as mox
    except Exception:
        return
    local = panel_path("command.json")
    command_uri = f"{machines.OBS_MACHINES}/{mid}/command.json"
    try:
        exists = logs.obs_exists(mox, command_uri)
        if exists is False:
            return
        mox.file.copy(command_uri, str(local))
        payload = json.loads(local.read_text(encoding="utf-8"))
    except Exception:
        return
    stamp = str(payload.get("time") or "")
    seen_path = panel_path("command_seen.txt")
    if not stamp or (seen_path.is_file() and seen_path.read_text(encoding="utf-8").strip() == stamp):
        return
    action = payload.get("action")
    job = str(payload.get("job") or "")
    if job == "copy_yue2_files":
        if action == "start" and procs.observed_job() != "copy_yue2_files" and not procs.copy_pids():
            start_copy_local()
        elif action == "stop":
            stop_copy_local()
        elif action == "rerun":
            stop_copy_local()
            start_copy_local()
    elif job == "retrain_50k":
        if "34456" not in mid:
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 5)
            fresh = bool(payload.get("fresh")) or action == "rerun"
            apply_retrain_local(action, shard, shards, fresh)
    else:
        return
    seen_path.write_text(stamp, encoding="utf-8")
    try:
        mox.file.remove(command_uri)
    except Exception:
        pass


def publish_machine_loop():
    while True:
        try:
            if not data_root().is_dir():
                time.sleep(10)
                continue
            if not standalone():
                apply_remote_command()
            snap = fleet.local_snapshot()
            path = panel_path("status.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            if standalone():
                path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            else:
                try:
                    import moxing as mox
                    snap["logs"] = logs.upload_log_files(mox, snap["id"], snap.get("logs") or [])
                    path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
                    mox.file.copy(str(path), f"{machines.OBS_MACHINES}/{snap['id']}/status.json")
                except Exception:
                    path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        time.sleep(10)
