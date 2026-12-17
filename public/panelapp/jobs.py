"""Start, stop, rerun and fan out the jobs, and apply commands that arrive through OBS."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import threading
import time
from datetime import datetime
from pathlib import Path
from . import fleet, logs, machines, procs
from .config import COPY_ERROR, CURRENT, JOBS, LOCK, LOG_DIR, ROOT, data_root, panel_path, standalone


def start_job(job_id, machine="", chosen=None):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("start", machine)
    if job_id == "retrain_50k":
        return route_retrain("start", machine, None if machine else chosen)
    if job_id == "lisi_abc_v9":
        return route_lisi("start", machine, None if machine else chosen)
    return 404, {"error": "unknown job"}


def rerun_job(job_id, machine=""):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("rerun", machine)
    if job_id == "retrain_50k":
        return route_retrain("rerun", machine)
    if job_id == "lisi_abc_v9":
        return route_lisi("rerun", machine)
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


def start_sync_code(machine=""):
    """Upload this machine's repo to OBS under a fresh timestamp directory."""
    if standalone():
        return 409, {"error": "這個按鈕只在 V100 面板上用"}
    target = str(machine or "").strip()
    if target and target != machines.machine_id():
        if not any(row["id"] == target for row in machines.machine_catalog()):
            return 404, {"error": "這台不在服務器清單裡"}
        return fleet.send_remote_command("start", "sync_code_north", target)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = f"s3://bucket-1857/z60109380/sun_data_processing/yue2_code/{stamp}"
    with LOCK:
        if CURRENT["job"] is not None or procs.copy_pids() or procs.retrain_pids() or procs.lisi_pids() or procs.train_pids():
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
        log_name = stamp + "_sync_code_north.log"
        CURRENT["job"] = "sync_code_north"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    threading.Thread(target=procs.run_job, args=("sync_code_north", log_name, [stamp]), daemon=True).start()
    return 202, {"started": "sync_code_north", "dest": dest, "note": "正在複製到 " + dest}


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


























def retrain_targets(rows, chosen=None, machine=""):
    """(shard, row) pairs and how many machines share the plan.

    A chosen subset is renumbered 0..n-1 so those machines cover every remaining song.
    One named machine keeps its place in the full list.
    """
    if machine:
        for index, row in enumerate(rows):
            if row["id"] == machine:
                return [(index, row)], len(rows)
        return [], len(rows)
    if chosen:
        wanted = set(chosen)
        picked = [row for row in rows if row["id"] in wanted]
        return list(enumerate(picked)), len(picked)
    return list(enumerate(rows)), len(rows)


def route_retrain(action, machine="", chosen=None):
    rows = fleet.retrain_rows()
    if not rows:
        return 409, {"error": "清單裡沒有可生成的機器"}
    own = machines.machine_id()
    if machine and not any(row["id"] == machine for row in rows):
        return 404, {"error": "這台不在服務器清單裡"}
    if chosen:
        unknown = [item for item in chosen if not any(row["id"] == item for row in rows)]
        if unknown:
            return 400, {"error": "不在清單裡：" + "、".join(unknown)}
    picked, shards = retrain_targets(rows, chosen, machine)
    if chosen and not picked:
        return 400, {"error": "請至少勾一台機器"}
    failed = []
    names = []
    for index, row in picked:
        if row["id"] == own:
            code, _payload = apply_retrain_local(action, index, shards)
        else:
            code, _payload = fleet.send_remote_command(
                action, "retrain_50k", row["id"], {"shard": index, "shards": shards})
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names)
    elif chosen and shards < len(rows):
        note = (
            "已送到 " + "、".join(names) + f"（{shards} 台分攤，沒勾的不跑）。"
            "已生成的歌保留。只在沒勾的機器上完成、又還沒貼進 retrain_done_ids.txt 的歌，會被重做。"
        )
    else:
        note = "已送到 " + "、".join(names) + "。已生成的歌保留，只做還沒做的。"
    return 202, {"action": action, "job": "retrain_50k", "machines": names, "failed": failed, "note": note}


def install_lisi_pkgs(chosen=None):
    """Pip into PyTorch-2.0.0 on the checked machines. Does not take the current job."""
    if standalone():
        return 409, {"error": "這個按鈕只在 V100 面板上用"}
    rows = fleet.retrain_rows()
    if not rows:
        return 409, {"error": "清單裡沒有機器"}
    if chosen:
        unknown = [item for item in chosen if not any(row["id"] == item for row in rows)]
        if unknown:
            return 400, {"error": "不在清單裡：" + "、".join(unknown)}
        picked = [row for row in rows if row["id"] in set(chosen)]
        if not picked:
            return 400, {"error": "請至少勾一台機器"}
    else:
        picked = list(rows)
    own = machines.machine_id()
    failed, names = [], []
    for row in picked:
        if row["id"] == own:
            code, _payload = start_lisi_pkgs_local()
        else:
            code, _payload = fleet.send_remote_command("start", "lisi_pkgs", row["id"])
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    return 202, {
        "started": "lisi_pkgs",
        "machines": names,
        "failed": failed,
        "note": "已送到 " + "、".join(names) + "。裝的是 PyTorch-2.0.0 裡的 mir_eval、pretty_midi、mido、soundfile。裝完再重跑提取。",
    }


def start_lisi_pkgs_local():
    log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_lisi_pkgs.log"
    threading.Thread(target=procs.run_lisi_pkgs, args=(log_name,), daemon=True).start()
    return 202, {"started": "lisi_pkgs", "log": log_name}


def route_lisi(action, machine="", chosen=None):
    """Same fan-out as batch inference: checked machines are renumbered and share the songs."""
    rows = fleet.retrain_rows()
    if not rows:
        return 409, {"error": "清單裡沒有可提取的機器"}
    own = machines.machine_id()
    if machine and not any(row["id"] == machine for row in rows):
        return 404, {"error": "這台不在服務器清單裡"}
    if chosen:
        unknown = [item for item in chosen if not any(row["id"] == item for row in rows)]
        if unknown:
            return 400, {"error": "不在清單裡：" + "、".join(unknown)}
    picked, shards = retrain_targets(rows, chosen, machine)
    if chosen and not picked:
        return 400, {"error": "請至少勾一台機器"}
    failed, names = [], []
    for index, row in picked:
        if row["id"] == own:
            code, _payload = apply_lisi_local(action, index, shards)
        else:
            code, _payload = fleet.send_remote_command(
                action, "lisi_abc_v9", row["id"], {"shard": index, "shards": shards})
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names)
    else:
        note = "已送到 " + "、".join(names) + f"（{shards} 台分攤）。已抽出的 ABC 和 v9 會跳過。"
    return 202, {"action": action, "job": "lisi_abc_v9", "machines": names, "failed": failed, "note": note}


def apply_lisi_local(action, shard, shards):
    if action == "stop":
        return stop_lisi_local()
    if action == "rerun":
        stop_lisi_local()
    return start_lisi_local(shard, shards)


def start_lisi_local(shard, shards):
    with LOCK:
        if CURRENT["job"] not in (None, "lisi_abc_v9"):
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_lisi_abc_v9.log"
        CURRENT["job"] = "lisi_abc_v9"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
        CURRENT["finished_id"] = None
    threading.Thread(
        target=procs.run_job,
        args=("lisi_abc_v9", log_name, ["--machine", str(shard), "--machines", str(shards)]),
        daemon=True,
    ).start()
    return 202, {"started": "lisi_abc_v9", "log": log_name, "shard": f"{shard}/{shards}"}


def stop_lisi_local():
    if procs.observed_job() != "lisi_abc_v9" and not procs.lisi_pids():
        return 200, {"stopped": "lisi_abc_v9"}
    return procs.stop_job()


def apply_retrain_local(action, shard, shards):
    """Start, stop or restart. A restart never deletes generated songs; the plan skips what has an .ok marker."""
    if action == "stop":
        return stop_retrain_local()
    if action == "rerun":
        stop_retrain_local()
    return start_retrain_local(shard, shards)


def start_upload_local(shard):
    """Upload this machine's finished songs. The log is the same kind the panel already shows."""
    with LOCK:
        if CURRENT["job"] not in (None,):
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
        if procs.retrain_pids():
            return 409, {"error": "生成進程還在，先停掉再上傳"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_retrain_upload.log"
        CURRENT["job"] = "retrain_50k"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
        CURRENT["finished_id"] = None
    threading.Thread(
        target=procs.run_job,
        args=("retrain_50k", log_name, ["--upload-only", "--machine", str(shard)]),
        daemon=True,
    ).start()
    return 202, {"started": "upload", "log": log_name, "shard": shard}


def upload_retrain():
    """One click: every machine uploads the songs it already finished. Nothing is regenerated."""
    if standalone():
        return 409, {"error": "這個按鈕只在 V100 面板上用"}
    rows = fleet.retrain_rows()
    if not rows:
        return 409, {"error": "清單裡沒有可生成的機器"}
    own = machines.machine_id()
    failed, names = [], []
    for index, row in enumerate(rows):
        name = row.get("label") or row.get("name") or row["id"]
        if row["id"] == own:
            code, _payload = start_upload_local(index)
        else:
            code, _payload = fleet.send_remote_command("upload", "retrain_upload", row["id"], {"shard": index})
        if code >= 400:
            failed.append(name)
        else:
            names.append(name)
    if failed and len(failed) == len(rows):
        return 502, {"error": "送不到：" + "、".join(failed)}
    return 202, {"started": "upload", "machines": names, "failed": failed,
                 "note": "已送出上傳：" + "、".join(names) + "。每台的日誌會出現這次的上傳記錄。"}


def done_ids_text():
    """Ids this machine has finished, one per line, from the .ok markers."""
    root = data_root() / "yue2_retrain" / "audio"
    found = []
    if root.is_dir():
        found = sorted({path.name[:-3] for path in root.rglob("*.ok") if path.name.endswith(".ok")})
    return "\n".join(found)


def publish_done_ids():
    text = done_ids_text()
    path = panel_path("done_ids.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" if text else ""), encoding="utf-8")
    if not standalone():
        try:
            import moxing as mox
            mox.file.copy(str(path), f"{machines.OBS_MACHINES}/{machines.machine_id()}/done_ids.txt")
        except Exception:
            pass
    return text


def request_done_ids():
    if standalone():
        return 409, {"error": "這個按鈕只在 V100 面板上用"}
    rows = fleet.retrain_rows()
    own = machines.machine_id()
    failed = []
    for row in rows:
        if row["id"] == own:
            publish_done_ids()
            continue
        code, _payload = fleet.send_remote_command("ids", "retrain_ids", row["id"])
        if code >= 400:
            failed.append(row.get("label") or row.get("name") or row["id"])
    return 202, {"requested": True, "failed": failed}


def gather_done_ids():
    """Ids already published by each machine. Remote files arrive a few seconds after the request."""
    rows = fleet.retrain_rows()
    own = machines.machine_id()
    parts = []
    ids = []
    for row in rows:
        name = row.get("label") or row.get("name") or row["id"]
        if row["id"] == own:
            text = publish_done_ids()
        else:
            text = _remote_done_ids(row["id"])
        found = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        ids.extend(found)
        parts.append({"name": name, "count": len(found), "ready": row["id"] == own or bool(found) or text == ""})
    unique = sorted(set(ids))
    return {"text": "\n".join(unique), "count": len(unique), "machines": parts}


def _remote_done_ids(machine):
    if not logs.safe_log_part(machine):
        return ""
    try:
        import moxing as mox
    except Exception:
        return ""
    local = panel_path(f"done_ids_{machine}.txt")
    try:
        mox.file.copy(f"{machines.OBS_MACHINES}/{machine}/done_ids.txt", str(local))
        return local.read_text(encoding="utf-8")
    except Exception:
        return ""


def start_abc(machine, keys):
    """Run the a/b/c listen on one server. a, b and c are not the 5501 checkpoints."""
    chosen = [key for key in (keys or []) if key in ("a", "b", "c")]
    if not chosen:
        return 400, {"error": "請勾 a、b 或 c"}
    script = (
        "cd /home/ma-user/work/YuE2\n"
        "export PYTHONPATH=src\n"
        "export YUE2_ABC_KEYS=" + ",".join(chosen) + "\n"
        "python public/h200_abc_listen.py\n"
    )
    return start_shell(machine, script)


def start_shell(machine, script):
    script = str(script or "").replace("\r\n", "\n")
    if not script.strip():
        return 400, {"error": "沒有指令"}
    if len(script) > 8000:
        return 400, {"error": "指令太長"}
    if standalone():
        return 409, {"error": "指令框只在 V100 面板上用"}
    rows = fleet.retrain_rows()
    if machine and not any(row["id"] == machine for row in rows):
        return 404, {"error": "這台不在服務器清單裡"}
    target = machine or machines.machine_id()
    if target != machines.machine_id():
        return fleet.send_remote_command("shell", "panel_shell", target, {"script": script})
    return start_shell_local(script)


def stop_shell_local():
    with LOCK:
        job = CURRENT.get("job")
    if job != "panel_shell":
        return 409, {"error": "沒有正在跑的指令"}
    return procs.stop_job()


def stop_shell(machine=""):
    if machine and machine != machines.machine_id():
        if standalone():
            return 409, {"error": "指令框只在 V100 面板上用"}
        return fleet.send_remote_command("stop", "panel_shell", machine)
    return stop_shell_local()


def start_shell_local(script):
    script = str(script or "").replace("\r\n", "\n")
    if not script.strip():
        return 400, {"error": "沒有指令"}
    if len(script) > 8000:
        return 400, {"error": "指令太長"}
    with LOCK:
        if CURRENT["job"] not in (None,):
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_shell.log"
        CURRENT["job"] = "panel_shell"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
        CURRENT["finished_id"] = None
    path = panel_path("shell_cmd.sh")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script if script.endswith("\n") else script + "\n", encoding="utf-8")
    threading.Thread(target=procs.run_shell, args=(log_name, path), daemon=True).start()
    return 202, {"started": "shell", "log": log_name}


def start_retrain_local(shard, shards):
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
        args=("retrain_50k", log_name, ["--machine", str(shard), "--machines", str(shards)]),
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
        shard = int(payload.get("shard") or 0)
        shards = int(payload.get("shards") or 6)
        apply_retrain_local(action, shard, shards)
    elif job == "lisi_abc_v9":
        shard = int(payload.get("shard") or 0)
        shards = int(payload.get("shards") or 6)
        apply_lisi_local(action, shard, shards)
    elif job == "lisi_pkgs" and action == "start":
        start_lisi_pkgs_local()
    elif job == "retrain_upload" and action == "upload":
        start_upload_local(int(payload.get("shard") or 0))
    elif job == "retrain_ids" and action == "ids":
        publish_done_ids()
    elif job == "sync_infer_out" and action == "start":
        run_name = str(payload.get("run") or "")
        threading.Thread(target=pack_infer_out, args=(run_name,), daemon=True).start()
    elif job == "custom_listen":
        if action == "stop":
            stop_train_listen()
        elif action == "start":
            start_custom_listen(payload)
        else:
            return
    elif job == "train_listen":
        if action == "stop":
            stop_train_listen()
        elif action == "start":
            start_train_listen(payload.get("out"), payload.get("step"), payload.get("gpus") or payload.get("gpu") or 0,
                               songs=payload.get("songs") or 2, prompts=payload.get("prompts") or "")
        else:
            return
    elif job == "suno_train":
        if action == "stop":
            stop_train()
        elif action == "start":
            start_train(payload.get("mode"), payload.get("gpus") or [], payload.get("model"),
                        params=payload.get("params") or {})
        else:
            return
    elif job == "sync_code_north":
        if action == "start":
            start_sync_code()
        else:
            return
    elif job == "panel_shell":
        if action == "shell":
            start_shell_local(str(payload.get("script") or ""))
        elif action == "stop":
            stop_shell_local()
        else:
            return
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


TRAIN_MODELS = {
    "merged": ("yue2_ckpts", "llm-v9code-l2-merged"),
    "base": ("yue2_files", "YuE2-3B"),
}
TRAIN_FIELDS = {
    "epochs": ("YUE2_EPOCHS", int, 1, 100),
    "rank": ("YUE2_LORA_RANK", int, 1, 128),
    "alpha": ("YUE2_ALPHA", int, 1, 256),
    "lr_lora": ("YUE2_LR_LORA", float, 1e-8, 1.0),
    "lr_codec": ("YUE2_LR_CODEC", float, 1e-8, 1.0),
    "max_len": ("YUE2_MAX_LEN", int, 256, 24576),
    "accum": ("YUE2_ACCUM", int, 1, 512),
    "micro": ("YUE2_MICRO", int, 1, 16),
    "holdout": ("YUE2_HOLDOUT", int, 1, 5000),
    "eval_every": ("YUE2_EVAL_EVERY", int, 0, 100000),
    "save_every": ("YUE2_SAVE_EVERY", int, 0, 100000),
    "warmup": ("YUE2_WARMUP", int, 0, 10000),
    "top_layers": ("YUE2_TOP_LAYERS", int, 0, 28),
    "lr_layers": ("YUE2_LR_LAYERS", float, 1e-8, 1.0),
}
DRIVER_LIBCUDA = (
    "/usr/lib/x86_64-linux-gnu/libcuda.so.1",
    "/usr/lib64/libcuda.so.1",
)


def cuda_launch_env(base):
    """Use the real driver library. /usr/local/cuda/compat reports driver 11.4 and PyTorch then refuses to start."""
    env = dict(base)
    parts = []
    for item in str(env.get("LD_LIBRARY_PATH") or "").split(":"):
        if item and "/compat" not in item and item != "/usr/local/cuda/lib64":
            parts.append(item)
    library = next((path for path in DRIVER_LIBCUDA if os.path.isfile(path)), "")
    if library:
        parts.insert(0, os.path.dirname(library))
        preload = str(env.get("LD_PRELOAD") or "")
        env["LD_PRELOAD"] = library if not preload else library + " " + preload
    env["LD_LIBRARY_PATH"] = ":".join(parts)
    return env


def train_env_updates(params):
    updates = {}
    for key, (name, kind, low, high) in TRAIN_FIELDS.items():
        if params is None or key not in params or params[key] in ("", None):
            continue
        value = kind(params[key])
        if value < low or value > high:
            raise ValueError(key)
        updates[name] = str(value)
    if params and "save_best" in params:
        updates["YUE2_SAVE_BEST"] = "1" if params["save_best"] in (True, 1, "1", "true") else "0"
    return updates


BANNER_KEYS = (
    "YUE2_MODEL", "YUE2_CKPT", "YUE2_SUNO_JSONL", "YUE2_DATA",
    "YUE2_EPOCHS", "YUE2_LORA_RANK", "YUE2_ALPHA", "YUE2_LR_LORA", "YUE2_LR_CODEC",
    "YUE2_MAX_LEN", "YUE2_ACCUM", "YUE2_MICRO", "YUE2_HOLDOUT", "YUE2_EVAL_EVERY", "YUE2_SAVE_EVERY", "YUE2_WARMUP",
    "YUE2_TOP_LAYERS", "YUE2_LR_LAYERS",
    "YUE2_SAVE_BEST", "YUE2_RESUME", "YUE2_RESUME_FROM", "YUE2_SMOKE", "YUE2_WORLD", "YUE2_DIST_RANK", "YUE2_TRAIN_GPU",
    "YUE2_MASTER_PORT",
)


def train_banner(env, gpus):
    """The exact launch, written at the top of the log so a pasted log shows the parameters."""
    lines = ["# yue2 train", "# gpus " + " ".join(str(gpu) for gpu in gpus), "cd " + str(ROOT)]
    parts = [f"{key}={env[key]}" for key in BANNER_KEYS if env.get(key) not in (None, "")]
    parts.append("CUDA_VISIBLE_DEVICES=" + str(env.get("CUDA_VISIBLE_DEVICES", "")))
    parts.append("python public/h200_llm_train.py")
    lines.append(" \\\n".join(parts))
    return "\n".join(lines) + "\n\n"


def resolve_train_out(raw, mode):
    """Training writes only under data_root/yue2_ckpts, never into a base checkpoint."""
    root = (data_root() / "yue2_ckpts").resolve()
    text = str(raw or "").strip()
    if not text:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = root / "llm-suno12w" / f"{mode}-{stamp}"
    else:
        chosen = Path(text)
        path = chosen.resolve() if chosen.is_absolute() else (root / chosen).resolve()
    if path != root and root not in path.parents:
        raise ValueError("輸出路徑要放在 yue2_ckpts 裡面")
    if path == root or (path / "config.json").is_file():
        raise ValueError("請換一個新的輸出路徑，不要指到基模目錄")
    return path


def resolve_train_model(model):
    """A named base, or ckpt|relative/path under yue2_ckpts that contains config.json."""
    if model in TRAIN_MODELS:
        return data_root().joinpath(*TRAIN_MODELS[model])
    text = str(model or "")
    if not text.startswith("ckpt|"):
        return None
    rel = text[5:]
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return None
    root = (data_root() / "yue2_ckpts").resolve()
    path = (root / rel).resolve()
    if path != root and root not in path.parents:
        return None
    if not (path / "config.json").is_file():
        return None
    return path


def resolve_weight_dir(raw):
    """A checkpoint directory under the data root that contains config.json."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("這份訓練沒有記下基模")
    root = data_root().resolve()
    path = Path(text).resolve()
    if path != root and root not in path.parents:
        raise ValueError("基模要在資料目錄裡")
    if not (path / "config.json").is_file():
        raise ValueError("基模目錄沒有 config.json")
    return path


def listen_song_id(text, fallback):
    raw = re.sub(r"[^A-Za-z0-9_]+", "_", str(text or "")).strip("_") or fallback
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", raw):
        raise ValueError("歌曲 id 不對")
    return raw


def split_raw_prompt(raw):
    """Pull tags and lyrics out of a wrapped prompt when the json has no separate fields."""
    text = str(raw or "")
    tags, lyrics = "", ""
    if "[Tags]" in text:
        rest = text.split("[Tags]", 1)[1]
        if "[start_of_user_prompt]" in rest:
            tags, lyrics = rest.split("[start_of_user_prompt]", 1)
        elif "[Lyrics]" in rest:
            tags, lyrics = rest.split("[Lyrics]", 1)
        else:
            tags = rest
    return tags.strip(), lyrics.strip()


def prompt_fields(payload):
    """YuE2's prompt is the style text plus lyrics. A long sentence is fine, not only comma tags."""
    tags = str(payload.get("prompt") or payload.get("tags") or payload.get("style") or "").strip()
    lyrics = str(payload.get("lyrics") or "").strip()
    if not tags or not lyrics:
        raw_tags, raw_lyrics = split_raw_prompt(payload.get("raw_prompt"))
        tags = tags or raw_tags
        lyrics = lyrics or raw_lyrics
    return tags, lyrics


def assign_combo_seeds(songs, targets):
    """One fresh seed per song and weight. The song seed stays for the shared score."""
    import random
    rng = random.SystemRandom()
    for song in songs:
        song["seeds"] = {item["key"]: rng.randrange(1, 2**31) for item in targets}
    return songs


def read_fixed_listen():
    """The three checked songs in public/listen_fixed. abc stays empty until a saved score is pasted in."""
    folder = ROOT / "public" / "listen_fixed"
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("wsb_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        item = {"id": str(payload.get("id") or path.stem),
                "tags": str(payload.get("tags") or ""),
                "lyrics": str(payload.get("lyrics") or ""),
                "seed": int(payload.get("seed") or 831001)}
        abc = payload.get("abc")
        if isinstance(abc, str) and abc.strip():
            item["abc"] = abc
        if item["tags"] and item["lyrics"]:
            found.append(item)
    return found


def read_prompt_dir():
    """Custom songs dropped on the V100 at <data>/test_prompts/*.json."""
    folder = data_root() / "test_prompts"
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("*.json"))[:12]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        tags, lyrics = prompt_fields(payload)
        if not tags or not lyrics:
            continue
        try:
            seed = int(payload.get("seed") or 831001)
        except (TypeError, ValueError):
            seed = 831001
        found.append({"file": path.name, "id": listen_song_id(path.stem, f"song{len(found) + 1}"),
                      "tags": tags, "lyrics": lyrics, "seed": seed})
    return found


def normalize_listen_songs(songs):
    found = []
    for index, item in enumerate(songs or []):
        if not isinstance(item, dict):
            raise ValueError("歌曲格式不對")
        tags = str(item.get("tags") or "").strip()
        lyrics = str(item.get("lyrics") or "").strip()
        if not tags or not lyrics:
            raise ValueError("每首歌都要有 tags 和歌詞")
        if len(tags) > 4000 or len(lyrics) > 8000:
            raise ValueError("prompt 或歌詞太長")
        try:
            seed = int(item.get("seed") if item.get("seed") not in (None, "") else 831001)
        except (TypeError, ValueError):
            raise ValueError("seed 不對") from None
        if seed < 0 or seed >= 2**63:
            raise ValueError("seed 不對")
        song = {"id": listen_song_id(item.get("id"), f"song{index + 1}"),
                "tags": tags, "lyrics": lyrics, "seed": seed}
        abc = item.get("abc")
        if isinstance(abc, str) and abc.strip():
            if len(abc) > 200000:
                raise ValueError("樂譜太長")
            song["abc"] = abc
        found.append(song)
    if len(found) > 6:
        raise ValueError("自訂歌詞一次最多 6 首")
    return found


def normalize_listen_ids(raw):
    if isinstance(raw, str):
        parts = [item.strip() for item in raw.replace("\n", ",").split(",") if item.strip()]
    else:
        parts = [str(item).strip() for item in (raw or []) if str(item).strip()]
    if len(parts) > 12:
        raise ValueError("prompt id 一次最多 12 個")
    return [listen_song_id(item, "") for item in parts]


def normalize_listen_targets(items):
    """Turn checked rows into loadable weights. A step uses the base recorded in that run."""
    if not isinstance(items, list) or not items:
        raise ValueError("請至少勾一個權重")
    if len(items) > 12:
        raise ValueError("一次最多比 12 個組合")
    found = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError("權重格式不對")
        kind = str(item.get("kind") or "")
        key = f"m{index:02d}"
        decoder = str(item.get("decoder") or "v9")
        if decoder not in ("v9", "official"):
            raise ValueError("decoder 要是 v9 或官方")
        decoder_name = "v9 decoder" if decoder == "v9" else "官方 decoder"
        if kind == "base":
            path = resolve_train_model(str(item.get("model") or ""))
            if path is None or not (path / "config.json").is_file():
                raise ValueError("找不到這個基模")
            found.append({"key": key, "kind": "base", "model": str(path), "file": "", "decoder": decoder,
                          "name": path.name + " · " + decoder_name, "note": "基模，" + decoder_name})
            continue
        if kind != "step":
            raise ValueError("權重種類不對")
        folder = resolve_train_out(item.get("out"), "full")
        name = Path(str(item.get("file") or "")).name
        if not name.startswith("adapter_step") or not name.endswith(".pt") or not (folder / name).is_file():
            raise ValueError("找不到這個 step 的權重")
        config_path = folder / "tb" / "train_config.json"
        try:
            config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
        except json.JSONDecodeError:
            config = {}
        chosen = resolve_train_model(str(item.get("model") or "")) if item.get("model") else None
        if chosen is None or not (chosen / "config.json").is_file():
            chosen = resolve_weight_dir(config.get("model"))
        model = chosen
        top = int(config.get("TOP_LAYERS") or 0)
        digits = name.replace("adapter_step", "").replace(".pt", "")
        step_no = int(digits) if digits.isdigit() else 0
        how = f"最後 {top} 層全參數" if top else "rank-8 LoRA"
        row = {"key": key, "kind": "top" if top else "lora", "model": str(model),
               "file": str(folder / name), "decoder": decoder,
               "name": f"{folder.name} step {step_no} · {decoder_name}",
               "note": how + "，基於 " + str(model) + "，" + decoder_name}
        for scale_name in ("lora_scale", "codec_scale"):
            if item.get(scale_name) not in (None, ""):
                row[scale_name] = float(item[scale_name])
        found.append(row)
    return found


def start_train(mode, gpus, model, machine="", params=None):
    """One process per selected GPU. They share one checkpoint. YUE2_DIST_RANK is the process index."""
    if standalone():
        return 409, {"error": "訓練按鈕只在 V100 面板上用"}
    if mode not in ("smoke", "full"):
        return 400, {"error": "模式要是短試或正式"}
    model_path = resolve_train_model(model)
    if model_path is None:
        return 400, {"error": "基模要是合併 L2、原版，或一份已合併的目錄"}
    try:
        chosen = sorted({int(gpu) for gpu in gpus})
    except (TypeError, ValueError):
        return 400, {"error": "GPU 編號不對"}
    if not chosen or any(gpu < 0 or gpu > 7 for gpu in chosen):
        return 400, {"error": "請選擇 GPU 0 到 7"}
    try:
        extra = train_env_updates(params)
    except (TypeError, ValueError):
        return 400, {"error": "有個參數不在允許範圍裡"}
    target = str(machine or "")
    if target and target != machines.machine_id():
        return fleet.send_remote_command("start", "suno_train", target, {
            "mode": mode, "gpus": chosen, "model": model, "params": params or {},
        })
    with LOCK:
        if CURRENT["job"] not in (None,):
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
    if procs.train_pids():
        return 409, {"error": "訓練進程還在"}
    if not (model_path / "config.json").is_file():
        return 409, {"error": f"找不到基模 {model_path}"}
    jsonl = data_root() / "suno_12w" / "suno_12w.jsonl"
    try:
        out = resolve_train_out((params or {}).get("out") if isinstance(params, dict) else None, mode)
    except ValueError as exc:
        return 400, {"error": str(exc)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "tb").mkdir(exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    started = []
    for index, gpu in enumerate(chosen):
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_suno_train_gpu{gpu}.log"
        log_path = LOG_DIR / log_name
        env = cuda_launch_env(os.environ.copy())
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
        env.update({
            "PYTHONPATH": "src",
            "PYTHONUNBUFFERED": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "YUE2_DATA": str(data_root()),
            "YUE2_MODEL": str(model_path),
            "YUE2_SUNO_JSONL": str(jsonl),
            "YUE2_CKPT": str(out),
            "YUE2_TB": str(out / "tb"),
            "YUE2_PROGRESS": str(out / "progress.json"),
            "YUE2_TRAIN_GPU": str(gpu),
            "YUE2_WORLD": str(len(chosen)),
            "YUE2_MASTER_PORT": "29531",
        })
        env.pop("YUE2_RANK", None)
        if mode == "smoke":
            env["YUE2_SMOKE"] = "1"
        else:
            env.pop("YUE2_SMOKE", None)
        env.update(extra)
        env["YUE2_DIST_RANK"] = str(index)
        env["YUE2_WORLD"] = str(len(chosen))
        resume = str((params or {}).get("resume") or "").strip()
        resume_from = str((params or {}).get("resume_from") or "").strip()
        if resume:
            if Path(resume).name != resume or not resume.startswith("adapter_step") or not resume.endswith(".pt"):
                return 400, {"error": "續訓權重不對"}
            source = out
            if resume_from:
                try:
                    source = resolve_train_out(resume_from, mode)
                except ValueError as exc:
                    return 400, {"error": str(exc)}
            if not (source / resume).is_file():
                return 400, {"error": "找不到續訓權重"}
            env["YUE2_RESUME"] = resume
            if source != out:
                env["YUE2_RESUME_FROM"] = str(source)
        env["YUE2_TRAIN_GPU"] = str(gpu)
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
        handle = log_path.open("w", encoding="utf-8")
        handle.write(train_banner(env, chosen))
        handle.write(f"job suno_train gpu={gpu} mode={mode} model={model_path}\n")
        handle.flush()
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "public" / "h200_llm_train.py")],
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
        threading.Thread(target=_wait_train, args=(proc, handle), daemon=True).start()
        started.append(gpu)
        if index == 0:
            with LOCK:
                CURRENT["job"] = "suno_train"
                CURRENT["log"] = log_name
                CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                CURRENT["exit"] = None
                CURRENT["finished_id"] = None
                CURRENT["proc"] = proc
                CURRENT["pid"] = proc.pid
    names = "、".join(f"GPU {gpu}" for gpu in started)
    note = f"已在這台啟動{('短試' if mode == 'smoke' else '正式訓練')}：{names}。同一份訓練，每步把歌分給這些卡。"
    return 202, {"started": "suno_train", "gpus": started, "mode": mode, "note": note}


def _wait_train(proc, handle):
    try:
        proc.wait()
    finally:
        handle.close()
    with LOCK:
        if CURRENT.get("pid") == proc.pid:
            CURRENT["exit"] = proc.returncode
            CURRENT["finished_id"] = "suno_train"
            CURRENT["proc"] = None
            CURRENT["pid"] = None
        if CURRENT.get("job") == "suno_train" and not procs.train_pids():
            CURRENT["job"] = None


def stop_train():
    pids = procs.train_pids()
    with LOCK:
        pid = CURRENT.get("pid") if CURRENT.get("job") == "suno_train" else None
    if pid and pid not in pids:
        pids.append(pid)
    if not pids:
        return 200, {"stopped": "suno_train"}
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    with LOCK:
        if CURRENT.get("job") == "suno_train":
            CURRENT["job"] = None
            CURRENT["proc"] = None
            CURRENT["pid"] = None
            CURRENT["finished_id"] = "suno_train"
    return 200, {"stopped": "suno_train", "pids": pids}


def assign_checkpoints(files, gpus):
    """Spread checkpoint files across the selected GPUs. Each GPU is its own process."""
    buckets = {int(gpu): [] for gpu in gpus}
    order = list(buckets)
    for index, name in enumerate(files):
        buckets[order[index % len(order)]].append(name)
    return buckets


def listen_pieces(files, songs):
    """One piece is one song with one weight: the base model or one saved step."""
    tracks = ["base", *list(files)]
    return [f"{song}:{track}" for song in range(int(songs)) for track in tracks]


def assign_listen(pieces, gpus):
    """Spread song/weight pieces across GPUs. A GPU with no piece is left idle."""
    buckets = {int(gpu): [] for gpu in gpus}
    order = list(buckets)
    if not order:
        return buckets
    for index, piece in enumerate(pieces):
        buckets[order[index % len(order)]].append(piece)
    return buckets


def start_train_listen(out, step, gpu=0, machine="", songs=2, prompts=""):
    """Selected GPUs generate the same songs. Checkpoints are split across those GPUs. Base is on the first GPU."""
    if standalone():
        return 409, {"error": "推理按鈕只在 V100 面板上用"}
    gpus = gpu if isinstance(gpu, (list, tuple)) else [gpu]
    target = str(machine or "")
    if target and target != machines.machine_id():
        return fleet.send_remote_command("start", "train_listen", target, {
            "out": out, "step": step, "gpus": list(gpus), "songs": songs, "prompts": prompts,
        })
    try:
        chosen = sorted({int(item) for item in gpus})
    except (TypeError, ValueError):
        return 400, {"error": "GPU 編號不對"}
    if not chosen or any(item < 0 or item > 7 for item in chosen):
        return 400, {"error": "請選擇 GPU 0 到 7"}
    try:
        songs_n = int(songs)
    except (TypeError, ValueError):
        return 400, {"error": "首歌數不對"}
    if songs_n < 1 or songs_n > 12:
        return 400, {"error": "一次請推 1 到 12 首"}
    try:
        folder = resolve_train_out(out, "full")
    except ValueError as exc:
        return 400, {"error": str(exc)}
    which = str(step or "all")
    if which != "all":
        name = Path(which).name
        files = [name]
        if not name.startswith("adapter_step") or not name.endswith(".pt") or not (folder / name).is_file():
            return 404, {"error": "找不到這個 step 的權重"}
    else:
        files = [path.name for path in sorted(folder.glob("adapter_step*.pt"))]
        if not files:
            return 404, {"error": "這個目錄還沒有 step 權重"}
    with LOCK:
        if CURRENT["job"] not in (None,):
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
    if procs.train_pids() or procs.listen_pids():
        return 409, {"error": "訓練或推理還在跑，先停掉再聽"}
    prompt_text = ",".join(part.strip() for part in str(prompts or "").replace("\n", ",").split(",") if part.strip())
    listen_out = data_root() / "yue2_listen" / "train_steps" / folder.name
    listen_out.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    buckets = assign_listen(listen_pieces(files, songs_n), chosen)
    lead = None
    for gpu_id, pieces in buckets.items():
        if not pieces:
            continue
        steps = []
        for piece in pieces:
            track = piece.split(":", 1)[1]
            if track != "base" and track not in steps:
                steps.append(track)
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_train_listen_gpu{gpu_id}.log"
        env = cuda_launch_env(os.environ.copy())
        env.update({
            "PYTHONPATH": "src",
            "PYTHONUNBUFFERED": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "CUDA_VISIBLE_DEVICES": str(gpu_id),
            "YUE2_DATA": str(data_root()),
            "YUE2_MODEL": str(data_root() / "yue2_ckpts" / "llm-v9code-l2-merged"),
            "YUE2_CKPT": str(folder),
            "YUE2_STEPS": ",".join(steps),
            "YUE2_WORK": ",".join(pieces),
            "YUE2_BASE": "1" if any(piece.endswith(":base") for piece in pieces) else "0",
            "YUE2_LISTEN_OUT": str(listen_out),
            "YUE2_LISTEN_N": str(songs_n),
            "YUE2_PROMPTS": prompt_text,
            "YUE2_PAIR_GPU": str(gpu_id),
        })
        handle = (LOG_DIR / log_name).open("w", encoding="utf-8")
        handle.write(f"job train_listen gpu={gpu_id} base={env['YUE2_BASE']} steps={env['YUE2_STEPS']} songs={songs_n} work={env['YUE2_WORK']}\n")
        handle.flush()
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "public" / "train_step_listen.py")],
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
        threading.Thread(target=_wait_listen, args=(proc, handle), daemon=True).start()
        if lead is None:
            lead = (proc, log_name, gpu_id)
    if lead is None:
        return 409, {"error": "沒有可分配的推理"}
    proc, log_name, gpu_id = lead
    with LOCK:
        CURRENT["job"] = "train_listen"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
        CURRENT["finished_id"] = None
        CURRENT["proc"] = proc
        CURRENT["pid"] = proc.pid
    busy = [(item, pieces) for item, pieces in buckets.items() if pieces]
    idle = len(chosen) - len(busy)
    plan = "、".join(f"GPU {item} {len(pieces)} 段" for item, pieces in busy)
    note = f"已開始推理：{plan}。一首歌的一個權重算一段，分到不同的卡同時推。"
    if idle:
        pieces_n = sum(len(pieces) for _item, pieces in busy)
        note += f" 勾了 {len(chosen)} 張卡，這次只有 {pieces_n} 段，所以 {idle} 張卡空著。"
    return 202, {"started": "train_listen", "note": note}


def resolve_infer_out(raw):
    """Inference audio is written only under data_root/yue2_inference_outputs."""
    root = (data_root() / "yue2_inference_outputs").resolve()
    text = str(raw or "").strip()
    if not text:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return root / f"infer_{stamp}"
    chosen = Path(text)
    path = chosen.resolve() if chosen.is_absolute() else (root / chosen).resolve()
    if path != root and root not in path.parents:
        raise ValueError("輸出路徑要放在 yue2_inference_outputs 裡面")
    if path == root:
        raise ValueError("請寫到 yue2_inference_outputs 下面的一個新目錄")
    return path


INFER_FETCH = {"run": "", "machine": "", "state": "idle", "note": ""}
_FETCH_LOCK = threading.Lock()


def infer_fetch_view():
    with _FETCH_LOCK:
        return dict(INFER_FETCH)


def safe_infer_name(name):
    text = str(name or "")
    if not text or text in (".", "..") or "/" in text or "\\" in text or ".." in text:
        return ""
    return text


def extract_infer_archive(archive, name):
    """Unpack a listen folder into data_root/yue2_inference_outputs/<name>."""
    folder_name = safe_infer_name(name)
    if not folder_name:
        raise ValueError("輸出名稱不對")
    dest = (data_root() / "yue2_inference_outputs" / folder_name).resolve()
    root = (data_root() / "yue2_inference_outputs").resolve()
    if dest != root and root not in dest.parents:
        raise ValueError("輸出路徑要放在 yue2_inference_outputs 裡面")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as handle:
        for member in handle.getmembers():
            if not member.isfile():
                continue
            relative = Path(member.name)
            if relative.is_absolute() or ".." in relative.parts:
                continue
            target = (dest / relative).resolve()
            if target != dest and dest not in target.parents:
                continue
            source = handle.extractfile(member)
            if source is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read())
    return dest


def _set_fetch(**fields):
    with _FETCH_LOCK:
        INFER_FETCH.update(fields)


def pack_infer_out(run):
    """Tar this machine's listen folder and upload it for the view panel to pull."""
    name = safe_infer_name(run)
    folder = data_root() / "yue2_inference_outputs" / name if name else None
    if folder is None or not folder.is_dir():
        return
    try:
        import moxing as mox
    except Exception:
        return
    pack_dir = panel_path("infer_pack")
    pack_dir.mkdir(parents=True, exist_ok=True)
    archive = pack_dir / f"{name}.tar.gz"
    marker = pack_dir / f"{name}.json"
    try:
        with tarfile.open(archive, "w:gz") as handle:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    handle.add(path, arcname=path.relative_to(folder).as_posix())
        uri = f"{machines.OBS_MACHINES}/{machines.machine_id()}/infer_out/{name}.tar.gz"
        mox.file.copy(str(archive), uri)
        marker.write_text(json.dumps({"run": name, "bytes": archive.stat().st_size}, ensure_ascii=False), encoding="utf-8")
        mox.file.copy(str(marker), f"{machines.OBS_MACHINES}/{machines.machine_id()}/infer_out/{name}.json")
    except Exception as exc:
        try:
            marker.write_text(json.dumps({"run": name, "error": str(exc)}, ensure_ascii=False), encoding="utf-8")
            mox.file.copy(str(marker), f"{machines.OBS_MACHINES}/{machines.machine_id()}/infer_out/{name}.json")
        except Exception:
            pass


def _fetch_infer(machine, run):
    name = safe_infer_name(run)
    try:
        import moxing as mox
    except Exception as exc:
        _set_fetch(state="error", note="這台沒有 mox，拉不回檔案：" + str(exc))
        return
    prefix = f"{machines.OBS_MACHINES}/{machine}/infer_out/{name}"
    local_dir = panel_path("infer_pack")
    local_dir.mkdir(parents=True, exist_ok=True)
    marker = local_dir / f"{name}.json"
    archive = local_dir / f"{name}.tar.gz"
    deadline = time.time() + 30 * 60
    while time.time() < deadline:
        try:
            if logs.obs_exists(mox, prefix + ".json") is not False:
                mox.file.copy(prefix + ".json", str(marker))
                payload = json.loads(marker.read_text(encoding="utf-8"))
                if payload.get("error"):
                    _set_fetch(state="error", note="對方打包失敗：" + str(payload.get("error")))
                    return
                if payload.get("bytes"):
                    _set_fetch(state="downloading", note="正在下載到本機 /cache")
                    mox.file.copy(prefix + ".tar.gz", str(archive))
                    if archive.stat().st_size != int(payload["bytes"]):
                        _set_fetch(state="error", note="下載的大小和對方記錄不一致")
                        return
                    extract_infer_archive(archive, name)
                    _set_fetch(state="done", note=f"已複製到 /cache/yue2_inference_outputs/{name}")
                    return
        except Exception as exc:
            _set_fetch(state="error", note="同步失敗：" + str(exc))
            return
        time.sleep(5)
    _set_fetch(state="error", note="等對方打包超過 30 分鐘")


def start_infer_sync(machine, run):
    """Ask another server to pack a finished listen folder, then copy it onto this machine."""
    if standalone():
        return 409, {"error": "同步只在 V100 面板上用"}
    name = safe_infer_name(run)
    target = str(machine or "")
    if not name:
        return 400, {"error": "請先選一個輸出資料夾"}
    if not logs.safe_log_part(target):
        return 400, {"error": "服務器不對"}
    if target == machines.machine_id():
        return 400, {"error": "這份已經在本機"}
    with _FETCH_LOCK:
        if INFER_FETCH.get("state") in ("packing", "downloading"):
            return 409, {"error": "已經有一份在同步"}
        INFER_FETCH.update({"run": name, "machine": target, "state": "packing", "note": "已請對方打包"})
    code, payload = fleet.send_remote_command("start", "sync_infer_out", target, {"run": name})
    if code != 202:
        _set_fetch(state="error", note=payload.get("error") or "送不到對方")
        return code, payload
    threading.Thread(target=_fetch_infer, args=(target, name), daemon=True).start()
    return 202, {"note": "已請對方打包，完成後會複製到本機 /cache"}


def start_custom_listen(payload, machine=""):
    """Generate the same songs with each checked weight. Custom songs share one score."""
    if standalone():
        return 409, {"error": "推理按鈕只在 V100 面板上用"}
    payload = payload if isinstance(payload, dict) else {}
    if machine and machine != machines.machine_id():
        return fleet.send_remote_command("start", "custom_listen", machine, payload)
    try:
        gpus = sorted({int(item) for item in (payload.get("gpus") or [])})
    except (TypeError, ValueError):
        return 400, {"error": "GPU 編號不對"}
    if not gpus or any(item < 0 or item > 7 for item in gpus):
        return 400, {"error": "請選擇 GPU 0 到 7"}
    try:
        targets = normalize_listen_targets(payload.get("targets"))
        songs = normalize_listen_songs(payload.get("songs"))
        idents = [] if songs else normalize_listen_ids(payload.get("ids"))
    except ValueError as exc:
        return 400, {"error": str(exc)}
    if not songs and not idents:
        return 400, {"error": "請載入歌詞，或填已有的 prompt id"}
    with LOCK:
        if CURRENT["job"] not in (None,):
            return 409, {"error": "已有任務在跑", "job": CURRENT["job"]}
    if procs.train_pids() or procs.listen_pids():
        return 409, {"error": "訓練或推理還在跑，先停掉再聽"}
    try:
        planner = str(resolve_train_model("merged"))
    except Exception:
        planner = targets[0]["model"]
    if not Path(planner).joinpath("config.json").is_file():
        planner = targets[0]["model"]
    try:
        listen_out = resolve_infer_out(payload.get("out"))
    except ValueError as exc:
        return 400, {"error": str(exc)}
    listen_out.mkdir(parents=True, exist_ok=True)
    if str(payload.get("seed_mode") or "") == "random" and songs:
        assign_combo_seeds(songs, targets)
    spec = {"planner": planner, "songs": songs, "ids": idents, "targets": targets,
            "seed_mode": "random" if songs and songs[0].get("seeds") else "fixed"}
    (listen_out / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    count = len(songs or idents)
    pieces = [f"{song}:{item['key']}" for song in range(count) for item in targets]
    buckets = assign_listen(pieces, gpus)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    lead = None
    for gpu_id, owned in buckets.items():
        if not owned:
            continue
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_train_listen_gpu{gpu_id}.log"
        env = cuda_launch_env(os.environ.copy())
        env.update({
            "PYTHONPATH": "src",
            "PYTHONUNBUFFERED": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "CUDA_VISIBLE_DEVICES": str(gpu_id),
            "YUE2_DATA": str(data_root()),
            "YUE2_SPEC": str(listen_out / "spec.json"),
            "YUE2_WORK": ",".join(owned),
            "YUE2_LISTEN_OUT": str(listen_out),
            "YUE2_PAIR_GPU": str(gpu_id),
        })
        handle = (LOG_DIR / log_name).open("w", encoding="utf-8")
        handle.write(f"job custom_listen gpu={gpu_id} work={env['YUE2_WORK']} out={listen_out.name}\n")
        handle.flush()
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "public" / "train_step_listen.py")],
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
        threading.Thread(target=_wait_listen, args=(proc, handle), daemon=True).start()
        if lead is None:
            lead = (proc, log_name)
    if lead is None:
        return 409, {"error": "沒有可分配的推理"}
    proc, log_name = lead
    with LOCK:
        CURRENT["job"] = "train_listen"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
        CURRENT["finished_id"] = None
        CURRENT["proc"] = proc
        CURRENT["pid"] = proc.pid
    names = "、".join(item["name"] for item in targets)
    note = (f"已開始推理 {count} 首 × {len(targets)} 個權重（{names}）。輸出 {listen_out}。"
            f"對聽頁 /infer-listen?run={listen_out.name}")
    return 202, {"started": "train_listen", "run": listen_out.name, "out": str(listen_out), "note": note}


def _wait_listen(proc, handle):
    try:
        proc.wait()
    finally:
        handle.close()
    with LOCK:
        if CURRENT.get("pid") == proc.pid:
            CURRENT["exit"] = proc.returncode
            CURRENT["finished_id"] = "train_listen"
            CURRENT["proc"] = None
            CURRENT["pid"] = None
        if CURRENT.get("job") == "train_listen" and not procs.listen_pids():
            CURRENT["job"] = None


def stop_train_listen():
    pids = procs.listen_pids()
    with LOCK:
        pid = CURRENT.get("pid") if CURRENT.get("job") == "train_listen" else None
    if pid and pid not in pids:
        pids.append(pid)
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    with LOCK:
        if CURRENT.get("job") == "train_listen":
            CURRENT["job"] = None
            CURRENT["proc"] = None
            CURRENT["pid"] = None
    return 200, {"stopped": "train_listen", "pids": pids}
