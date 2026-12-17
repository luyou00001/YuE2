"""The /api/status payload.

Kept small on purpose, because the page asks for it every 2 seconds:
- reply text is not included, only a stamp that changes when a reply is added (see /api/replies);
- the code tree and the worker logs are only included when they differ from what the page already has
  (the page sends the marks it holds as ?tree=... and ?wl=...).
"""
from __future__ import annotations

import hashlib

from . import content, fleet, h200, jobs, logs, procs, progress, system, views
from .config import CURRENT, JOBS, LOCK, standalone


def brief_progress(line):
    text = line.strip()
    if text.startswith("[YuE2] "):
        text = text[7:]
    if "elapsed " in text:
        stage, _, rest = text.partition(": ")
        elapsed = rest.split("elapsed ", 1)[1].split()[0]
        return f"{stage}  {elapsed}"
    return text


def run_detail():
    with LOCK:
        job = CURRENT["job"]
        log_name = CURRENT["log"]
    if not job:
        return ""
    latest = ""
    for line in (logs.read_log(log_name) or "").splitlines():
        line = line.strip()
        if not line or line.startswith("job "):
            continue
        latest = brief_progress(line)
    if not latest:
        return f"正在跑 {job}"
    return f"正在跑 {job}　{latest}"


def running_view(job_id):
    """What the page shows as the running job, plus how the last job ended."""
    with LOCK:
        owned = CURRENT["job"]
        info = {
            "finished_exit": CURRENT["exit"],
            "finished_log": CURRENT["log"] or "",
            "finished_id": CURRENT.get("finished_id"),
        }
        if job_id and owned:
            running = {"id": owned, "log": CURRENT["log"], "started": CURRENT["started"], "exit": CURRENT["exit"]}
        elif job_id:
            running = {"id": job_id, "log": None, "started": None, "exit": None}
        else:
            running = None
    return running, info


def worker_logs_mark(rows):
    text = "\n".join(f"{row['id']}\n{row['text']}" for row in rows)
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:12]


def _train_payload(run_name):
    payload = {**progress.train_view(), "running": bool(procs.train_pids()), "listen": progress.listen_progress(),
               "infer_outs": progress.infer_outputs()}
    if run_name:
        focus = progress.train_detail(run_name)
        if focus:
            payload["focus"] = focus
    return payload


def status_payload(known=None):
    """known: marks the page already holds, {"tree": ..., "wl": ...}."""
    known = known or {}
    try:
        running, info = running_view(procs.observed_job())
        git = system.git_summary()
        titles = {key: value["title"] for key, value in JOBS.items()}
        sync_head, sync_steps = content.sync_parts()
        tree_html, tree_mark, tree_count = content.code_tree()
        payload = {
            "branch": git["branch"],
            "head": git["head"],
            "head_full": git["head_full"],
            "dirty_count": git["dirty"],
            "running": running,
            "machines": fleet.machine_views(),
            "task_html": views.pipeline_view(),
            "lisi_html": views.lisi_page(),
            "sync_head": sync_head,
            "sync_steps": sync_steps,
            "sync_state": str(content.sync_record().get("state") or ""),
            "tree_mark": tree_mark,
            "tree_count": tree_count,
            "run_detail": run_detail(),
            "reply_stamp": content.reply_stamp(),
            "retrain": progress.retrain_view(),
            "lisi": progress.lisi_view(),
            "lisi_requests": fleet.lisi_request_view(),
            "train": _train_payload(known.get("run") or ""),
            "retrain_requests": fleet.retrain_request_view(),
            "h200_run": h200.h200_run_view() if standalone() else None,
            "copy_requests": views.copy_request_view(),
            "copy_note": fleet.copy_note(),
            "finished_title": "" if running else titles.get(info["finished_id"], ""),
            "finished_exit": None if running else info["finished_exit"],
            "finished_log": info["finished_log"],
            "infer_fetch": jobs.infer_fetch_view(),
        }
        if known.get("tree") != tree_mark:
            payload["tree_html"] = tree_html
        worker_rows = h200.h200_worker_logs()
        payload["worker_mark"] = worker_logs_mark(worker_rows)
        if worker_rows and known.get("wl") != payload["worker_mark"]:
            payload["worker_logs"] = worker_rows
        elif not worker_rows:
            payload["worker_logs"] = []
        return payload
    except Exception as exc:
        return {"branch": "error", "head": type(exc).__name__, "head_full": "", "dirty_count": 0, "running": None,
                "machines": [], "task_html": "", "error": f"{type(exc).__name__}: {exc}"}
