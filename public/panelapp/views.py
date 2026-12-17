"""Task cards of the task block (what each job is doing and which buttons it gets)."""

from __future__ import annotations

import html
from . import fleet, h200, machines, progress
from .config import COPY_COMMAND, JOBS, standalone


def task_card(state, label, title, detail, button=None, stoppable=True, extra="", foot=""):
    actions = []
    if button and state != "running":
        actions.append(f'<button data-job="{html.escape(button["id"])}" type="button">執行</button>')
    if button:
        actions.append(f'<button data-rerun="{html.escape(button["id"])}" class="ghost" type="button">重跑</button>')
    if state == "running" and stoppable:
        stop_name = button["id"] if button else "1"
        actions.append(f'<button data-stop="{html.escape(stop_name)}" class="ghost" type="button">殺死進程</button>')
    inner = extra + "".join(actions)
    action = f'<div class="task-actions">{inner}</div>' if inner else ""
    open_attr = "" if state == "done" else " open"
    return (
        f'<details class="task-card task-{state}"{open_attr}>'
        f'<summary><span class="task-label">{html.escape(label)}</span> {html.escape(title)}</summary>'
        f'<p>{html.escape(detail)}</p>{action}{foot}</details>'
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
    """The cards of the task block. The H200 shows its training card; the V100 shows the generation job."""
    cards = []
    if standalone():
        append_h200_valid(cards)
        return "".join(cards)
    append_retrain(cards)
    return "".join(cards)


def lisi_page():
    """The extract task has its own page. It does not sit on the 50k inference card."""
    if standalone():
        return ""
    cards = []
    append_lisi(cards)
    return "".join(cards)








def copy_request_view():
    for snap in machines.remote_snapshots():
        if snap.get("job") == "copy_yue2_files":
            COPY_COMMAND.pop(snap.get("id"), None)
    return dict(COPY_COMMAND)






def lisi_controls():
    boxes = []
    for row in fleet.retrain_rows():
        name = html.escape(row.get("name") or row["id"])
        mid = html.escape(row["id"], quote=True)
        boxes.append(f'<label class="pick"><input type="checkbox" value="{mid}" checked> {name}</label>')
    pick = '<span id="lisi-pick" class="retrain-pick"><span class="pick-label">這次用</span>' + "".join(boxes) + "</span>"
    return pick + '<button data-pkgs="1" type="button">安裝缺包</button>'


LISI_PROGRESS = (
    '<div class="gen-progress">'
    '<p class="meter">提取進度</p>'
    '<p id="lisi-live" class="run-live"></p>'
    '<div id="lisi-bar" hidden></div>'
    '</div>'
)


def append_lisi(cards):
    title = "六台提取 240 萬 ABC 和 v9"
    detail = JOBS["lisi_abc_v9"]["detail"]
    record = job_record("lisi_abc_v9")
    active, pending, idle = fleet.lisi_fleet()
    view = progress.lisi_view()
    done = int(view.get("done") or 0)
    total = int(view.get("total") or 0)
    failed = int(view.get("failed") or 0)
    if active or pending:
        text = f"已抽出 {done} / {total}，失敗 {failed}。"
        if active:
            text += "正在跑：" + "、".join(active) + "。"
        if pending:
            text += "已送到 " + "、".join(pending) + "。"
        cards.append(task_card("running", "正在進行" if active else "已送出", title, text, record, extra=lisi_controls(), foot=LISI_PROGRESS))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record, extra=lisi_controls(), foot=LISI_PROGRESS))


def retrain_controls():
    boxes = []
    for row in fleet.retrain_rows():
        name = html.escape(row.get("name") or row["id"])
        mid = html.escape(row["id"], quote=True)
        boxes.append(f'<label class="pick"><input type="checkbox" value="{mid}" checked> {name}</label>')
    pick = '<span id="retrain-pick" class="retrain-pick"><span class="pick-label">這次用</span>' + "".join(boxes) + "</span>"
    return (
        pick
        + '<button data-upload="1" type="button">上傳到 OBS</button>'
        + '<button data-ids="1" type="button">收集已完成 id</button>'
    )


GEN_PROGRESS = (
    '<div class="gen-progress">'
    '<p class="meter">生成進度</p>'
    '<p id="run-live" class="run-live"></p>'
    '<div id="retrain-bar" hidden></div>'
    '</div>'
)


def append_retrain(cards):
    title = "六台批量推理 5 萬首"
    detail = JOBS["retrain_50k"]["detail"]
    record = job_record("retrain_50k")
    active, pending, idle = fleet.retrain_fleet()
    view = progress.retrain_view()
    if active or pending:
        text = f"六台 48 個 worker，已生成 {int(view.get('done') or 0)} / 50000，已上傳到 OBS {int(view.get('uploaded') or 0)}。"
        if int(view.get("done") or 0) >= 50000:
            text += "生成已完成，正在上傳。"
        elif view.get("eta"):
            text += view["eta"] + "。"
        if active:
            text += "正在跑：" + "、".join(active) + "。"
        if pending:
            text += "已送到 " + "、".join(pending) + "。"
        cards.append(task_card("running", "正在進行" if active else "已送出", title, text, record, extra=retrain_controls(), foot=GEN_PROGRESS))
    elif int(view.get("done") or 0) >= 50000 and int(view.get("uploaded") or 0) >= 50000:
        cards.append(task_card("done", "已完成", title, "5 萬首已生成並上傳到 yue2_retrain。", extra=retrain_controls(), foot=GEN_PROGRESS))
    elif int(view.get("done") or 0) >= 50000:
        left = 50000 - int(view.get("uploaded") or 0)
        cards.append(task_card(
            "ready", "可以開始", title,
            f"5 萬首已生成，OBS 還差 {left} 首沒上傳。按「上傳到 OBS」，只傳還沒傳的，不會重新生成。",
            record, extra=retrain_controls(), foot=GEN_PROGRESS,
        ))
    else:
        cards.append(task_card(
            "ready", "可以開始", title,
            detail,
            record, extra=retrain_controls(), foot=GEN_PROGRESS,
        ))
