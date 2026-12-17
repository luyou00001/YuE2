"""The machine list (v100_servers.json or the H200), OBS snapshots of the other machines and the record shown per machine."""

from __future__ import annotations

import json
import time
from pathlib import Path
from . import gpuview, logs
from .config import ROOT, panel_path, standalone


OBS_MACHINES = "s3://bucket-1857/z60109380/sun_data_processing/yue2_machines"


MACHINE_CACHE = {"at": 0.0, "rows": []}


def h200_info():
    path = ROOT / "public" / "h200_server.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    return data if isinstance(data, dict) else {}


def machine_catalog():
    if standalone():
        info = h200_info()
        name = str(info.get("name") or "h200_hk")
        host = str(info.get("host") or "")
        port = str(info.get("port") or "")
        return [{
            "id": "h200",
            "label": name,
            "name": name,
            "host": host,
            "port": port,
            "user": str(info.get("user") or "sun"),
            "role": "h200",
            "ssh": "",
        }]
    path = ROOT / "public" / "v100_servers.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    catalog = []
    for row in rows:
        port = str(row.get("port") or "").strip()
        host = str(row.get("host") or "").strip()
        if not port:
            continue
        name = str(row.get("name") or port)
        catalog.append({
            "id": "node-" + port,
            "label": name,
            "name": name,
            "host": host,
            "port": port,
            "user": str(row.get("user") or "ma-user"),
            "role": str(row.get("role") or "spare"),
            "ssh": f"ssh://{host}:{port}" if host else port,
        })
    return catalog


def machine_logs(snapshot, local):
    if local:
        return logs.local_log_rows()
    machine = str(snapshot.get("id") or "")
    if not logs.safe_log_part(machine):
        return []
    rows = []
    for row in (snapshot.get("logs") or [])[:8]:
        filename = str(row.get("name") or "")
        if not logs.safe_log_part(filename):
            continue
        rows.append({
            "name": f"remote:{machine}:{filename}",
            "bytes": int(row.get("bytes") or 0),
            "mtime": row.get("mtime") or "",
        })
    return rows


def machine_id():
    path = panel_path("machine_id")
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    if standalone():
        return text or "h200"
    return text or "local"


def machine_record(snapshot, catalog, local=False):
    gpus = snapshot.get("gpus") or []
    job = snapshot.get("job") or "idle"
    job_label = {
        "idle": "閒置",
        "copy_yue2_files": "複製權重",
        "retrain_50k": "批量推理",
        "lisi_abc_v9": "提取 ABC 和 v9",
        "suno_train": "YuE2 訓練",
        "train_listen": "權重對聽",
        "panel_shell": "執行指令",
        "尚未回報": "尚未回報",
        "未開啟": "未開啟",
    }.get(job, job)
    label = catalog.get("label") or snapshot.get("label") or snapshot.get("id") or "machine"
    if gpus:
        gpu_html = gpuview.render_gpus(gpus) + gpuview.render_ram(snapshot.get("memory"))
    elif snapshot.get("job") == "未開啟":
        gpu_html = '<p class="meter">未開啟</p>'
    elif local:
        gpu_html = '<p class="meter">沒有讀到 nvidia-smi</p>'
    else:
        gpu_html = '<p class="meter">尚未回報</p>'
    if job == "lisi_abc_v9":
        progress = snapshot.get("lisi") or {}
        prog_label = "提取"
    else:
        progress = snapshot.get("retrain") or {}
        prog_label = "生成"
    return {
        "id": snapshot.get("id") or catalog.get("id") or "local",
        "prog_html": gpuview.render_gpu_progress(gpus, progress, catalog, prog_label),
        "prog_note": gpuview.progress_note(progress, catalog, prog_label),
        "has_prog": not standalone(),
        "label": label,
        "name": catalog.get("name") or label,
        "ssh": catalog.get("ssh") or "",
        "role": catalog.get("role") or "",
        "local": local,
        "html": gpu_html,
        "logs": machine_logs(snapshot, local),
        "log": snapshot.get("log") or "",
        "job_label": job_label,
        "job": job,
        "train_rows": snapshot.get("train") or [],
        "bases": snapshot.get("bases") or {},
        "steps": snapshot.get("steps") or [],
        "listen": snapshot.get("listen") if isinstance(snapshot.get("listen"), dict) else None,
        "infer_outs": snapshot.get("infer_outs") if isinstance(snapshot.get("infer_outs"), list) else None,
        "shell_cwd": snapshot.get("shell_cwd") or "",
        "repo": snapshot.get("repo") or "",
    }


def down_host_ids():
    path = Path("/cache/yue2_panel/down_hosts.json")
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(rows, list):
        return set()
    return {str(item) for item in rows}


def remote_snapshots():
    now = time.time()
    if now - MACHINE_CACHE["at"] < 10:
        return MACHINE_CACHE["rows"]
    rows = []
    if Path("/cache").is_dir():
        try:
            import moxing as mox
        except Exception:
            mox = None
        remote_dir = panel_path("remote")
        remote_dir.mkdir(parents=True, exist_ok=True)
        for row in machine_catalog():
            if row["id"] == machine_id() or mox is None:
                continue
            local = remote_dir / f"{row['id']}.json"
            try:
                mox.file.copy(f"{OBS_MACHINES}/{row['id']}/status.json", str(local))
                rows.append(json.loads(local.read_text(encoding="utf-8")))
            except Exception:
                rows.append({"id": row["id"], "label": row.get("label") or row["id"], "gpus": [], "job": "尚未回報", "time": ""})
    MACHINE_CACHE["at"] = now
    MACHINE_CACHE["rows"] = rows
    return rows


