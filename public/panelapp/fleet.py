"""Fleet view: this machine's snapshot, the other machines through OBS, and the remote-command book-keeping."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from . import logs, machines, procs, progress, system
from .config import COPY_COMMAND, COPY_ERROR, CURRENT, REMOTE_COMMAND, RETRAIN_COMMAND, SEMANTIC_COMMAND, SHEETSAGE_COMMAND, panel_path


def local_snapshot():
    mid = machines.machine_id()
    labels = {row["id"]: row.get("label") or row["id"] for row in machines.machine_catalog()}
    return {
        "id": mid,
        "label": labels.get(mid) or ("本機" if mid == "local" else mid),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "job": procs.observed_job() or "idle",
        "log": (CURRENT.get("log") or ""),
        "gpus": system.gpu_rows(),
        "semantic": progress.semantic_progress(),
        "sheetsage": progress.sheetsage_progress(),
        "retrain": progress.retrain_progress(),
        "logs": logs.log_entries(),
    }




def spare_rows():
    return [row for row in machines.machine_catalog() if row.get("role") == "spare"]


def extractor_rows():
    return [row for row in machines.machine_catalog() if row.get("role") == "semantic"]


def transcribe_rows():
    return spare_rows()






def send_remote_command(action, job="semantic_12w", machine="node-34178", extra=None):
    if not Path("/cache").is_dir():
        return 409, {"error": "這台沒有 /cache，送不出去"}
    if not logs.safe_log_part(machine):
        return 400, {"error": "bad machine"}
    payload = {
        "action": action,
        "job": job,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
    }
    if extra:
        payload.update(extra)
    path = panel_path("command_out.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    try:
        import moxing as mox
        mox.file.copy(str(path), f"{machines.OBS_MACHINES}/{machine}/command.json")
    except Exception as exc:
        if job == "semantic_12w":
            REMOTE_COMMAND["action"] = ""
        return 502, {"error": f"送不到 {machine}：{exc}"}
    if job == "copy_yue2_files":
        COPY_COMMAND[machine] = action
    elif job == "semantic_12w" and action in ("start", "rerun"):
        SEMANTIC_COMMAND[machine] = action
        REMOTE_COMMAND["action"] = action
        REMOTE_COMMAND["at"] = payload["time"]
    elif job == "sheetsage_12w" and action in ("start", "rerun"):
        SHEETSAGE_COMMAND[machine] = action
    elif job == "retrain_50k" and action in ("start", "rerun"):
        RETRAIN_COMMAND[machine] = action
    else:
        REMOTE_COMMAND["action"] = action
        REMOTE_COMMAND["at"] = payload["time"]
    return 202, {"started": job, "via": machine, "action": action}


def copy_rows():
    """Every machine except the view machine: the five that generate songs."""
    return retrain_rows()






def copy_note():
    running = []
    for snap in machines.remote_snapshots():
        if snap.get("job") == "copy_yue2_files":
            running.append(snap.get("label") or snap.get("id"))
            COPY_COMMAND.pop(snap.get("id"), None)
    pending = [row["name"] for row in copy_rows() if COPY_COMMAND.get(row["id"]) in ("start", "rerun")]
    if running:
        return "正在複製：" + "、".join(str(name) for name in running)
    if pending:
        return "已送到 " + "、".join(pending) + "，約 10 秒內開始"
    return COPY_ERROR["text"]


def semantic_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "semantic_12w":
            SEMANTIC_COMMAND.pop(snap.get("id"), None)
    if procs.observed_job() == "semantic_12w":
        SEMANTIC_COMMAND.pop(machines.machine_id(), None)
    return dict(SEMANTIC_COMMAND)


def semantic_fleet():
    snaps = {snap.get("id"): snap for snap in machines.remote_snapshots()}
    mid = machines.machine_id()
    running, pending, idle = [], [], []
    for row in extractor_rows():
        if row["id"] == mid:
            job = procs.observed_job() or "idle"
        else:
            job = (snaps.get(row["id"]) or {}).get("job") or "idle"
        if job == "semantic_12w":
            running.append(row["name"])
            SEMANTIC_COMMAND.pop(row["id"], None)
        elif SEMANTIC_COMMAND.get(row["id"]) in ("start", "rerun"):
            pending.append(row["name"])
        else:
            idle.append(row["name"])
    return running, pending, idle


def semantic_note():
    running, pending, _idle = semantic_fleet()
    if pending:
        return "已送到 " + "、".join(pending) + "，約 10 秒內按分片開始。已上傳的歌會跳過。"
    if running:
        return "正在抽語義：" + "、".join(running)
    return ""


def sheetsage_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "sheetsage_12w":
            SHEETSAGE_COMMAND.pop(snap.get("id"), None)
    if procs.observed_job() == "sheetsage_12w":
        SHEETSAGE_COMMAND.pop(machines.machine_id(), None)
    return dict(SHEETSAGE_COMMAND)


def sheetsage_fleet():
    snaps = {snap.get("id"): snap for snap in machines.remote_snapshots()}
    mid = machines.machine_id()
    running, pending, idle = [], [], []
    for row in transcribe_rows():
        if row["id"] == mid:
            job = procs.observed_job() or "idle"
        else:
            job = (snaps.get(row["id"]) or {}).get("job") or "idle"
        if job == "sheetsage_12w":
            running.append(row["name"])
            SHEETSAGE_COMMAND.pop(row["id"], None)
        elif SHEETSAGE_COMMAND.get(row["id"]) in ("start", "rerun"):
            pending.append(row["name"])
        else:
            idle.append(row["name"])
    view_running = (not any(row["id"] == mid for row in transcribe_rows())) and (
        procs.observed_job() == "sheetsage_12w" or bool(procs.sheetsage_pids())
    )
    return running, pending, idle, view_running


def sheetsage_note():
    running, pending, _idle, view_running = sheetsage_fleet()
    if pending:
        return "已送到 " + "、".join(pending) + "，約 10 秒內開始分片轉譜。已上傳的 ABC 會跳過。"
    if view_running and not running:
        return "34456 還在轉整份。按重跑會停掉它，改由四台閒置機器分片。"
    if running:
        return "正在分批轉譜：" + "、".join(running)
    return ""




























def retrain_rows():
    rows = []
    for row in machines.machine_catalog():
        if str(row.get("port") or "") == "34456" or row.get("role") == "view":
            continue
        rows.append(row)
    return rows


def retrain_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "retrain_50k":
            RETRAIN_COMMAND.pop(snap.get("id"), None)
    if procs.observed_job() == "retrain_50k":
        RETRAIN_COMMAND.pop(machines.machine_id(), None)
    return dict(RETRAIN_COMMAND)


def retrain_fleet():
    snaps = {snap.get("id"): snap for snap in machines.remote_snapshots()}
    mid = machines.machine_id()
    running, pending, idle = [], [], []
    for row in retrain_rows():
        if row["id"] == mid:
            job = procs.observed_job() or "idle"
        else:
            job = (snaps.get(row["id"]) or {}).get("job") or "idle"
        if job == "retrain_50k":
            running.append(row["name"])
            RETRAIN_COMMAND.pop(row["id"], None)
        elif RETRAIN_COMMAND.get(row["id"]) in ("start", "rerun"):
            pending.append(row["name"])
        else:
            idle.append(row["name"])
    return running, pending, idle
















def machine_views():
    catalog = machines.machine_catalog()
    local = local_snapshot()
    remotes = {snap.get("id"): snap for snap in machines.remote_snapshots()}
    known = {row["id"] for row in catalog}
    rows = []
    if local["id"] not in known:
        rows.append(machines.machine_record(local, {
            "id": local["id"],
            "label": local.get("label") or "本機",
            "name": local.get("label") or "本機",
            "ssh": "",
            "port": "",
            "role": "",
        }, local=True))
    for row in catalog:
        if row["id"] == local["id"]:
            rows.append(machines.machine_record(local, row, local=True))
            continue
        snap = remotes.get(row["id"]) or {
            "id": row["id"],
            "label": row.get("label") or row["id"],
            "gpus": [],
            "job": "尚未回報",
            "time": "",
            "logs": [],
        }
        rows.append(machines.machine_record(snap, row, local=False))
    return rows
