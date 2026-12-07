"""Start, stop, rerun and fan out the four jobs, and apply commands that arrive through OBS."""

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
    if job_id == "semantic_12w":
        return route_semantic("start", machine)
    if job_id == "sheetsage_12w":
        return route_sheetsage("start", machine)
    if job_id == "retrain_50k":
        return route_retrain("start", machine)
    return 404, {"error": "unknown job"}


def rerun_job(job_id, machine=""):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("rerun", machine)
    if job_id == "semantic_12w":
        return route_semantic("rerun", machine)
    if job_id == "sheetsage_12w":
        return route_sheetsage("rerun", machine)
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


def route_semantic(action, machine=""):
    rows = fleet.extractor_rows()
    if not rows:
        return 409, {"error": "清單裡沒有抽語義的機器"}
    shards = len(rows)
    picked = [(index, row) for index, row in enumerate(rows) if not machine or row["id"] == machine]
    if machine and not picked:
        return 404, {"error": "這台不抽語義"}
    if machine and action in ("start", "rerun"):
        for index, row in enumerate(rows):
            if row.get("role") == "semantic" and row["id"] != machine and all(item[1]["id"] != row["id"] for item in picked):
                picked.insert(0, (index, row))
    failed = []
    names = []
    mid = machines.machine_id()
    for index, row in picked:
        this_action = action
        if machine and row["id"] != machine:
            this_action = "start"
        if row["id"] == mid:
            code, _payload = apply_semantic_local(this_action, index, shards)
        else:
            code, _payload = fleet.send_remote_command(
                this_action, "semantic_12w", row["id"], {"shard": index, "shards": shards})
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names)
    elif action == "rerun":
        note = "已送出重跑：" + "、".join(names) + "。已上傳的歌會跳過，34456 的轉譜不會停。"
    else:
        note = "已送到 " + "、".join(names) + "，約 10 秒內按分片開始。已上傳的歌會跳過。"
    return 202, {"action": action, "job": "semantic_12w", "machines": names, "failed": failed, "note": note}


def apply_semantic_local(action, shard, shards):
    if procs.sheetsage_pids() or "34456" in machines.machine_id():
        return 409, {"error": "這台在轉譜，不抽語義"}
    want = f"{int(shard)}/{int(shards)}"
    running = procs.observed_job() == "semantic_12w" or bool(procs.semantic_pids())
    if action == "stop":
        return stop_semantic_local()
    if action == "start" and running and current_shard() == want:
        return 202, {"started": "semantic_12w", "shard": want, "kept": True}
    other = procs.observed_job()
    if other not in (None, "semantic_12w"):
        return 409, {"error": "a job is already running", "job": other}
    if running:
        stop_semantic_local()
    return start_semantic_local(int(shard), int(shards))


def start_semantic_local(shard, shards):
    with LOCK:
        if CURRENT["job"] not in (None, "semantic_12w"):
            return 409, {"error": "a job is already running", "job": CURRENT["job"]}
        if procs.sheetsage_pids():
            return 409, {"error": "transcription is using this machine"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_semantic_12w.log"
        CURRENT["job"] = "semantic_12w"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    try:
        shard_file().parent.mkdir(parents=True, exist_ok=True)
        shard_file().write_text(f"{shard}/{shards}\n", encoding="utf-8")
    except OSError:
        pass
    threading.Thread(
        target=procs.run_job,
        args=("semantic_12w", log_name, ["--machine", str(shard), "--machines", str(shards)]),
        daemon=True,
    ).start()
    return 202, {"started": "semantic_12w", "log": log_name, "shard": f"{shard}/{shards}"}


def stop_semantic_local():
    with LOCK:
        job = CURRENT.get("job")
        proc = CURRENT.get("proc") if job == "semantic_12w" else None
        pid = CURRENT.get("pid") if job == "semantic_12w" else None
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
                CURRENT["finished_id"] = "semantic_12w"
                CURRENT["proc"] = None
                CURRENT["pid"] = None
                CURRENT["job"] = None
        return 200, {"stopped": "semantic_12w"}
    if procs.semantic_pids():
        return procs.kill_named(procs.semantic_pids(), "semantic_12w")
    return 200, {"stopped": "semantic_12w"}


def shard_file():
    return panel_path("semantic_shard.txt")


def current_shard():
    try:
        return shard_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def route_sheetsage(action, machine=""):
    rows = fleet.transcribe_rows()
    if not rows:
        return 409, {"error": "清單裡沒有閒置機器"}
    shards = len(rows)
    own = machines.machine_id()
    if machine and not any(row["id"] == machine for row in rows):
        if machine == own and action == "stop":
            return stop_view_sheetsage()
        if machine == own and action in ("start", "rerun"):
            return route_sheetsage(action, "")
        return 404, {"error": "這台不參與分批轉譜"}
    if not machine and action in ("start", "rerun", "stop"):
        if procs.sheetsage_pids() and not any(row["id"] == own for row in rows):
            stop_view_sheetsage()
    picked = [(index, row) for index, row in enumerate(rows) if not machine or row["id"] == machine]
    failed = []
    names = []
    for index, row in picked:
        if row["id"] == own:
            code, _payload = apply_sheetsage_local(action, index, shards)
        else:
            code, _payload = fleet.send_remote_command(
                action, "sheetsage_12w", row["id"], {"shard": index, "shards": shards})
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names)
    elif action == "rerun":
        note = "已送出重跑：" + "、".join(names) + "。34456 的整份轉譜會停，已上傳的 ABC 會跳過。"
    else:
        note = "已送到 " + "、".join(names) + "，約 10 秒內開始分片轉譜。已上傳的 ABC 會跳過。"
    return 202, {"action": action, "job": "sheetsage_12w", "machines": names, "failed": failed, "note": note}


def apply_sheetsage_local(action, shard, shards):
    if "34178" in machines.machine_id() or procs.semantic_pids():
        return 409, {"error": "這台在抽語義，不轉譜"}
    want = f"{int(shard)}/{int(shards)}"
    running = procs.observed_job() == "sheetsage_12w" or bool(procs.sheetsage_pids())
    if action == "stop":
        return stop_view_sheetsage()
    if action == "start" and running and current_sheetsage_shard() == want:
        return 202, {"started": "sheetsage_12w", "shard": want, "kept": True}
    other = procs.observed_job()
    if other not in (None, "sheetsage_12w"):
        return 409, {"error": "a job is already running", "job": other}
    if running:
        stop_view_sheetsage()
    return start_sheetsage_local(int(shard), int(shards))


def start_sheetsage_local(shard, shards):
    with LOCK:
        if CURRENT["job"] not in (None, "sheetsage_12w"):
            return 409, {"error": "a job is already running", "job": CURRENT["job"]}
        if procs.semantic_pids():
            return 409, {"error": "semantic extraction is using this machine"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_sheetsage_12w.log"
        CURRENT["job"] = "sheetsage_12w"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    try:
        sheetsage_shard_file().parent.mkdir(parents=True, exist_ok=True)
        sheetsage_shard_file().write_text(f"{shard}/{shards}\n", encoding="utf-8")
    except OSError:
        pass
    threading.Thread(
        target=procs.run_job,
        args=("sheetsage_12w", log_name, ["--machine", str(shard), "--machines", str(shards)]),
        daemon=True,
    ).start()
    return 202, {"started": "sheetsage_12w", "log": log_name, "shard": f"{shard}/{shards}"}


def stop_view_sheetsage():
    if procs.observed_job() != "sheetsage_12w" and not procs.sheetsage_pids():
        return 200, {"stopped": "sheetsage_12w"}
    return procs.stop_job()


def sheetsage_shard_file():
    return panel_path("sheetsage_shard.txt")


def current_sheetsage_shard():
    try:
        return sheetsage_shard_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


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
    if procs.observed_job() in ("sheetsage_12w", "semantic_12w"):
        procs.stop_job()
    if procs.sheetsage_pids():
        procs.kill_named(procs.sheetsage_pids(), "sheetsage_12w")
    if procs.semantic_pids():
        procs.kill_named(procs.semantic_pids(), "semantic_12w")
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
    job = str(payload.get("job") or "semantic_12w")
    if job == "copy_yue2_files":
        if action == "start" and procs.observed_job() != "copy_yue2_files" and not procs.copy_pids():
            start_copy_local()
        elif action == "stop":
            stop_copy_local()
        elif action == "rerun":
            stop_copy_local()
            start_copy_local()
    elif job == "sheetsage_12w":
        if "34178" not in mid and not procs.semantic_pids():
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 1)
            apply_sheetsage_local(action, shard, shards)
    elif job == "retrain_50k":
        if "34456" not in mid:
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 5)
            fresh = bool(payload.get("fresh")) or action == "rerun"
            apply_retrain_local(action, shard, shards, fresh)
    elif job == "semantic_12w":
        if not procs.sheetsage_pids() and "34456" not in mid:
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 1)
            apply_semantic_local(action, shard, shards)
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
