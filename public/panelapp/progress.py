"""Progress counters of the 50k generation job."""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from . import machines
from .config import RETRAIN_KEYS, RETRAIN_PROGRESS, data_root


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


def retrain_total():
    """Songs this machine is responsible for: its share of the plan plus the finished ones it kept (shard.txt)."""
    try:
        text = Path("/cache/yue2_retrain/shard.txt").read_text(encoding="utf-8")
    except OSError:
        return 0
    found = dict(re.findall(r"(\w+)=(\d+)", text))
    return int(found.get("mine", 0)) + int(found.get("kept", 0))


def retrain_progress():
    folder = Path("/cache/yue2_retrain/audio")
    now = time.time()
    if now - RETRAIN_PROGRESS["at"] < 15 and RETRAIN_PROGRESS["total"]:
        return {key: RETRAIN_PROGRESS.get(key, 0) for key in RETRAIN_KEYS}
    total = retrain_total()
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


LISI_TOTAL = 2388261


def lisi_local(folder=None):
    """Songs this machine has finished. Each GPU process keeps its own file, so a recycle does not reset the count."""
    root = Path(folder) if folder is not None else Path("/cache/yue2_lisi_240w_abc_v9/worker_progress")
    if folder is None and not root.is_dir():
        root = data_root() / "yue2_lisi_240w_abc_v9" / "worker_progress"
    done = skip = fail = 0
    started = None
    if root.is_dir():
        for path in root.glob("gpu*.json"):
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            done += int(item.get("done") or 0)
            skip += int(item.get("skip") or 0)
            fail += int(item.get("fail") or 0)
            stamp = float(item.get("started") or 0)
            if stamp > 0 and (started is None or stamp < started):
                started = stamp
    return {"done": done + skip, "failed": fail, "total": LISI_TOTAL, "fresh": done, "skip": skip,
            "started": started or 0, "gpus": lisi_gpu_rows(root)}


def lisi_gpu_rows(folder):
    """One row per GPU. Recycled processes each have a file, so their counts are added."""
    grouped = {}
    if folder is None or not Path(folder).is_dir():
        return []
    for path in Path(folder).glob("gpu*.json"):
        try:
            gpu = int(path.name.split("-", 1)[0][3:])
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError, IndexError):
            continue
        bucket = grouped.setdefault(gpu, {"gpu": gpu, "done": 0, "failed": 0, "total": 0})
        bucket["done"] += int(item.get("done") or 0) + int(item.get("skip") or 0)
        bucket["failed"] += int(item.get("fail") or 0)
        total = int(item.get("total") or 0)
        if total > bucket["total"]:
            bucket["total"] = total
    return [grouped[gpu] for gpu in sorted(grouped)]


def lisi_view():
    parts = [lisi_local()]
    for snap in machines.remote_snapshots():
        remote = snap.get("lisi") or {}
        if int(remote.get("done") or 0) or int(remote.get("failed") or 0):
            parts.append(remote)
    done = sum(int(item.get("done") or 0) for item in parts)
    starts = [float(item.get("started") or 0) for item in parts if float(item.get("started") or 0) > 0]
    oldest = min(starts) if starts else None
    newest = time.time() if oldest else None
    return {
        "done": done,
        "failed": sum(int(item.get("failed") or 0) for item in parts),
        "total": LISI_TOTAL,
        "eta": format_eta(done, LISI_TOTAL, oldest, newest),
    }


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


def _span(seconds):
    seconds = int(seconds)
    if seconds < 90:
        return f"剩餘約 {max(1, seconds)} 秒"
    minutes, _ = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"剩餘約 {hours} 小時 {minutes} 分"
    return f"剩餘約 {minutes} 分"


def _finite(value, ndigits=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, ndigits) if ndigits is not None else number


def _take(items, count):
    if len(items) <= count:
        return list(items)
    span = (len(items) - 1) / (count - 1)
    return [items[int(i * span)] for i in range(count)]


def _curve(path, limit=120):
    if not path.is_file():
        return []
    points = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and "step" in item:
            points.append(item)
    if not points:
        return []
    hold = [item for item in points if any(str(key).startswith("holdout/") for key in item)]
    merged = {}
    for item in _take(points, limit) + _take(hold, 40):
        merged.setdefault(item.get("step"), {}).update(item)
    return [merged[step] for step in sorted(merged, key=lambda step: (step is None, step))]


def _step_files(folder):
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("adapter_step*.pt")):
        digits = path.stem.replace("adapter_step", "")
        if digits.isdigit():
            found.append({"step": int(digits), "file": path.name})
    return found


def _adapters(folder, curves):
    hold = {}
    for point in curves:
        if "holdout/loss" in point:
            hold[int(point["step"])] = point["holdout/loss"]
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("adapter_step*.pt")):
        digits = path.stem.replace("adapter_step", "")
        if not digits.isdigit():
            continue
        step = int(digits)
        earlier = [item for item in hold if item <= step]
        value = hold[max(earlier)] if earlier else None
        found.append({"step": step, "file": path.name, "holdout": value})
    scored = [item for item in found if item["holdout"] is not None]
    best = min(scored, key=lambda item: item["holdout"])["step"] if scored else None
    for item in found:
        item["best"] = item["step"] == best
    return found


def train_view():
    """One small row per GPU from the progress file the trainer already writes."""
    root = data_root() / "yue2_ckpts"
    found, catalog = [], []
    if root.is_dir():
        for path in sorted(root.glob("**/progress.json")):
            if re.fullmatch(r"gpu\d+", path.parent.name):
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            metrics = payload.get("metrics") or {}
            step = int(metrics.get("step") or 0)
            total = int(metrics.get("total") or 0)
            loss = metrics.get("loss")
            catalog.append({"name": path.parent.name, "out": str(path.parent),
                            "step": step, "total": total, "loss": _finite(loss, 4),
                            "done": bool(metrics.get("done")), "mtime": path.stat().st_mtime,
                            "ckpts": _step_files(path.parent),
                            "config": _recipe(path.parent / "tb" / "train_config.json")})
            if metrics.get("done"):
                continue
            curves = _curve(path.parent / "tb" / "curve.jsonl")
            found.append((path.stat().st_mtime, str(path), {
                "name": path.parent.name,
                "mode": path.parent.name,
                "gpu": "",
                "step": step,
                "total": total,
                "loss": _finite(loss, 4),
                "epoch": metrics.get("epoch"),
                "done": bool(metrics.get("done")),
                "eta": _span((total - step) * float(metrics["step_s"])) if metrics.get("step_s") and total > step else "",
                "usable": metrics.get("usable"),
                "batch": metrics.get("batch"),
                "last_s": _finite(metrics.get("last_s"), 2),
                "note": payload.get("train_note") or "",
                "out": str(path.parent),
                "curves": curves,
                "ckpts": _adapters(path.parent, curves),
                "config": _recipe(path.parent / "tb" / "train_config.json"),
            }))
    found.sort()
    catalog.sort(key=lambda item: item["mtime"])
    return {"running": False, "rows": [found[-1][2]] if found else [], "runs": catalog, "bases": merged_bases()}


def weight_token(model_text):
    """The picker id for a checkpoint path: merged, base, or ckpt|relative."""
    text = str(model_text or "").replace("\\", "/").rstrip("/")
    if not text:
        return ""
    if "llm-v9code-l2-merged" in text:
        return "merged"
    if text.endswith("/YuE2-3B") or text.endswith("YuE2-3B"):
        return "base"
    path = Path(text)
    if path.is_dir():
        try:
            resolved = path.resolve()
            merged = (data_root() / "yue2_ckpts" / "llm-v9code-l2-merged").resolve()
            original = (data_root() / "yue2_files" / "YuE2-3B").resolve()
            if resolved == merged:
                return "merged"
            if resolved == original:
                return "base"
            rel = resolved.relative_to((data_root() / "yue2_ckpts").resolve()).as_posix()
            return "ckpt|" + rel
        except (OSError, ValueError):
            pass
    mark = "/yue2_ckpts/"
    at = text.find(mark)
    if at >= 0:
        return "ckpt|" + text[at + len(mark):]
    return ""


def step_runs():
    """Training folders on this machine that contain saved steps. Curves are not included."""
    root = data_root() / "yue2_ckpts"
    found = []
    if not root.is_dir():
        return found
    parents = {}
    for path in root.glob("**/adapter_step*.pt"):
        if any(re.fullmatch(r"gpu\d+", part) for part in path.parts):
            continue
        parents.setdefault(path.parent, []).append(path)
    for folder, files in sorted(parents.items(), key=lambda item: str(item[0])):
        steps = []
        for path in sorted(files):
            digits = path.stem.replace("adapter_step", "")
            if digits.isdigit():
                steps.append({"step": int(digits), "file": path.name})
        if not steps:
            continue
        recipe = _recipe(folder / "tb" / "train_config.json")
        try:
            rel = folder.relative_to(root).as_posix()
        except ValueError:
            rel = folder.name
        model_text = str(recipe.get("model") or "")
        suno = rel == "llm-suno12w/20261210_v4_copy_1" or rel.startswith("llm-suno12w/20261210_v4_copy_1/")
        if suno and not model_text:
            model_text = str(root / "llm-v9code-l2-merged")
        found.append({
            "name": "suno12w" if suno else folder.name,
            "out": str(folder),
            "rel": rel,
            "steps": steps,
            "top": int(recipe.get("TOP_LAYERS") or 0),
            "model": model_text,
            "base": "merged" if suno else weight_token(model_text),
        })
    return found


def base_inventory():
    """Which bases this machine can start from. The view panel reads another machine's copy."""
    root = data_root()
    return {
        "merged": (root / "yue2_ckpts" / "llm-v9code-l2-merged" / "config.json").is_file(),
        "original": (root / "yue2_files" / "YuE2-3B" / "config.json").is_file(),
        "merged_dirs": merged_bases(),
    }


def merged_bases():
    """Merged checkpoints the form can start from. A merge writes merge_info.json next to config.json."""
    root = data_root() / "yue2_ckpts"
    found = []
    if not root.is_dir():
        return found
    for info in sorted(root.glob("**/merge_info.json")):
        folder = info.parent
        if not (folder / "config.json").is_file():
            continue
        try:
            rel = folder.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel == "llm-v9code-l2-merged":
            continue
        try:
            payload = json.loads(info.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        step_no = payload.get("step")
        found.append({
            "id": "ckpt|" + rel,
            "label": rel,
            "source": str(payload.get("source_model") or ""),
            "step": int(step_no) if str(step_no or "").isdigit() else None,
        })
    return found


def train_detail(name):
    """Curves and checkpoints for one timestamp folder. The name is the folder, not a path."""
    folder_name = str(name or "")
    if not folder_name or "/" in folder_name or "\\" in folder_name or folder_name in (".", ".."):
        return None
    root = data_root() / "yue2_ckpts"
    if not root.is_dir():
        return None
    for path in root.glob("**/progress.json"):
        if path.parent.name != folder_name or re.fullmatch(r"gpu\d+", path.parent.name):
            continue
        curves = _curve(path.parent / "tb" / "curve.jsonl")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        metrics = payload.get("metrics") or {}
        return {
            "name": folder_name,
            "out": str(path.parent),
            "mode": folder_name,
            "step": int(metrics.get("step") or 0),
            "total": int(metrics.get("total") or 0),
            "loss": _finite(metrics.get("loss"), 4),
            "epoch": metrics.get("epoch"),
            "done": bool(metrics.get("done")),
            "usable": metrics.get("usable"),
            "batch": metrics.get("batch"),
            "last_s": _finite(metrics.get("last_s"), 2),
            "note": payload.get("train_note") or "",
            "curves": curves,
            "ckpts": _adapters(path.parent, curves),
            "config": _recipe(path.parent / "tb" / "train_config.json"),
        }
    return None


RECIPE_KEYS = (
    "EPOCHS", "RANK", "ALPHA", "LR_LORA", "LR_CODEC", "MAX_LEN", "ACCUM", "MICRO",
    "HOLDOUT_N", "EVAL_EVERY", "SAVE_EVERY", "WARMUP", "SAVE_BEST", "SMOKE", "TOP_LAYERS",
)


def _recipe(path):
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    kept = {key: payload.get(key) for key in RECIPE_KEYS if key in payload}
    if "model" in payload:
        kept["model"] = payload["model"]
    return kept


def folder_progress(path):
    """done/total/gpus from one progress.json. Missing or broken files count as empty."""
    empty = {"done": 0, "total": 0, "gpus": []}
    file = path / "progress.json"
    if not file.is_file():
        return empty
    try:
        payload = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty
    rows = []
    done = total = 0
    for gpu, row in (payload.get("gpus") or {}).items():
        if not str(gpu).isdigit() or not isinstance(row, dict):
            continue
        g_done = int(row.get("done") or 0)
        g_total = int(row.get("total") or 0)
        done += g_done
        total += g_total
        rows.append({"gpu": int(gpu), "done": g_done, "total": g_total, "label": str(row.get("label") or "")})
    rows.sort(key=lambda item: item["gpu"])
    return {"done": done, "total": total, "gpus": rows}


def infer_outputs():
    """Folders under yue2_inference_outputs, newest first, each with its own progress."""
    root = data_root() / "yue2_inference_outputs"
    found = []
    if not root.is_dir():
        return found
    for path in root.iterdir():
        if not path.is_dir() or path.name.startswith("."):
            continue
        try:
            info = folder_progress(path)
            manifest = (path / "manifest.json").is_file()
            finished = (info["total"] > 0 and info["done"] >= info["total"]) or (manifest and info["total"] == 0)
            found.append({
                "name": path.name,
                "ready": manifest,
                "complete": finished,
                "mtime": path.stat().st_mtime,
                "done": info["done"],
                "total": info["total"],
                "gpus": info["gpus"],
            })
        except OSError:
            continue
    found.sort(key=lambda item: item["mtime"], reverse=True)
    return found


def listen_progress():
    """How far the step-listening job has written. The newest progress file wins."""
    roots = [data_root() / "yue2_listen" / "train_steps", data_root() / "yue2_inference_outputs"]
    empty = {"done": 0, "total": 0, "gpus": []}
    files = []
    for root in roots:
        if root.is_dir():
            files.extend(path for path in root.glob("*/progress.json") if path.is_file())
    if not files:
        return empty
    path = max(files, key=lambda item: item.stat().st_mtime)
    info = folder_progress(path.parent)
    if not info["gpus"] and not (path.parent / "progress.json").is_file():
        return empty
    return {**info, "run": path.parent.name}






