"""The diagnostics buttons: ask every machine for GPU, process and OBS facts, or for its generated-data report."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from . import fleet, logs, machines, system
from .config import DIAG_SERVICE, LOG_DIR, data_root, panel_dir, panel_path, standalone


MODES = ("short", "full", "data")
DIAG = {"stamp": "", "mode": "short", "at": 0.0, "machines": [], "got": {}, "errors": {}}


DIAG_LOCK = threading.Lock()


def diag_targets():
    rows = [dict(row) for row in fleet.retrain_rows()]
    own = machines.machine_id()
    if own not in {row["id"] for row in rows}:
        labels = {row["id"]: row.get("label") or row["id"] for row in machines.machine_catalog()}
        label = labels.get(own) or own
        rows.insert(0, {"id": own, "label": label, "name": label, "extra": "這台不參與 5 萬首生成，只是順便看。"})
    return rows


def diag_report(full, note=""):
    import v100_diag
    labels = {row["id"]: row.get("label") or row["id"] for row in machines.machine_catalog()}
    mid = machines.machine_id()
    if standalone():
        root = data_root() / "yue2_retrain"
        logs = root / "logs"
    else:
        root = data_root() / "yue2_retrain"
        logs = LOG_DIR
    return v100_diag.collect(
        root=root, logs=logs, panel_log=panel_path("panel.log"), obs=not standalone(), full=full,
        machine=f"{labels.get(mid) or mid}（{mid}）", note=note, status_path=panel_path("status.json"))


def data_report_text():
    """What this machine has generated (public/yue2_data_report.py), with the finished song ids at the end."""
    import yue2_data_report
    lines, ids = yue2_data_report.build_report(data_root() / "yue2_retrain", panel_dir())
    return "\n".join(lines + ids) + "\n"


def write_diag(stamp, mode, note=""):
    try:
        text = data_report_text() if mode == "data" else diag_report(mode == "full", note)
    except Exception:
        import traceback
        text = "收集診斷時出錯：\n" + traceback.format_exc()
    body = f"request {stamp}\ncollected {datetime.now():%Y-%m-%d %H:%M:%S}\n{text}"
    path = panel_path("diag.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(body, encoding="utf-8")
    temp.replace(path)
    return path


SERVICE = DIAG_SERVICE


def service_stage(name):
    SERVICE["stage"] = name
    SERVICE["since"] = time.time()


def service_failed(stage, error):
    """Remember why the last request was not answered; the status line shows it and panel.log keeps a copy."""
    text = f"{stage}：{error}"
    SERVICE["error"] = text
    SERVICE["error_at"] = datetime.now().strftime("%H:%M:%S")
    print(f"[diag] {SERVICE['error_at']} {text}", flush=True)


def serve_diag_request():
    """Answer one diagnostic request from OBS. Every OBS call has a time limit, so a slow network cannot
    freeze this thread. The request stays in OBS until the answer is uploaded, so a failed upload is retried."""
    if standalone() or not data_root().is_dir():
        return
    mid = machines.machine_id()
    if not logs.safe_log_part(mid):
        return
    try:
        import moxing as mox
    except Exception:
        return
    uri = f"{machines.OBS_MACHINES}/{mid}/diag_request.json"
    service_stage("查有沒有請求")
    found, error = system.with_timeout(15, logs.obs_exists, mox, uri)
    if error:
        return service_failed("查有沒有請求", error)
    if found is False:
        return
    local = panel_path("diag_request.json")
    service_stage("下載請求")
    _value, error = system.with_timeout(20, mox.file.copy, uri, str(local))
    if error:
        return service_failed("下載請求", error)
    payload = json.loads(local.read_text(encoding="utf-8"))
    stamp = str(payload.get("request") or "")
    seen = panel_path("diag_seen.txt")
    if not stamp or (seen.is_file() and seen.read_text(encoding="utf-8").strip() == stamp):
        return
    SERVICE["last_stamp"] = stamp
    mode = payload.get("mode") if payload.get("mode") in MODES else ("full" if payload.get("full") else "short")
    service_stage("收集資料")
    path = write_diag(stamp, mode)
    service_stage("上傳答案")
    _value, error = system.with_timeout(40, mox.file.copy, str(path), f"{machines.OBS_MACHINES}/{mid}/diag.txt")
    if error:
        return service_failed("上傳答案", error)
    seen.write_text(stamp, encoding="utf-8")
    SERVICE["last_done"] = datetime.now().strftime("%H:%M:%S")
    SERVICE["error"] = ""
    system.with_timeout(15, mox.file.remove, uri)


def diag_service_loop():
    while True:
        try:
            serve_diag_request()
        except Exception as exc:
            service_failed("診斷服務", repr(exc))
        service_stage("idle")
        time.sleep(6)


def send_diag_request(machine, stamp, mode):
    if not logs.safe_log_part(machine):
        return "bad machine"
    try:
        import moxing as mox
    except Exception as exc:
        return f"沒有 moxing：{exc!r}"
    path = panel_path("diag_request_out.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"request": stamp, "mode": mode, "full": mode == "full"}), encoding="utf-8")
    _value, error = system.with_timeout(12, mox.file.copy, str(path), f"{machines.OBS_MACHINES}/{machine}/diag_request.json")
    return error


def diag_run(stamp, mode, rows):
    own = machines.machine_id()
    for row in rows:
        if row["id"] == own:
            threading.Thread(target=write_diag, args=(stamp, mode, "" if mode == "data" else row.get("extra", "")), daemon=True).start()
        else:
            def send(row=row):
                error = send_diag_request(row["id"], stamp, mode)
                if error:
                    with DIAG_LOCK:
                        if DIAG["stamp"] == stamp:
                            DIAG["errors"][row["id"]] = "送不出去：" + error
            threading.Thread(target=send, daemon=True).start()


def start_diag(mode="short"):
    mode = mode if mode in MODES else "short"
    rows = diag_targets()
    if not rows:
        return 409, {"error": "清單裡沒有機器"}
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    with DIAG_LOCK:
        DIAG.update(stamp=stamp, mode=mode, at=time.time(), machines=rows, got={}, errors={})
    diag_run(stamp, mode, rows)
    return 202, {"stamp": stamp, "machines": [row.get("label") or row["id"] for row in rows]}


def panel_line(snap):
    panel = snap.get("panel") or {}
    if not panel:
        return "。那台面板的狀態裡沒有版本欄位，代表它跑的是 2026-12-07 15:30 之前的舊程式"
    text = f"。那台面板程式版本 {panel.get('head') or '?'}，啟動於 {panel.get('since') or '?'}，Python {panel.get('python') or '?'}"
    service = panel.get("diag")
    if service:
        if service.get("stage") not in (None, "", "idle") and int(service.get("busy_s") or 0) > 20:
            text += f"。診斷服務卡在「{service['stage']}」已 {service['busy_s']} 秒"
        if service.get("error"):
            text += f"。診斷服務最後錯誤（{service.get('error_at')}）：{service['error']}"
        if service.get("last_stamp"):
            text += f"。最後收到的請求 {service['last_stamp']}，答完於 {service.get('last_done') or '還沒答完'}"
    return text


def snapshot_line(snap):
    if not snap or not snap.get("time"):
        return "面板從沒收到過這台的狀態。"
    retrain = snap.get("retrain") or {}
    gpus = snap.get("gpus") or []
    util = " ".join(f"{gpu.get('util')}%" for gpu in gpus) or "沒有"
    try:
        ago = int((datetime.now() - datetime.strptime(str(snap.get("time")), "%Y-%m-%d %H:%M:%S")).total_seconds())
        seen = f"{snap.get('time')}（{ago} 秒前，面板每 10 秒回報一次）"
    except ValueError:
        seen = str(snap.get("time"))
    return (f"面板從 OBS 最後一次看到這台：{seen}，任務 {snap.get('job')}，"
            f"批量推理 done={retrain.get('done')} total={retrain.get('total')} failed={retrain.get('failed')}，GPU 利用率 {util}"
            + panel_line(snap))


def diag_fetch(row, stamp):
    """Return the finished report text for this request, or None."""
    own = machines.machine_id()
    if row["id"] == own:
        path = panel_path("diag.txt")
    else:
        try:
            import moxing as mox
        except Exception:
            return None
        path = panel_path("remote") / f"{row['id']}.diag.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        uri = f"{machines.OBS_MACHINES}/{row['id']}/diag.txt"
        found, error = system.with_timeout(10, logs.obs_exists, mox, uri)
        if error or found is False:
            return None
        _value, error = system.with_timeout(10, mox.file.copy, uri, str(path))
        if error:
            return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return text if text.startswith(f"request {stamp}\n") else None


def diag_view():
    with DIAG_LOCK:
        stamp = DIAG["stamp"]
        rows = list(DIAG["machines"])
        got = dict(DIAG["got"])
        errors = dict(DIAG["errors"])
        begun = DIAG["at"]
        mode = DIAG["mode"]
    if not stamp:
        return {"stamp": "", "text": "", "ready": [], "waiting": [], "done": True}
    snaps, _error = system.with_timeout(10, machines.remote_snapshots)
    by_id = {snap.get("id"): snap for snap in (snaps or machines.MACHINE_CACHE["rows"])}
    own = machines.machine_id()
    waited = int(time.time() - begun)
    ready, waiting, parts = [], [], []
    for row in rows:
        label = row.get("label") or row["id"]
        text = got.get(row["id"])
        if text is None:
            text = diag_fetch(row, stamp)
            if text is not None and mode == "data" and "面板機器編號" not in text:
                # An older panel answers every request with the normal diagnostic.
                errors[row["id"]] = "那台還是舊程式，回的是診斷不是數據報告。同步代碼並等它的面板重啟後再按一次"
                text = None
            if text is not None:
                with DIAG_LOCK:
                    if DIAG["stamp"] == stamp:
                        DIAG["got"][row["id"]] = text
        extra = row.get("extra") if mode != "data" else ""
        head = f"################ {label}（{row['id']}）{'  ' + extra if extra else ''}\n"
        if row["id"] != own:
            head += snapshot_line(by_id.get(row["id"])) + "\n"
        if text is None:
            waiting.append(label)
            reason = errors.get(row["id"]) or "還沒有回報（那台的面板要載入新程式才會回；也可能 OBS 或那台的面板卡住）"
            parts.append(head + f"已等 {waited} 秒。{reason}\n")
        else:
            ready.append(label)
            parts.append(head + text.split("\n", 2)[2] if text.count("\n") >= 2 else head + text)
    kind = {"short": "診斷　簡版", "full": "診斷　完整版", "data": "數據報告"}[mode]
    top = (f"YuE2 V100 {kind}　請求 {stamp}　收到 {len(ready)}/{len(rows)}　"
           f"面板在 {own}，現在 {datetime.now():%H:%M:%S}\n")
    return {"stamp": stamp, "text": top + "\n".join(parts), "ready": ready, "waiting": waiting,
            "done": not waiting}


def diag_block():
    data_button = "" if standalone() else '<button class="ghost" data-diag="data" type="button">數據報告</button>'
    return (
        '<details class="block" open data-fold="diag"><summary>診斷</summary>'
        '<p class="meter">向每台生成機收集 GPU、進程停在哪、生成進度、日誌和 OBS 連通，收齊後按複製，貼給 Agent。'
        '簡版約 10 KB 每台；完整版多日誌和進程棧。「數據報告」改問每台已生成多少首、檔案齊不齊，並附完成的歌曲 id。'
        '要等新程式的面板才會回，最長約 1 分鐘。</p>'
        '<div class="diag-bar"><button id="diag-run" data-diag="short" type="button">收集診斷</button>'
        '<button class="ghost" data-diag="full" type="button">完整版</button>'
        + data_button +
        '<button id="diag-copy" class="ghost" type="button">複製全部</button></div>'
        '<p id="diag-note" class="meter"></p>'
        '<textarea id="diag-text" readonly rows="12" style="width:100%;box-sizing:border-box;'
        'font:12px/1.4 ui-monospace,Menlo,Consolas,monospace;white-space:pre;overflow:auto"></textarea>'
        "</details>"
    )
