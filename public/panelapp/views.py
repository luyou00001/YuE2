"""Task cards of the task block (what each job is doing and which buttons it gets)."""

from __future__ import annotations

import html
from pathlib import Path
from . import fleet, h200, machines, progress
from .config import COPY_COMMAND, CURRENT, JOBS, LOCK, standalone


def task_card(state, label, title, detail, button=None, stoppable=True):
    actions = []
    if button and state != "running":
        actions.append(f'<button data-job="{html.escape(button["id"])}" type="button">執行</button>')
    if button:
        actions.append(f'<button data-rerun="{html.escape(button["id"])}" class="ghost" type="button">重跑</button>')
    if state == "running" and stoppable:
        stop_name = button["id"] if button else "1"
        actions.append(f'<button data-stop="{html.escape(stop_name)}" class="ghost" type="button">殺死進程</button>')
    action = f'<div class="task-actions">{"".join(actions)}</div>' if actions else ""
    open_attr = "" if state == "done" else " open"
    return (
        f'<details class="task-card task-{state}"{open_attr}>'
        f'<summary><span class="task-label">{html.escape(label)}</span> {html.escape(title)}</summary>'
        f'<p>{html.escape(detail)}</p>{action}</details>'
    )


def job_record(task_id):
    job = dict(JOBS[task_id])
    job["id"] = task_id
    return job


def append_h200_valid(cards):
    info = h200.h200_run_view()
    stage = info["stage"]
    if stage in {"過擬合完成", "完成", "驗證完成"}:
        state = "done"
    elif stage == "等待確認":
        state = "ready"
    else:
        state = "running"
    train = info["long_note"] or info["train_text"]
    cards.append(task_card(state, stage, "推理與訓練", info["gen_text"] + ("。" + train if train else ""), stoppable=False))


def pipeline_view():
    """The cards of the task block. The H200 shows its training card; the V100 shows its four jobs."""
    cards = []
    if standalone():
        append_h200_valid(cards)
        return "".join(cards)
    append_copy_files(cards)
    append_retrain(cards)
    append_sheetsage(cards)
    append_semantic_batch(cards)
    return "".join(cards)


def sheetsage_batch_done():
    return Path("/cache/yue2_outputs/suno12w_abc/upload_done.txt").is_file()


def append_sheetsage(cards):
    title = "四台分批轉譜"
    detail = JOBS["sheetsage_12w"]["detail"]
    record = job_record("sheetsage_12w")
    active, pending, idle, view_running = fleet.sheetsage_fleet()
    if active or pending or view_running:
        text = "四台閒置機器各 32 個進程，按索引切成 4 份。已經上傳的 ABC 會跳過。34178 繼續抽語義。"
        if view_running and not active:
            text += "34456 還在轉整份。按重跑會停掉它，改由這四台分片。"
        if active:
            text += "正在跑：" + "、".join(active) + "。"
        if pending:
            text += "已送到 " + "、".join(pending) + "，約 10 秒內開始。"
        if idle and not view_running:
            text += "還沒開始：" + "、".join(idle) + "。"
        cards.append(task_card("running", "正在進行" if (active or view_running) else "已送出", title, text, record))
    elif sheetsage_batch_done() and not idle:
        cards.append(task_card("done", "已完成", title, "ABC 已上傳到 suno_abc。失敗清單在 failures.tsv。"))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record))


def semantic_batch_done():
    return Path("/cache/yue2_outputs/suno12w_semlat/batch_done.txt").is_file()


def copy_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "copy_yue2_files":
            COPY_COMMAND.pop(snap.get("id"), None)
    return dict(COPY_COMMAND)


def append_copy_files(cards):
    title = "新服務器複製 yue2_files"
    detail = JOBS["copy_yue2_files"]["detail"]
    record = job_record("copy_yue2_files")
    running = [snap.get("label") or snap.get("id") for snap in machines.remote_snapshots() if snap.get("job") == "copy_yue2_files"]
    pending = [row["name"] for row in fleet.copy_rows() if COPY_COMMAND.get(row["id"]) in ("start", "rerun") and row["name"] not in running]
    if running:
        cards.append(task_card("running", "正在進行", title, "正在複製：" + "、".join(str(name) for name in running), record))
    elif pending:
        cards.append(task_card("running", "已送出", title, "已送到 " + "、".join(pending) + "，約 10 秒內會開始。", record))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record))


def append_semantic_batch(cards):
    title = "五台分片語義與 latent"
    detail = JOBS["semantic_12w"]["detail"]
    record = job_record("semantic_12w")
    active, pending, idle = fleet.semantic_fleet()
    shards = len(fleet.extractor_rows()) or 5
    if active or pending:
        text = "只在 34178 上抽。8 張 GPU 各 2 個進程。四台閒置機器改去分批轉譜。"
        if active:
            text += "正在跑：" + "、".join(active) + "。"
        if pending:
            text += "已送到 " + "、".join(pending) + "，約 10 秒內開始。"
        if idle:
            text += "還沒開始：" + "、".join(idle) + "。按重跑會把這 " + str(shards) + " 台一起改成分片。"
        cards.append(task_card("running", "正在進行" if active else "已送出", title, text, record))
    elif semantic_batch_done():
        cards.append(task_card("done", "已完成", title, "五台的語義碼和 latent 已完成。"))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record))


def append_retrain(cards):
    title = "五台批量推理 5 萬首"
    detail = JOBS["retrain_50k"]["detail"]
    record = job_record("retrain_50k")
    active, pending, idle = fleet.retrain_fleet()
    view = progress.retrain_view()
    if active or pending:
        text = f"五台各 1 萬首，已生成 {int(view.get('done') or 0)} / 50000，已上傳到 OBS {int(view.get('uploaded') or 0)}。"
        if int(view.get("done") or 0) >= 50000:
            text += "生成已完成，正在上傳。"
        elif view.get("eta"):
            text += view["eta"] + "。"
        if active:
            text += "正在跑：" + "、".join(active) + "。"
        if pending:
            text += "已送到 " + "、".join(pending) + "。"
        cards.append(task_card("running", "正在進行" if active else "已送出", title, text, record))
    elif int(view.get("done") or 0) >= 50000 and int(view.get("uploaded") or 0) >= 50000:
        cards.append(task_card("done", "已完成", title, "5 萬首已生成並上傳到 yue2_retrain。"))
    elif int(view.get("done") or 0) >= 50000:
        left = 50000 - int(view.get("uploaded") or 0)
        cards.append(task_card(
            "ready", "可以開始", title,
            f"5 萬首已生成，OBS 還差 {left} 首沒上傳。按執行補傳，只會傳還沒傳的，不會重新生成。",
            record,
        ))
    else:
        cards.append(task_card(
            "ready", "可以開始", title,
            detail + " 依先前 217 秒音頻花 501 秒估算每台約 6 天；按 12-03 的實際速度（每台 3 到 4 小時 150 多首）約 9 天。"
            "這段時間 OBS 上不會有新文件，重啟或清盤會丟掉該台全部進度。",
            record,
        ))


def copy_log_visible():
    with LOCK:
        running = CURRENT["job"]
        exit_code = CURRENT["exit"]
    return running is not None or exit_code is not None
