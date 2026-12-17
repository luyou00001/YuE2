"""Fleet view: this machine's snapshot, the other machines through OBS, and the remote-command book-keeping."""

from __future__ import annotations

import json
import platform
from datetime import datetime
from pathlib import Path
from . import logs, machines, procs, progress, system
from .config import COPY_COMMAND, COPY_ERROR, CURRENT, LISI_COMMAND, REMOTE_COMMAND, RETRAIN_COMMAND, ROOT, STATE, panel_path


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
        "retrain": progress.retrain_progress(),
        "lisi": progress.lisi_local(),
        "train": progress.train_view()["rows"],
        "bases": progress.base_inventory(),
        "steps": progress.step_runs(),
        "listen": progress.listen_progress(),
        "infer_outs": progress.infer_outputs()[:40],
        "shell_cwd": str(procs.read_shell_cwd()),
        "repo": str(ROOT),
        "logs": logs.log_entries(),
        "memory": system.memory_info(procs.retrain_pids() or procs.lisi_pids()),
        "panel": {"head": STATE["head"][:7], "since": STATE["since"], "python": platform.python_version(),
                  "diag": system.service_info()},
    }














def send_remote_command(action, job, machine, extra=None):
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
        return 502, {"error": f"送不到 {machine}：{exc}"}
    if job == "copy_yue2_files":
        COPY_COMMAND[machine] = action
    elif job == "retrain_50k" and action in ("start", "rerun"):
        RETRAIN_COMMAND[machine] = action
    elif job == "lisi_abc_v9" and action in ("start", "rerun"):
        LISI_COMMAND[machine] = action
    else:
        REMOTE_COMMAND["action"] = action
        REMOTE_COMMAND["at"] = payload["time"]
    return 202, {"started": job, "via": machine, "action": action}


def copy_rows():
    """Every machine in the list."""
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








































def retrain_rows():
    """Every machine in the list generates. The list order is the machine number (which 8 of the 48 worker lists it gets)."""
    return list(machines.machine_catalog())


def retrain_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "retrain_50k":
            RETRAIN_COMMAND.pop(snap.get("id"), None)
    if procs.observed_job() == "retrain_50k":
        RETRAIN_COMMAND.pop(machines.machine_id(), None)
    return dict(RETRAIN_COMMAND)


def lisi_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "lisi_abc_v9":
            LISI_COMMAND.pop(snap.get("id"), None)
    if procs.observed_job() == "lisi_abc_v9":
        LISI_COMMAND.pop(machines.machine_id(), None)
    return dict(LISI_COMMAND)


def lisi_fleet():
    snaps = {snap.get("id"): snap for snap in machines.remote_snapshots()}
    mid = machines.machine_id()
    running, pending, idle = [], [], []
    for row in retrain_rows():
        if row["id"] == mid:
            job = procs.observed_job() or "idle"
        else:
            job = (snaps.get(row["id"]) or {}).get("job") or "idle"
        if job == "lisi_abc_v9":
            running.append(row["name"])
            LISI_COMMAND.pop(row["id"], None)
        elif LISI_COMMAND.get(row["id"]) in ("start", "rerun"):
            pending.append(row["name"])
        else:
            idle.append(row["name"])
    return running, pending, idle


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
        if row["id"] in machines.down_host_ids():
            snap = {
                "id": row["id"],
                "label": row.get("label") or row["id"],
                "gpus": [],
                "job": "未開啟",
                "time": "",
                "logs": [],
            }
        else:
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
