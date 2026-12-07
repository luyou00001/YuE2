"""Progress counters of the three batch jobs (transcription, semantic, 50k generation)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from . import machines
from .config import RETRAIN_KEYS, RETRAIN_PROGRESS, SEMANTIC_PROGRESS, SHEETSAGE_PROGRESS


def format_eta(done, total, oldest, newest):
    if done < 2 or oldest is None or newest is None or newest <= oldest or total <= done:
        return ""
    rate = (done - 1) / (newest - oldest)
    if rate <= 0:
        return ""
    seconds = int((total - done) / rate)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"剩餘約 {days} 天 {hours} 小時"
    if hours:
        return f"剩餘約 {hours} 小時 {minutes} 分"
    return f"剩餘約 {max(1, minutes)} 分"


def scan_markers(folder, suffix):
    counted = 0
    oldest = None
    newest = None
    if not folder.is_dir():
        return counted, oldest, newest
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if not name.endswith(suffix):
                continue
            counted += 1
            try:
                mtime = os.stat(os.path.join(root, name)).st_mtime
            except OSError:
                continue
            if oldest is None or mtime < oldest:
                oldest = mtime
            if newest is None or mtime > newest:
                newest = mtime
    return counted, oldest, newest


def progress_view(store, folder, suffix, index):
    now = time.time()
    keys = ("done", "total", "failed", "eta", "oldest", "newest")
    if now - store["at"] < 15:
        return {key: store.get(key, 0) for key in keys}
    total = 116122
    done = store["done"]
    failed = store["failed"]
    oldest = newest = None
    try:
        if index.is_file():
            with index.open("rb") as handle:
                total = sum(1 for line in handle if line.strip()) or total
        counted, oldest, newest = scan_markers(folder, suffix)
        if folder.is_dir():
            done = counted
        fail_path = folder / "failures.tsv"
        if fail_path.is_file():
            with fail_path.open("rb") as handle:
                failed = sum(1 for line in handle if line.strip())
    except OSError:
        pass
    eta = format_eta(done, total, oldest, newest)
    store.update(at=now, done=done, total=total, failed=failed, eta=eta, oldest=oldest or 0, newest=newest or 0)
    return {key: store[key] for key in keys}


def sheetsage_progress():
    return progress_view(
        SHEETSAGE_PROGRESS,
        Path("/cache/yue2_outputs/suno12w_abc"),
        ".abc",
        Path("/cache/yue2_outputs/suno12w_index/paths.tsv"),
    )


def retrain_gpu_progress():
    """One entry per GPU worker, written by yue2_retrain.py (1,250 songs each on an 8-GPU machine)."""
    folder = Path("/cache/yue2_retrain/worker_progress")
    rows = []
    if not folder.is_dir():
        return rows
    for path in sorted(folder.glob("w*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            rows.append({"gpu": int(item.get("worker", 0)), "done": int(item.get("done") or 0),
                         "failed": int(item.get("failed") or 0), "total": int(item.get("total") or 0)})
        except (OSError, ValueError, TypeError):
            continue
    rows.sort(key=lambda row: row["gpu"])
    return rows


def retrain_uploaded_count():
    ledger = Path("/cache/yue2_retrain/uploaded.txt")
    try:
        if ledger.is_file():
            with ledger.open("rb") as handle:
                return sum(1 for line in handle if line.strip())
    except OSError:
        pass
    return 0


def retrain_progress():
    folder = Path("/cache/yue2_retrain/audio")
    now = time.time()
    if now - RETRAIN_PROGRESS["at"] < 15 and RETRAIN_PROGRESS["total"]:
        return {key: RETRAIN_PROGRESS.get(key, 0) for key in RETRAIN_KEYS}
    total = 10000 if Path("/cache/yue2_retrain/shard.txt").is_file() else 0
    done, oldest, newest = scan_markers(folder, ".ok")
    failed = 0
    fail_path = Path("/cache/yue2_retrain/failures.tsv")
    try:
        if fail_path.is_file():
            with fail_path.open("rb") as handle:
                failed = sum(1 for line in handle if line.strip())
    except OSError:
        pass
    eta = format_eta(done, total, oldest, newest) if total else ""
    RETRAIN_PROGRESS.update(at=now, done=done, total=total, failed=failed, eta=eta, oldest=oldest or 0, newest=newest or 0,
                            uploaded=retrain_uploaded_count(), gpus=retrain_gpu_progress())
    return {key: RETRAIN_PROGRESS[key] for key in RETRAIN_KEYS}


def retrain_view():
    parts = []
    local = retrain_progress()
    if int(local.get("total") or 0) or int(local.get("done") or 0):
        parts.append(local)
    for snap in machines.remote_snapshots():
        remote = snap.get("retrain") or {}
        if int(remote.get("total") or 0) or int(remote.get("done") or 0):
            parts.append(remote)
    if not parts:
        return {"done": 0, "total": 0, "failed": 0, "eta": "", "uploaded": 0}
    done = sum(int(item.get("done") or 0) for item in parts)
    uploaded = sum(int(item.get("uploaded") or 0) for item in parts)
    failed = sum(int(item.get("failed") or 0) for item in parts)
    oldest_values = [float(item.get("oldest") or 0) for item in parts if float(item.get("oldest") or 0) > 0]
    newest_values = [float(item.get("newest") or 0) for item in parts if float(item.get("newest") or 0) > 0]
    oldest = min(oldest_values) if oldest_values else None
    newest = max(newest_values) if newest_values else None
    eta = format_eta(done, 50000, oldest, newest)
    return {"done": done, "total": 50000, "failed": failed, "eta": eta, "uploaded": uploaded}


def semantic_progress():
    return progress_view(
        SEMANTIC_PROGRESS,
        Path("/cache/yue2_outputs/suno12w_semlat"),
        ".lat.npy.obs",
        Path("/cache/yue2_outputs/suno12w_index/paths.tsv"),
    )


def semantic_view():
    local = semantic_progress()
    parts = []
    if int(local.get("done") or 0) or int(local.get("failed") or 0):
        parts.append(local)
    for snap in machines.remote_snapshots():
        remote = snap.get("semantic") or {}
        if int(remote.get("done") or 0) or int(remote.get("failed") or 0):
            parts.append(remote)
    if not parts:
        return {key: local.get(key, 0) for key in ("done", "total", "failed", "eta")}
    done = sum(int(item.get("done") or 0) for item in parts)
    failed = sum(int(item.get("failed") or 0) for item in parts)
    total = max(int(item.get("total") or 0) for item in parts) or 116122
    done = min(done, total)
    oldest_values = [float(item.get("oldest") or 0) for item in parts if float(item.get("oldest") or 0) > 0]
    newest_values = [float(item.get("newest") or 0) for item in parts if float(item.get("newest") or 0) > 0]
    oldest = min(oldest_values) if oldest_values else None
    newest = max(newest_values) if newest_values else None
    eta = format_eta(done, total, oldest, newest)
    if not eta:
        richest = max(parts, key=lambda item: int(item.get("done") or 0))
        eta = richest.get("eta") or ""
    return {
        "done": done,
        "total": total,
        "failed": failed,
        "eta": eta,
    }


def sheetsage_view():
    local = sheetsage_progress()
    parts = []
    if int(local.get("done") or 0) or int(local.get("failed") or 0):
        parts.append(local)
    for snap in machines.remote_snapshots():
        remote = snap.get("sheetsage") or {}
        if int(remote.get("done") or 0) or int(remote.get("failed") or 0):
            parts.append(remote)
    if not parts:
        return {key: local.get(key, 0) for key in ("done", "total", "failed", "eta")}
    done = sum(int(item.get("done") or 0) for item in parts)
    failed = sum(int(item.get("failed") or 0) for item in parts)
    total = max(int(item.get("total") or 0) for item in parts) or 116122
    done = min(done, total)
    oldest_values = [float(item.get("oldest") or 0) for item in parts if float(item.get("oldest") or 0) > 0]
    newest_values = [float(item.get("newest") or 0) for item in parts if float(item.get("newest") or 0) > 0]
    oldest = min(oldest_values) if oldest_values else None
    newest = max(newest_values) if newest_values else None
    eta = format_eta(done, total, oldest, newest)
    if not eta:
        richest = max(parts, key=lambda item: int(item.get("done") or 0))
        eta = richest.get("eta") or ""
    return {"done": done, "total": total, "failed": failed, "eta": eta}
