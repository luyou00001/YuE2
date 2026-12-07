"""H200 box: what the monitor block shows (generation, the training runs, TensorBoard) and the V100 page's link card.

The training runs come from pipeline_plan.json. Each run's numbers come from its progress file
(`progress_<name>.json`, key "metrics", written by h200_llm_train.py). Runs that were started before that
existed fall back to reading their training log.
"""
from __future__ import annotations

import html
import json
import os
import re
import time

from . import machines
from .config import data_root, standalone

TRAIN_DONE_STAGES = {"驗證完成", "完成", "過擬合完成"}
LOG_CACHE = {}


def render_h200_card():
    info = machines.h200_info()
    host = str(info.get("host") or "")
    if not host:
        return ""
    name = html.escape(str(info.get("name") or "h200_hk"))
    user = html.escape(str(info.get("user") or "sun"))
    port = html.escape(str(info.get("port") or ""))
    data = html.escape(str(info.get("data") or "/public/sun"))
    panel = str(info.get("panel") or "")
    link = ""
    if panel:
        link = f'<p><a href="{html.escape(panel, quote=True)}">打開 H200 面板</a></p>'
    return (
        '<details class="block" open><summary>H200</summary>'
        f"<p>{name}　{user}@{host}:{port}</p>"
        f"<p>權重和輸出在 {data}。這台不讀 V100 的 /cache，也不寫進 V100 的機器狀態。</p>"
        f"{link}</details>"
    )


def format_span(seconds):
    seconds = int(max(0, round(seconds)))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days} 天 {hours} 小時"
    if hours:
        return f"{hours} 小時 {minutes} 分"
    if minutes:
        return f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_plan(root):
    return read_json(root / "pipeline_plan.json")


def plan_runs(root):
    """[(name, label, run dict)] of the training runs in the plan."""
    rows = []
    for item in load_plan(root).get("runs") or []:
        name = str(item.get("name") or "")
        if name:
            rows.append((name, str(item.get("label") or item.get("note") or name), item))
    return rows


def metrics_from_log(path, plan_item):
    """Old runs only: rebuild the numbers from the training log (cached by file size)."""
    try:
        size = path.stat().st_size
    except OSError:
        return {}
    cached = LOG_CACHE.get(str(path))
    if cached and cached[0] == size:
        return cached[1]
    text = path.read_text(encoding="utf-8", errors="replace")
    steps = re.findall(r"^step=(\d+)/(\d+) loss=(\S+) lr=(\S+) gnorm=\S+ skipped=(\d+) step_s=([0-9.]+)", text, re.M)
    evals = re.findall(r"^eval step=(\d+) holdout=([0-9.]+)", text, re.M)
    saved = {int(a): float(c) for a, _b, c in re.findall(r"^saved_epoch epoch=(\d+) step=(\d+) holdout=([0-9.]+)", text, re.M)}
    base = re.search(r"^baseline holdout=([0-9.]+)", text, re.M)
    final = re.search(r"^final holdout=([0-9.]+) best=([0-9.]+)@step(\d*)", text, re.M)
    best_rows = re.findall(r"^saved_best step=(\d+) holdout=([0-9.]+)", text, re.M)
    metrics = {
        "epochs": int(plan_item.get("epochs") or 8), "step": 0, "total": 0, "epoch": 0, "loss": None, "lr": "", "skipped": 0,
        "step_s": 0.0, "elapsed": 0.0, "base": float(base.group(1)) if base else None,
        "latest": float(evals[-1][1]) if evals else None, "best": min((float(v) for _s, v in best_rows), default=None),
        "epoch_holdout": {str(k): v for k, v in saved.items()}, "done": bool(final),
    }
    if steps:
        last = steps[-1]
        recent = [float(row[2]) for row in steps[-10:] if row[2] not in ("nan", "inf")]
        times = [float(row[5]) for row in steps[-20:]]
        metrics.update(step=int(last[0]), total=int(last[1]), skipped=int(last[4]), lr=last[3],
                       loss=sum(recent) / len(recent) if recent else None,
                       step_s=sum(times) / len(times) if times else 0.0)
        metrics["elapsed"] = metrics["step"] * metrics["step_s"]
    if final:
        metrics.update(latest=float(final.group(1)), best=float(final.group(2)))
    LOG_CACHE[str(path)] = (size, metrics)
    return metrics


def run_row(root, name, label, plan_item):
    """One training run, ready for the page. Returns None while the run has not written anything."""
    metrics = read_json(root / f"progress_{name}.json").get("metrics")
    if not isinstance(metrics, dict) or not metrics.get("total"):
        metrics = metrics_from_log(root / "logs" / f"train_{name}.log", plan_item)
    if not metrics:
        return None
    epochs = int(metrics.get("epochs") or plan_item.get("epochs") or 8)
    step_no, total = int(metrics.get("step") or 0), int(metrics.get("total") or 0)
    per = float(metrics.get("step_s") or 0.0)
    done = bool(metrics.get("done"))
    spe = total / epochs if epochs else 0
    epoch = int(metrics.get("epoch") or 0) or (min(epochs, int((step_no - 1) // spe) + 1) if spe and step_no else 0)
    return {
        "key": name, "label": label, "step": step_no, "total": total,
        "pct": 100.0 if done else (round(step_no * 100 / total, 1) if total else 0.0),
        "epoch": epoch, "epochs": epochs, "loss": metrics.get("loss"), "skipped": int(metrics.get("skipped") or 0),
        "step_s": per, "base": metrics.get("base"), "latest": metrics.get("latest"), "best": metrics.get("best"),
        "epoch_holdout": metrics.get("epoch_holdout") or {}, "elapsed": float(metrics.get("elapsed") or step_no * per),
        "remain": 0.0 if done else max(0, total - step_no) * per, "done": done, "lr": metrics.get("lr"),
    }


def long_run_stats(root):
    rows = []
    for name, label, item in plan_runs(root):
        row = run_row(root, name, label, item)
        if row:
            rows.append(row)
    return rows


def h200_workers_alive():
    logs = data_root() / "yue2_retrain" / "logs"
    if not logs.is_dir():
        return False
    for pid_path in logs.glob("*.pid"):
        try:
            os.kill(int(pid_path.read_text(encoding="utf-8").strip()), 0)
        except (OSError, ValueError):
            continue
        return True
    return False


def tail_text(path, lines=24):
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def h200_worker_logs():
    """Log tails shown under the server: the training runs when there are any, else the generation workers."""
    if not standalone():
        return []
    root = data_root() / "yue2_retrain"
    rows = []
    for name, label, _item in plan_runs(root):
        text = tail_text(root / "logs" / f"train_{name}.log")
        if text:
            rows.append({"id": name, "title": label, "text": text})
    if rows:
        return rows
    for gpu in range(8):
        for worker in range(3):
            text = tail_text(root / "logs" / f"gpu{gpu}_w{worker}.log")
            rows.append({"id": f"gpu{gpu}_w{worker}", "title": f"GPU {gpu} worker {worker}", "text": text or "還沒有日誌"})
    return rows


def generation_text(progress, root, stage, alive):
    """(text, percent) for the song-generation line."""
    done = int(progress.get("done") or 0)
    total = int(progress.get("total") or 2000)
    failed = int(progress.get("failed") or 0)
    try:
        failed = max(failed, sum(1 for line in (root / "failures.tsv").read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()))
    except OSError:
        pass
    pct = (done * 100 / total) if total else 0
    started = float(progress.get("gen_started") or 0)
    elapsed = max(0.0, time.time() - started) if started else 0.0
    if stage == "載入權重":
        workers_file = root / "logs" / "workers.txt"
        expect = 0
        if workers_file.is_file():
            expect = sum(1 for line in workers_file.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
        ready_dir = root / "logs" / "ready"
        ready = sum(1 for path in ready_dir.glob("gpu*_w*") if path.is_file()) if ready_dir.is_dir() else 0
        return f"載入權重 {ready} / {expect}　到齊後開始生成 {total} 首", (ready * 100 / expect) if expect else 0
    if done >= 1 and elapsed > 0 and total > done and stage in {"轉譜與 v9", "推理"}:
        remain = elapsed / done * (total - done)
        return (f"生成 {done} / {total}（{pct:.1f}%）　失敗 {failed}　已跑 {format_span(elapsed)}　剩餘約 {format_span(remain)}", pct)
    if done >= total > 0 or stage in {"驗證訓練"} | TRAIN_DONE_STAGES:
        used = f"　用時 {format_span(elapsed)}" if elapsed else ""
        return f"生成 {done} / {total}（100%）　失敗 {failed}{used}", 100
    hint = str(progress.get("latency") or "")
    return f"生成 {done} / {total}（{pct:.1f}%）　失敗 {failed}　{hint}".rstrip(), pct


def h200_run_view():
    root = data_root() / "yue2_retrain"
    progress = read_json(root / "progress.json")
    stage = str(progress.get("stage") or "等待確認")
    alive = h200_workers_alive()
    if not alive and stage not in TRAIN_DONE_STAGES:
        stage = "等待確認"
    gen_text, gen_pct = generation_text(progress, root, stage, alive)
    plan = load_plan(root)
    long_runs = long_run_stats(root)
    train_note = str(progress.get("train_note") or "")
    tb_note = "尚未寫入。正式開跑後這裡會顯示 loss、留出損失和每步秒數。"
    for latest in (root / "tb_full" / "llm-full-a" / "tb_latest.json", root / "tb_latest.json"):
        try:
            tb_note = latest.read_text(encoding="utf-8")
            break
        except OSError:
            continue
    return {
        "stage": stage,
        "gpus": "0–7",
        "gen_text": gen_text,
        "gen_pct": round(gen_pct, 1),
        "train_text": "" if long_runs else (train_note or "訓練尚未開始"),
        "train_pct": 0,
        "long_runs": long_runs,
        "long_note": train_note if long_runs else "",
        "long_ref": str(plan.get("reference_text") or ""),
        "tb_dir": str(root / "tb_full"),
        "tb_note": tb_note,
        "task_line": gen_text,
    }


def render_h200_monitor():
    return (
        '<details class="block" open data-fold="h200-run"><summary>H200 推理與訓練</summary>'
        '<p><a href="/listen">聽感對照：原版 Suno、YuE2 原版和各個重訓模型</a></p>'
        '<div id="h200-monitor"><p class="meter">正在讀取這一輪的生成、失敗、訓練和時延。</p></div>'
        "</details>"
    )
