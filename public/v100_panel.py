"""Local status page for the V100. Bind to localhost and open it through an SSH tunnel.

Logs are written under /cache/yue2_panel/logs. Only the scripts listed below can be started.
"""
from __future__ import annotations

import html
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "public" / "panel_state.json"
FLOW_PATH = ROOT / "public" / "panel_flow.json"
QUESTION_PATH = ROOT / "public" / "panel_questions.json"
def data_root():
    chosen = os.environ.get("YUE2_DATA", "").strip()
    if chosen:
        return Path(chosen)
    if Path("/cache").is_dir():
        return Path("/cache")
    return Path("/public/sun")


def standalone():
    return os.environ.get("YUE2_STANDALONE", "").strip() in {"1", "true", "yes"}


def panel_dir():
    root = data_root()
    if root.is_dir():
        return root / "yue2_panel"
    return ROOT / "public"


def panel_path(name):
    return panel_dir() / name


LOG_DIR = panel_path("logs") if data_root().is_dir() else ROOT / "public" / "_panel_logs"
LOG_TAIL_BYTES = 64 * 1024
LOG_TAIL_LINES = 200
HOST = os.environ.get("YUE2_PANEL_HOST", "127.0.0.1")
PORT = int(os.environ.get("YUE2_PANEL_PORT", "8765"))

JOBS = {
    "transcribe7": {
        "title": "再轉 7 首",
        "detail": "只轉接下來 7 首並打成前綴，用來確認批量轉譜。不更新權重。",
        "script": "suno_batch7.py",
    },
    "abc_loss8": {
        "title": "計算 8 首樂譜損失",
        "detail": "載入一次 YuE2-3B，計算 000 到 007 的樂譜損失。不更新權重。",
        "script": "suno_abc_loss8.py",
    },
    "free004": {
        "title": "無譜生成第 004 首",
        "detail": "004 的樂譜損失最高，為 0.6875。只用它的歌詞和 style 生成，不餵 ABC。",
        "script": "suno_free_004.py",
    },
    "fit32_probe": {
        "title": "32GB 顯存探針",
        "detail": "只對最後一層做一次反向，印出峰值顯存。不更新權重，不寫進基模。",
        "script": "train_fit32_probe.py",
    },
    "fit32_update": {
        "title": "32GB 小更新",
        "detail": "對 000 到 007 各做一步，只更新最後一層。新權重存到 /cache/yue2_ckpts/fit32-suno8。",
        "script": "train_fit32.py",
    },
    "free004_fit32": {
        "title": "用新權重無譜生成 004",
        "detail": "用 fit32-suno8 的權重，只給第 004 首的歌詞和 style。輸出 suno_004_fit32。",
        "script": "suno_free_004_fit32.py",
    },
    "export_listen": {
        "title": "匯出對聽路徑",
        "detail": "只讀原曲和生成 mp3 的路徑與大小，不載入模型。",
        "script": "panel_export_listen.py",
    },
    "v9_one": {
        "title": "一首 v9 往返",
        "detail": "從 OBS 只拉 suno_cn_013117 track 0。用 v9 頭編碼，同一檔轉 SheetSage，再配 nar_lora_joint_v9 解回音頻。",
        "script": "suno12w_v9_one.py",
    },
    "sheetsage_12w": {
        "title": "四台分批轉譜",
        "detail": "四台閒置機器各 8 張 GPU、每張 4 個進程，按索引切成 4 份。已經上傳的 ABC 會跳過。按重跑會先停掉 34456 上的整份轉譜。語義那台不動。",
        "script": "suno12w_sheetsage.py",
    },
    "semantic_probe": {
        "title": "剩餘顯存語義測試",
        "detail": "只在最空的一張卡上，用剩餘顯存的七成，編碼 30 秒 v9 語義碼和 10 秒 VAE latent。不載入 3B，也不停轉譜。",
        "script": "suno12w_semantic_probe.py",
    },
    "semantic_12w": {
        "title": "34178 語義與 latent",
        "detail": "只在 34178 上抽。8 張 GPU 各兩個進程。四台閒置機器改去分批轉譜，不要在那邊按語義提取。",
        "script": "suno12w_semantic.py",
    },
    "copy_yue2_files": {
        "title": "新服務器複製 yue2_files",
        "detail": "在 34456 以外的五台生成機器（34178、39404、38337、33496、31134）同時執行 copy_files_from_s3_roma_sh.py，把 s3 的 yue2_files 複製到各台 /cache/yue2_files。/cache 被清空後用這個重新複製。",
        "script": "copy_files_from_s3_roma_sh.py",
        "at_root": True,
    },
    "retrain_50k": {
        "title": "五台批量推理 5 萬首",
        "detail": "除了 34456，其餘五台各生成 1 萬首，分別寫入 batch_00000、batch_10000、batch_20000、batch_30000、batch_40000。/cache 和 OBS 的路徑一樣，也和 H200 一樣：{audio、prompt、abc、token、latent、meta}/batch_XXXXX/batch_YYYYY，每個 batch_YYYYY 100 首。生成時只寫 /cache，不碰 OBS；該台 1 萬首生成完才一次過上傳到 OBS。重跑會先刪掉 /cache/yue2_retrain 裡所有舊輸出。34456 的轉譜不停。",
        "script": "yue2_retrain.py",
    },
    "h200_demo": {
        "title": "H200 跑通推理、轉譜、語義",
        "detail": "下載開源權重到這台的資料目錄，生成一首短歌，轉成 ABC，再抽出 v9 語義碼和 VAE latent。不連 S3。",
        "script": "h200_demo.py",
    },
}

LOCK = threading.Lock()
CURRENT = {"job": None, "log": None, "started": None, "exit": None, "finished_id": None, "proc": None, "pid": None, "side_job": None, "side_proc": None, "side_pid": None}
SHEETSAGE_PROGRESS = {"at": 0.0, "done": 0, "total": 116122, "failed": 0, "eta": "", "oldest": 0, "newest": 0}
SEMANTIC_PROGRESS = {"at": 0.0, "done": 0, "total": 116122, "failed": 0, "eta": "", "oldest": 0, "newest": 0}
REMOTE_COMMAND = {"action": "", "at": ""}
COPY_COMMAND = {}
COPY_ERROR = {"text": ""}
SEMANTIC_COMMAND = {}
SHEETSAGE_COMMAND = {}
RETRAIN_COMMAND = {}
RETRAIN_PROGRESS = {"at": 0.0, "done": 0, "total": 0, "failed": 0, "eta": "", "oldest": 0, "newest": 0, "uploaded": 0, "gpus": []}
PER_MACHINE_SONGS = 10000
RETRAIN_KEYS = ("done", "total", "failed", "eta", "oldest", "newest", "uploaded", "gpus")
START_HEAD = ""
RESTART = False
SERVER = None
QUIET_LOCK = threading.Lock()
QUIET = {"key": None, "line": None}


def git_text(args):
    try:
        completed = subprocess.run(
            ["git", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, check=False, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def h200_listen_pairs():
    """Finished base-vs-adapter pairs written by h200_listen_pairs.py, in pair order."""
    pairs = []
    folder = data_root() / "yue2_listen" / "pairs"
    try:
        records = sorted(folder.glob("*/done.json"))
    except OSError:
        return pairs
    for path in records:
        try:
            pairs.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    pairs.sort(key=lambda item: int(item.get("order") or 0))
    return pairs


def h200_listen_targets():
    rows = []
    for pair in h200_listen_pairs():
        order = int(pair.get("order") or 0)
        ident = str(pair.get("id") or "")
        rows.append((f"p{order:02d}a", f"第 {order} 對　基模　{ident}", Path(str(pair.get("base") or ""))))
        rows.append((f"p{order:02d}b", f"第 {order} 對　{pair.get('adapter_name') or '微調'}　{ident}",
                     Path(str(pair.get("adapter") or ""))))
    return tuple(rows)


def h200_listen_block():
    pairs = h200_listen_pairs()
    if not pairs:
        return ""
    name = html.escape(str(pairs[0].get("adapter_name") or "微調"))
    holdout = (pairs[0].get("adapter_holdout") or {}).get("all")
    loss = f"，留出損失 {holdout:.4f}（訓練前 3.2746）" if isinstance(holdout, (int, float)) else ""
    lines = "".join(
        '<p class="meter">第 {order} 對　{ident}　基模 {base:.1f} 秒　{name} {adapter:.1f} 秒　語義碼 {bt} → {at}{cut}</p>'.format(
            order=int(item.get("order") or 0), ident=html.escape(str(item.get("id") or "")),
            base=float(item.get("base_seconds") or 0), adapter=float(item.get("adapter_seconds") or 0),
            name=name, bt=item.get("base_tokens"), at=item.get("adapter_tokens"),
            cut="　已截斷" if item.get("adapter_truncated") else "",
        )
        for item in pairs
    )
    return (
        '<details class="block" open data-fold="listen"><summary>對聽</summary>'
        '<div class="listen-bar"><button id="view-mode" class="ghost" type="button">圖形：波形</button>'
        '<button id="spec-mode" class="ghost" type="button">寬度：等寬</button>'
        '<span class="meter" id="spec-note">每對的波形使用相同寬度</span></div>'
        f'<p class="meter">每對先播基模，再播 {name}。基模是生成 2000 首時留下的那一首；{name} 用同一個提示、'
        f"同一份樂譜和同一個種子，只把語義這一步換成微調後的權重{loss}。</p>"
        f'{lines}<div class="players" id="players">{render_players(artifact_rows())}</div>'
        "</details>"
    )


def listen_targets():
    if standalone():
        return h200_listen_targets()
    rows = []
    heard = narrative().get("listen_done") and narrative().get("fit32_listen_done")
    if not heard:
        pointer = Path("/cache/yue2_outputs/suno_prep/004/audio.path")
        original = Path(pointer.read_text(encoding="utf-8").strip()) if pointer.is_file() else pointer
        rows.extend((
            ("original", "004 原曲", original),
            ("base", "004 基模", Path("/cache/yue2_outputs/suno_free/suno_004_free/audio.mp3")),
            ("fit32", "004 新權重", Path("/cache/yue2_outputs/suno_free/suno_004_fit32/audio.mp3")),
        ))
    probe = Path("/cache/yue2_outputs/suno12w_one/suno_cn_013117_0")
    if (probe / "audio.mp3").is_file() or (probe / "source.mp3").is_file():
        rows.append(("v9src", "013117 原曲", probe / "source.mp3"))
        rows.append(("v9rt", "013117 v9 往返", probe / "audio.mp3"))
    return tuple(rows)


def artifact_rows():
    rows = []
    try:
        targets = listen_targets()
    except OSError:
        targets = ()
    for audio_id, label, path in targets:
        try:
            exists = path.is_file()
            size = path.stat().st_size if exists else 0
        except OSError:
            exists, size = False, 0
        rows.append({
            "id": audio_id,
            "label": label,
            "path": str(path),
            "exists": exists,
            "bytes": size,
        })
    return rows


def narrative():
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"updated": "", "progress": [], "next": []}


def annotate_flow(flow):
    stages = flow.get("stages") or []
    flow["done"] = sum(1 for stage in stages if stage.get("status") == "done")
    flow["total"] = len(stages)
    current = next((stage for stage in stages if stage.get("status") == "current"), None)
    flow["current_title"] = current.get("title") if current else ""
    flow["current_next"] = (current.get("next") or []) if current else []
    return flow


def flow_payload():
    try:
        data = json.loads(FLOW_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {"flows": []}
    flows = data.get("flows")
    if not flows and data.get("stages"):
        flows = [data]
    data["flows"] = [annotate_flow(flow) for flow in flows or []]
    data["current_next"] = []
    for flow in data["flows"]:
        if flow.get("current_next"):
            data["current_next"] = flow["current_next"]
            break
    return data


def question_payload():
    try:
        return json.loads(QUESTION_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"intro": "", "questions": []}


def log_entries():
    rows = []
    if LOG_DIR.is_dir():
        files = [path for path in LOG_DIR.glob("*.log") if path.is_file()]
        files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        for path in files[:8]:
            rows.append(log_entry(path))
    panel_log = panel_path("panel.log")
    if panel_log.is_file():
        rows.append(log_entry(panel_log, "panel.log"))
    return rows


def log_entry(path, name=None):
    stat = path.stat()
    return {
        "name": name or path.name,
        "bytes": stat.st_size,
        "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
    }


def local_log_rows():
    local = []
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    files = [path for path in LOG_DIR.glob("*.log") if path.is_file()]
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    for path in files[:12]:
        local.append(log_entry(path))
    return local


def log_rows():
    return local_log_rows()


def remote_log_rows():
    remote = []
    for snap in remote_snapshots():
        label = str(snap.get("label") or "")
        machine = str(snap.get("id") or "")
        if "34178" not in label and "34178" not in machine:
            continue
        if not safe_log_part(machine):
            continue
        for row in (snap.get("logs") or [])[:8]:
            filename = str(row.get("name") or "")
            if not safe_log_part(filename):
                continue
            remote.append({
                "name": f"remote:{machine}:{filename}",
                "bytes": int(row.get("bytes") or 0),
                "mtime": row.get("mtime") or "",
            })
    return remote


def obs_exists(mox, uri):
    for name in ("exists", "file_exists"):
        probe = getattr(mox.file, name, None)
        if probe is None:
            continue
        try:
            return bool(probe(uri))
        except Exception:
            return False
    return None


def safe_log_part(name):
    text = str(name or "")
    return bool(text) and text not in (".", "..") and "/" not in text and "\\" not in text and ".." not in text


LOG_UPLOAD_STAMP = {}


def upload_log_files(mox, machine, entries):
    uploaded = []
    for entry in entries[:6]:
        filename = entry["name"]
        if not safe_log_part(filename):
            continue
        source = panel_path("panel.log") if filename == "panel.log" else LOG_DIR / filename
        if not source.is_file():
            continue
        sig = str(source.stat().st_size)
        key = machine + "/" + filename
        try:
            if LOG_UPLOAD_STAMP.get(key) != sig:
                mox.file.copy(str(source), f"{OBS_MACHINES}/{machine}/logs/{filename}")
                LOG_UPLOAD_STAMP[key] = sig
            uploaded.append(entry)
        except Exception:
            continue
    return uploaded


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
        return local_log_rows()
    machine = str(snapshot.get("id") or "")
    if not safe_log_part(machine):
        return []
    rows = []
    for row in (snapshot.get("logs") or [])[:8]:
        filename = str(row.get("name") or "")
        if not safe_log_part(filename):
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
        "sheetsage_12w": "批量轉譜",
        "semantic_probe": "語義測試",
        "semantic_12w": "語義與 latent",
        "copy_yue2_files": "複製權重",
        "retrain_50k": "批量推理",
        "尚未回報": "尚未回報",
    }.get(job, job)
    stamp = snapshot.get("time") or ""
    mark = job + "|" + stamp + "|" + ",".join(
        f'{gpu.get("index")}:{gpu.get("memory_used")}:{gpu.get("util")}' for gpu in gpus)
    label = catalog.get("label") or snapshot.get("label") or snapshot.get("id") or "machine"
    if gpus:
        gpu_html = render_gpus(gpus)
    elif local:
        gpu_html = '<p class="meter">沒有讀到 nvidia-smi</p>'
    else:
        gpu_html = '<p class="meter">尚未回報</p>'
    retrain = snapshot.get("retrain") or {}
    return {
        "id": snapshot.get("id") or catalog.get("id") or "local",
        "prog_html": render_gpu_progress(gpus, retrain, catalog),
        "prog_note": progress_note(retrain, catalog),
        "has_prog": not standalone(),
        "label": label,
        "name": catalog.get("name") or label,
        "ssh": catalog.get("ssh") or "",
        "port": catalog.get("port") or "",
        "role": catalog.get("role") or "",
        "local": local,
        "mark": mark,
        "html": gpu_html,
        "logs": machine_logs(snapshot, local),
        "log": snapshot.get("log") or "",
        "note": f"{label}  {stamp}  {job_label}",
        "job_label": job_label,
        "job": job,
    }


def local_snapshot():
    mid = machine_id()
    labels = {row["id"]: row.get("label") or row["id"] for row in machine_catalog()}
    return {
        "id": mid,
        "label": labels.get(mid) or ("本機" if mid == "local" else mid),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "job": observed_job() or "idle",
        "log": (CURRENT.get("log") or ""),
        "gpus": gpu_rows(),
        "semantic": semantic_progress(),
        "sheetsage": sheetsage_progress(),
        "retrain": retrain_progress(),
        "semantic_done": semantic_batch_done(),
        "logs": log_entries(),
    }


def publish_machine_loop():
    while True:
        try:
            if not data_root().is_dir():
                time.sleep(10)
                continue
            if not standalone():
                apply_remote_command()
            snap = local_snapshot()
            path = panel_path("status.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            if standalone():
                path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            else:
                try:
                    import moxing as mox
                    snap["logs"] = upload_log_files(mox, snap["id"], snap.get("logs") or [])
                    path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
                    mox.file.copy(str(path), f"{OBS_MACHINES}/{snap['id']}/status.json")
                except Exception:
                    path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        time.sleep(10)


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


def machine_views():
    catalog = machine_catalog()
    local = local_snapshot()
    remotes = {snap.get("id"): snap for snap in remote_snapshots()}
    known = {row["id"] for row in catalog}
    views = []
    if local["id"] not in known:
        views.append(machine_record(local, {
            "id": local["id"],
            "label": local.get("label") or "本機",
            "name": local.get("label") or "本機",
            "ssh": "",
            "port": "",
            "role": "",
        }, local=True))
    for row in catalog:
        if row["id"] == local["id"]:
            views.append(machine_record(local, row, local=True))
            continue
        snap = remotes.get(row["id"]) or {
            "id": row["id"],
            "label": row.get("label") or row["id"],
            "gpus": [],
            "job": "尚未回報",
            "time": "",
            "logs": [],
        }
        views.append(machine_record(snap, row, local=False))
    return views


def status_payload():
    try:
        job_id = observed_job()
        with LOCK:
            owned = CURRENT["job"]
            finished_id = CURRENT.get("finished_id")
            finished_exit = CURRENT["exit"]
            finished_log = CURRENT["log"]
            side_job = CURRENT.get("side_job")
            running = None
            if job_id and owned:
                running = {
                    "id": owned,
                    "log": CURRENT["log"],
                    "started": CURRENT["started"],
                    "exit": CURRENT["exit"],
                }
            elif job_id:
                running = {"id": job_id, "log": None, "started": None, "exit": None}
        dirty = [line for line in git_text(["status", "--porcelain"]).splitlines() if line.strip()]
        task_html, visible_jobs = pipeline_view()
        sync_head, sync_steps = sync_parts()
        tree_html, tree_mark, tree_count = code_tree()
        return {
            "branch": git_text(["rev-parse", "--abbrev-ref", "HEAD"]) or "unknown",
            "head": git_text(["rev-parse", "--short", "HEAD"]) or "unknown",
            "head_full": git_text(["rev-parse", "HEAD"]),
            "dirty_count": len(dirty),
            "artifacts": artifact_rows(),
            "narrative": narrative(),
            "flow": flow_payload(),
            "questions": question_payload(),
            "jobs": [{"id": key, **{name: value[name] for name in ("title", "detail")}} for key, value in JOBS.items()],
            "running": running,
            "side": {"id": side_job} if side_job else None,
            "machines": machine_views(),
            "logs": local_log_rows(),
            "remote_logs": remote_log_rows(),
            "log_label": {row["id"]: row.get("label") or row["id"] for row in machine_catalog()}.get(machine_id()) or machine_id(),
            "task_html": task_html,
            "gpu_html": render_gpus(gpu_rows()),
            "jobs_html": render_jobs(visible_jobs),
            "sync_head": sync_head,
            "sync_steps": sync_steps,
            "sync_state": str(sync_record().get("state") or ""),
            "tree_html": tree_html,
            "tree_mark": tree_mark,
            "tree_count": tree_count,
            "run_detail": run_detail(),
            "replies": [
                {"time": item.get("time") or "", "html": item.get("html") or ""}
                for item in reply_history()
            ],
            "sheetsage": sheetsage_view(),
            "semantic": semantic_view(),
            "retrain": retrain_view(),
            "semantic_request": REMOTE_COMMAND["action"],
            "semantic_requests": semantic_request_view(),
            "semantic_note": semantic_note(),
            "sheetsage_requests": sheetsage_request_view(),
            "sheetsage_note": sheetsage_note(),
            "retrain_requests": retrain_request_view(),
            "retrain_note": "",
            "h200_run": h200_run_view() if standalone() else None,
            "worker_logs": h200_worker_logs(),
            "copy_requests": copy_request_view(),
            "copy_note": copy_note(),
            "finished_job": None if running else finished_id,
            "finished_title": "" if running else (JOBS.get(finished_id) or {}).get("title", ""),
            "finished_exit": None if running else finished_exit,
            "finished_log": finished_log or "",
            "show_copy_log": copy_log_visible(),
        }
    except Exception as exc:
        return {
            "branch": "error",
            "head": type(exc).__name__,
            "head_full": "",
            "dirty_count": 0,
            "artifacts": [],
            "narrative": {"progress": [str(exc)], "next": []},
            "flow": {"flows": [], "current_next": []},
            "questions": {"intro": "", "questions": []},
            "jobs": [],
            "running": None,
            "side": None,
            "machines": [],
            "logs": [],
            "remote_logs": [],
            "log_label": "",
            "task_html": "",
            "gpu_html": "",
            "jobs_html": "",
            "sync_head": "",
            "sync_steps": "",
            "sync_state": "",
            "tree_html": "",
            "tree_mark": "",
            "tree_count": "",
            "run_detail": "",
            "sheetsage": None,
            "semantic": None,
            "finished_job": None,
            "finished_title": "",
            "finished_exit": None,
            "finished_log": "",
            "show_copy_log": False,
            "live": "",
            "error": f"{type(exc).__name__}: {exc}",
        }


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
    for line in (read_log(log_name) or "").splitlines():
        line = line.strip()
        if not line or line.startswith("job "):
            continue
        latest = brief_progress(line)
    if not latest:
        return f"正在跑 {job}"
    return f"正在跑 {job}　{latest}"


def resolve_log_path(name):
    if not name:
        return None
    if name.startswith("remote:"):
        parts = name.split(":", 2)
        if len(parts) != 3 or not safe_log_part(parts[1]) or not safe_log_part(parts[2]):
            return None
        machine, filename = parts[1], parts[2]
        target = panel_path("remote/logs") / machine / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        uri = f"{OBS_MACHINES}/{machine}/logs/{filename}"
        try:
            import moxing as mox
            exists = obs_exists(mox, uri)
            if exists is not False:
                mox.file.copy(uri, str(target))
        except Exception:
            pass
        return target if target.is_file() else None
    if name == "panel.log":
        panel_log = panel_path("panel.log")
        return panel_log if panel_log.is_file() else None
    target = LOG_DIR / Path(name).name
    if target.suffix != ".log" or not target.is_file():
        return None
    return target


def read_log_file(target):
    if not target.is_file():
        return None
    size = target.stat().st_size
    with target.open("rb") as handle:
        if size > LOG_TAIL_BYTES:
            handle.seek(size - LOG_TAIL_BYTES)
            raw = handle.read()
            cut = raw.find(b"\n")
            if cut >= 0:
                raw = raw[cut + 1:]
            truncated = True
        else:
            raw = handle.read()
            truncated = False
    lines = raw.decode("utf-8", errors="replace").splitlines()
    if len(lines) > LOG_TAIL_LINES:
        lines = lines[-LOG_TAIL_LINES:]
        truncated = True
    return {
        "text": "\n".join(lines),
        "bytes": size,
        "lines": len(lines),
        "truncated": truncated,
    }


def read_log_view(name):
    target = resolve_log_path(name)
    if target is None:
        return None
    return read_log_file(target)


def full_log_payload(name):
    target = resolve_log_path(name)
    if target is None:
        return None
    lines = 0
    with target.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            lines += chunk.count(b"\n")
    if lines > 10000:
        return {"lines": lines, "too_big": True}
    text = target.read_text(encoding="utf-8", errors="replace")
    if lines == 0 and text:
        lines = text.count("\n") + (0 if text.endswith("\n") else 1)
    return {"lines": lines, "too_big": False, "text": text}


def read_log(name):
    view = read_log_view(name)
    if view is None:
        return None
    return view["text"]


def gpu_rows():
    try:
        completed = subprocess.run(
            ["/usr/bin/nvidia-smi", "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    rows = []
    for line in completed.stdout.splitlines():
        parts = [item.strip() for item in line.split(",")]
        if len(parts) < 5:
            continue
        rows.append({
            "index": parts[0], "name": parts[1],
            "memory_used": parts[2], "memory_total": parts[3], "util": parts[4],
        })
    return rows


def task_summary():
    with LOCK:
        job = CURRENT["job"]
        log_name = CURRENT["log"]
        started = CURRENT["started"]
        exit_code = CURRENT["exit"]
    logs = log_rows()
    if not log_name and logs:
        log_name = logs[0]["name"]
    text = read_log(log_name) or ""
    lines = text.splitlines()
    ready = [line for line in lines if line.startswith("ready=")]
    stage = next((line for line in reversed(lines) if line.startswith("stage ")), "")
    done_line = next((line for line in reversed(lines) if line.startswith("batch7_done=")), "")
    if job:
        head = f"狀態：進行中 {job}"
        if started:
            head += f"，開始於 {started}"
    elif done_line:
        head = f"狀態：已完成 {done_line}。請立刻按「複製完整日誌」。"
    elif exit_code not in (None, 0):
        head = f"狀態：失敗 exit={exit_code}。請複製下方日誌。"
    elif log_name:
        head = "狀態：閒置。最近一次日誌在下方。"
    else:
        head = "狀態：閒置"
    parts = [head]
    if ready:
        parts.append(f"已打包 {len(ready)} 首，最後 {ready[-1]}")
    if stage and job:
        parts.append(f"最新步驟 {stage}")
    if log_name:
        parts.append(f"日誌 {log_name}")
    return "\n".join(parts)


def live_text():
    lines = [task_summary(), ""]
    gpus = gpu_rows()
    if not gpus:
        lines.append("GPU：沒有讀到 nvidia-smi")
    for gpu in gpus:
        lines.append(
            f"GPU {gpu['index']} {gpu['name']}  顯存 {gpu['memory_used']}/{gpu['memory_total']} MiB  利用率 {gpu['util']}%"
        )
    return "\n".join(lines)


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
    for snap in remote_snapshots():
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
    for snap in remote_snapshots():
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
    for snap in remote_snapshots():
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


def script_path(job):
    name = job["script"]
    if job.get("at_root"):
        return ROOT / name
    return ROOT / "public" / name


def named_pids(script_name):
    try:
        completed = subprocess.run(
            ["pgrep", "-f", script_name],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=2, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [int(line) for line in completed.stdout.splitlines() if line.strip().isdigit()]


def sheetsage_pids():
    return named_pids("[s]uno12w_sheetsage.py")


def semantic_pids():
    return named_pids("[s]uno12w_semantic.py")


def copy_pids():
    return named_pids("[c]opy_files_from_s3_roma_sh.py")


def retrain_pids():
    return named_pids("[y]ue2_retrain.py")


def pids_for(label):
    if label == "sheetsage_12w":
        return sheetsage_pids()
    if label == "semantic_12w":
        return semantic_pids()
    if label == "copy_yue2_files":
        return copy_pids()
    if label == "retrain_50k":
        return retrain_pids()
    return []


def kill_named(pids, label):
    for child in pids:
        try:
            os.kill(child, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(20):
        if not pids_for(label):
            break
        time.sleep(0.25)
    for child in pids_for(label):
        try:
            os.kill(child, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return 200, {"stopped": label}


def observed_job():
    with LOCK:
        job = CURRENT["job"]
    if job:
        return job
    if sheetsage_pids():
        return "sheetsage_12w"
    if semantic_pids():
        return "semantic_12w"
    if copy_pids():
        return "copy_yue2_files"
    if retrain_pids():
        return "retrain_50k"
    return None


def watch_git():
    global RESTART
    while True:
        time.sleep(3)
        with LOCK:
            busy = CURRENT["job"] is not None
        if busy or sheetsage_pids() or semantic_pids() or copy_pids() or retrain_pids() or not START_HEAD:
            continue
        head = git_text(["rev-parse", "HEAD"])
        if head and head != START_HEAD:
            print("git moved, restarting panel", flush=True)
            RESTART = True
            if SERVER is not None:
                SERVER.shutdown()
            return


def run_job(job_id, log_name, args=None):
    job = JOBS[job_id]
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name
    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    env["PYTHONUNBUFFERED"] = "1"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    command = [sys.executable, str(script_path(job))]
    if args:
        command.extend(str(item) for item in args)
    with log_path.open("w", encoding="utf-8") as handle:
        handle.write(f"job {job_id}\n")
        if args:
            handle.write("args " + " ".join(str(item) for item in args) + "\n")
        handle.flush()
        proc = subprocess.Popen(
            command,
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT,
            start_new_session=True)
        with LOCK:
            CURRENT["proc"] = proc
            CURRENT["pid"] = proc.pid
        code = proc.wait()
    with LOCK:
        if CURRENT.get("pid") == proc.pid:
            CURRENT["exit"] = code
            CURRENT["finished_id"] = job_id
            CURRENT["proc"] = None
            CURRENT["pid"] = None
            if CURRENT["log"] == log_name:
                CURRENT["job"] = None


def h200_retrain_pids():
    return named_pids("[h]200_retrain")


def stop_h200_retrain():
    pids = h200_retrain_pids()
    groups = set()
    for pid in pids:
        try:
            groups.add(os.getpgid(pid))
        except ProcessLookupError:
            continue
    for pgid in groups:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(20):
        if not h200_retrain_pids():
            break
        time.sleep(0.25)
    for pid in h200_retrain_pids():
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    return 200, {"stopped": "h200_retrain"}


def stop_job():
    if h200_retrain_pids():
        return stop_h200_retrain()
    with LOCK:
        proc = CURRENT.get("proc")
        pid = CURRENT.get("pid")
        job = CURRENT.get("job")
    if proc is None or pid is None:
        if semantic_pids() and not sheetsage_pids() and not copy_pids():
            return kill_named(semantic_pids(), "semantic_12w")
        if copy_pids() and not sheetsage_pids():
            return kill_named(copy_pids(), "copy_yue2_files")
        if retrain_pids():
            return kill_named(retrain_pids(), "retrain_50k")
        pids = sheetsage_pids()
        if not pids:
            return 409, {"error": "no job"}
        return kill_named(pids, "sheetsage_12w")
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)
    with LOCK:
        if CURRENT.get("pid") == pid:
            CURRENT["exit"] = proc.returncode
            CURRENT["finished_id"] = job
            CURRENT["proc"] = None
            CURRENT["pid"] = None
            CURRENT["job"] = None
    return 200, {"stopped": job}


def run_side(job_id, log_name):
    job = JOBS[job_id]
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name
    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    env["PYTHONUNBUFFERED"] = "1"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    with log_path.open("w", encoding="utf-8") as handle:
        handle.write(f"job {job_id}\n")
        handle.flush()
        proc = subprocess.Popen(
            [sys.executable, str(script_path(job))],
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT,
            start_new_session=True)
        with LOCK:
            CURRENT["side_proc"] = proc
            CURRENT["side_pid"] = proc.pid
        code = proc.wait()
    with LOCK:
        if CURRENT.get("side_pid") == proc.pid:
            CURRENT["side_proc"] = None
            CURRENT["side_pid"] = None
            CURRENT["side_job"] = None
            CURRENT["side_exit"] = code


def start_side(job_id):
    with LOCK:
        if CURRENT.get("side_job"):
            return 409, {"error": "side job is already running", "job": CURRENT["side_job"]}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_{job_id}.log"
        CURRENT["side_job"] = job_id
        CURRENT["side_log"] = log_name
        CURRENT["side_exit"] = None
    threading.Thread(target=run_side, args=(job_id, log_name), daemon=True).start()
    return 202, {"started": job_id, "log": log_name}


def stop_side():
    with LOCK:
        proc = CURRENT.get("side_proc")
        pid = CURRENT.get("side_pid")
    if proc is None or pid is None:
        with LOCK:
            CURRENT["side_job"] = None
        return 200, {"stopped": "semantic_probe"}
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)
    with LOCK:
        if CURRENT.get("side_pid") == pid:
            CURRENT["side_proc"] = None
            CURRENT["side_pid"] = None
            CURRENT["side_job"] = None
    return 200, {"stopped": "semantic_probe"}


def spare_rows():
    return [row for row in machine_catalog() if row.get("role") == "spare"]


def is_spare(mid=None):
    mid = mid or machine_id()
    return any(row["id"] == mid for row in spare_rows())


def extractor_rows():
    return [row for row in machine_catalog() if row.get("role") == "semantic"]


def transcribe_rows():
    return spare_rows()


def shard_file():
    return panel_path("semantic_shard.txt")


def current_shard():
    try:
        return shard_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def send_remote_command(action, job="semantic_12w", machine="node-34178", extra=None):
    if not Path("/cache").is_dir():
        return 409, {"error": "這台沒有 /cache，送不出去"}
    if not safe_log_part(machine):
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
        mox.file.copy(str(path), f"{OBS_MACHINES}/{machine}/command.json")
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


def fan_copy(action):
    rows = copy_rows()
    if not rows:
        COPY_ERROR["text"] = "清單裡沒有要複製的服務器"
        return 409, {"error": COPY_ERROR["text"]}
    failed = []
    for row in rows:
        code, _payload = send_remote_command(action, "copy_yue2_files", row["id"])
        if code >= 400:
            failed.append(row["name"])
    if failed and len(failed) == len(rows):
        COPY_ERROR["text"] = "送不到新服務器：" + "、".join(failed)
        return 502, {"error": COPY_ERROR["text"]}
    COPY_ERROR["text"] = ""
    names = [row["name"] for row in rows if row["name"] not in failed]
    return 202, {"action": action, "job": "copy_yue2_files", "machines": names, "failed": failed}


def fan_copy_all():
    """One click: run copy_files_from_s3_roma_sh.py on every machine in the list, this one included."""
    if standalone():
        return 409, {"error": "這個按鈕只在 V100 面板上用"}
    rows = machine_catalog()
    if not rows:
        return 409, {"error": "清單裡沒有服務器"}
    here = machine_id()
    started, already, failed = [], [], []
    for row in rows:
        name = row.get("label") or row.get("name") or row["id"]
        if row["id"] == here:
            code, payload = start_copy_local()
            if code < 400:
                started.append(name)
            elif str(payload.get("error", "")).startswith("copy is already running"):
                already.append(name)
            else:
                failed.append(f"{name}（{payload.get('job') or payload.get('error') or code}）")
            continue
        code, payload = send_remote_command("start", "copy_yue2_files", row["id"])
        if code < 400:
            started.append(name)
        else:
            failed.append(f"{name}（{payload.get('error') or code}）")
    parts = []
    if started:
        parts.append("已送到 " + "、".join(started) + "，約 10 秒內開始")
    if already:
        parts.append("已在複製：" + "、".join(already))
    if failed:
        parts.append("沒送成功：" + "、".join(failed))
    note = "。".join(parts)
    COPY_ERROR["text"] = "" if started or already else note
    if not started and not already:
        return 502, {"error": note}
    return 202, {"job": "copy_yue2_files", "machines": started, "already": already, "failed": failed, "note": note}


def copy_note():
    running = []
    for snap in remote_snapshots():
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
    for snap in remote_snapshots():
        if snap.get("job") == "semantic_12w":
            SEMANTIC_COMMAND.pop(snap.get("id"), None)
    if observed_job() == "semantic_12w":
        SEMANTIC_COMMAND.pop(machine_id(), None)
    return dict(SEMANTIC_COMMAND)


def semantic_fleet():
    snaps = {snap.get("id"): snap for snap in remote_snapshots()}
    mid = machine_id()
    running, pending, idle = [], [], []
    for row in extractor_rows():
        if row["id"] == mid:
            job = observed_job() or "idle"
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
    for snap in remote_snapshots():
        if snap.get("job") == "sheetsage_12w":
            SHEETSAGE_COMMAND.pop(snap.get("id"), None)
    if observed_job() == "sheetsage_12w":
        SHEETSAGE_COMMAND.pop(machine_id(), None)
    return dict(SHEETSAGE_COMMAND)


def sheetsage_fleet():
    snaps = {snap.get("id"): snap for snap in remote_snapshots()}
    mid = machine_id()
    running, pending, idle = [], [], []
    for row in transcribe_rows():
        if row["id"] == mid:
            job = observed_job() or "idle"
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
        observed_job() == "sheetsage_12w" or bool(sheetsage_pids())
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


def stop_semantic_local():
    with LOCK:
        job = CURRENT.get("job")
        proc = CURRENT.get("proc") if job == "semantic_12w" else None
        pid = CURRENT.get("pid") if job == "semantic_12w" else None
    if proc is not None and pid is not None:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)
        with LOCK:
            if CURRENT.get("pid") == pid:
                CURRENT["exit"] = proc.returncode
                CURRENT["finished_id"] = "semantic_12w"
                CURRENT["proc"] = None
                CURRENT["pid"] = None
                CURRENT["job"] = None
        return 200, {"stopped": "semantic_12w"}
    if semantic_pids():
        return kill_named(semantic_pids(), "semantic_12w")
    return 200, {"stopped": "semantic_12w"}


def apply_remote_command():
    mid = machine_id()
    if standalone() or not data_root().is_dir() or not safe_log_part(mid):
        return
    try:
        import moxing as mox
    except Exception:
        return
    local = panel_path("command.json")
    command_uri = f"{OBS_MACHINES}/{mid}/command.json"
    try:
        exists = obs_exists(mox, command_uri)
        if exists is False:
            return
        mox.file.copy(command_uri, str(local))
        payload = json.loads(local.read_text(encoding="utf-8"))
    except Exception:
        return
    stamp = str(payload.get("time") or "")
    seen_path = panel_path("command_seen.txt")
    if not stamp or (seen_path.is_file() and seen_path.read_text(encoding="utf-8").strip() == stamp):
        return
    action = payload.get("action")
    job = str(payload.get("job") or "semantic_12w")
    if job == "copy_yue2_files":
        if action == "start" and observed_job() != "copy_yue2_files" and not copy_pids():
            start_copy_local()
        elif action == "stop":
            stop_copy_local()
        elif action == "rerun":
            stop_copy_local()
            start_copy_local()
    elif job == "sheetsage_12w":
        if "34178" not in mid and not semantic_pids():
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 1)
            apply_sheetsage_local(action, shard, shards)
    elif job == "retrain_50k":
        if "34456" not in mid:
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 5)
            fresh = bool(payload.get("fresh")) or action == "rerun"
            apply_retrain_local(action, shard, shards, fresh)
    elif job == "semantic_12w":
        if not sheetsage_pids() and "34456" not in mid:
            shard = int(payload.get("shard") or 0)
            shards = int(payload.get("shards") or 1)
            apply_semantic_local(action, shard, shards)
    else:
        return
    seen_path.write_text(stamp, encoding="utf-8")
    try:
        mox.file.remove(command_uri)
    except Exception:
        pass


DIAG = {"stamp": "", "full": False, "at": 0.0, "machines": [], "got": {}, "errors": {}}
DIAG_LOCK = threading.Lock()


def with_timeout(seconds, func, *args):
    """Run func in a thread. OBS calls can hang; the page must not."""
    box = {}

    def work():
        try:
            box["value"] = func(*args)
        except Exception as exc:
            box["error"] = repr(exc)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        return None, f"超過 {seconds} 秒沒有回應"
    return box.get("value"), box.get("error", "")


def diag_targets():
    rows = [dict(row) for row in retrain_rows()]
    own = machine_id()
    if own not in {row["id"] for row in rows}:
        labels = {row["id"]: row.get("label") or row["id"] for row in machine_catalog()}
        label = labels.get(own) or own
        rows.insert(0, {"id": own, "label": label, "name": label, "extra": "這台不參與 5 萬首生成，只是順便看。"})
    return rows


def diag_report(full, note=""):
    import v100_diag
    labels = {row["id"]: row.get("label") or row["id"] for row in machine_catalog()}
    mid = machine_id()
    if standalone():
        root = data_root() / "yue2_retrain"
        logs = root / "logs"
    else:
        root = data_root() / "yue2_retrain"
        logs = LOG_DIR
    return v100_diag.collect(
        root=root, logs=logs, panel_log=panel_path("panel.log"), obs=not standalone(), full=full,
        machine=f"{labels.get(mid) or mid}（{mid}）", note=note, status_path=panel_path("status.json"))


def write_diag(stamp, full, note=""):
    try:
        text = diag_report(full, note)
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


def serve_diag_request():
    """Answer one diagnostic request from OBS. Own thread, so a stuck status loop does not block it."""
    if standalone() or not data_root().is_dir():
        return
    mid = machine_id()
    if not safe_log_part(mid):
        return
    try:
        import moxing as mox
    except Exception:
        return
    uri = f"{OBS_MACHINES}/{mid}/diag_request.json"
    if obs_exists(mox, uri) is False:
        return
    local = panel_path("diag_request.json")
    mox.file.copy(uri, str(local))
    payload = json.loads(local.read_text(encoding="utf-8"))
    stamp = str(payload.get("request") or "")
    seen = panel_path("diag_seen.txt")
    if not stamp or (seen.is_file() and seen.read_text(encoding="utf-8").strip() == stamp):
        return
    seen.write_text(stamp, encoding="utf-8")
    try:
        mox.file.remove(uri)
    except Exception:
        pass
    path = write_diag(stamp, bool(payload.get("full")))
    mox.file.copy(str(path), f"{OBS_MACHINES}/{mid}/diag.txt")


def diag_service_loop():
    while True:
        try:
            serve_diag_request()
        except Exception:
            pass
        time.sleep(6)


def send_diag_request(machine, stamp, full):
    if not safe_log_part(machine):
        return "bad machine"
    try:
        import moxing as mox
    except Exception as exc:
        return f"沒有 moxing：{exc!r}"
    path = panel_path("diag_request_out.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"request": stamp, "full": bool(full)}), encoding="utf-8")
    _value, error = with_timeout(12, mox.file.copy, str(path), f"{OBS_MACHINES}/{machine}/diag_request.json")
    return error


def diag_run(stamp, full, rows):
    own = machine_id()
    for row in rows:
        if row["id"] == own:
            threading.Thread(target=write_diag, args=(stamp, full, row.get("extra", "")), daemon=True).start()
        else:
            def send(row=row):
                error = send_diag_request(row["id"], stamp, full)
                if error:
                    with DIAG_LOCK:
                        if DIAG["stamp"] == stamp:
                            DIAG["errors"][row["id"]] = "送不出去：" + error
            threading.Thread(target=send, daemon=True).start()


def start_diag(full=False):
    rows = diag_targets()
    if not rows:
        return 409, {"error": "清單裡沒有機器"}
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    with DIAG_LOCK:
        DIAG.update(stamp=stamp, full=bool(full), at=time.time(), machines=rows, got={}, errors={})
    diag_run(stamp, full, rows)
    return 202, {"stamp": stamp, "machines": [row.get("label") or row["id"] for row in rows]}


def snapshot_line(snap):
    if not snap or not snap.get("time"):
        return "面板從沒收到過這台的狀態。"
    retrain = snap.get("retrain") or {}
    gpus = snap.get("gpus") or []
    util = " ".join(f"{gpu.get('util')}%" for gpu in gpus) or "沒有"
    return (f"面板從 OBS 最後一次看到這台：{snap.get('time')}，任務 {snap.get('job')}，"
            f"批量推理 done={retrain.get('done')} total={retrain.get('total')} failed={retrain.get('failed')}，GPU 利用率 {util}")


def diag_fetch(row, stamp):
    """Return the finished report text for this request, or None."""
    own = machine_id()
    if row["id"] == own:
        path = panel_path("diag.txt")
    else:
        try:
            import moxing as mox
        except Exception:
            return None
        path = panel_path("remote") / f"{row['id']}.diag.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        uri = f"{OBS_MACHINES}/{row['id']}/diag.txt"
        found, error = with_timeout(10, obs_exists, mox, uri)
        if error or found is False:
            return None
        _value, error = with_timeout(10, mox.file.copy, uri, str(path))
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
        full = DIAG["full"]
    if not stamp:
        return {"stamp": "", "text": "", "ready": [], "waiting": [], "done": True}
    snaps, _error = with_timeout(10, remote_snapshots)
    by_id = {snap.get("id"): snap for snap in (snaps or MACHINE_CACHE["rows"])}
    own = machine_id()
    waited = int(time.time() - begun)
    ready, waiting, parts = [], [], []
    for row in rows:
        label = row.get("label") or row["id"]
        text = got.get(row["id"])
        if text is None:
            text = diag_fetch(row, stamp)
            if text is not None:
                with DIAG_LOCK:
                    if DIAG["stamp"] == stamp:
                        DIAG["got"][row["id"]] = text
        head = f"################ {label}（{row['id']}）{'  ' + row['extra'] if row.get('extra') else ''}\n"
        if row["id"] != own:
            head += snapshot_line(by_id.get(row["id"])) + "\n"
        if text is None:
            waiting.append(label)
            reason = errors.get(row["id"]) or "還沒有回報（那台的面板要載入新程式才會回；也可能 OBS 或那台的面板卡住）"
            parts.append(head + f"已等 {waited} 秒。{reason}\n")
        else:
            ready.append(label)
            parts.append(head + text.split("\n", 2)[2] if text.count("\n") >= 2 else head + text)
    top = (f"YuE2 V100 診斷　請求 {stamp}　{'完整版' if full else '簡版'}　收到 {len(ready)}/{len(rows)}　"
           f"面板在 {own}，現在 {datetime.now():%H:%M:%S}\n")
    return {"stamp": stamp, "text": top + "\n".join(parts), "ready": ready, "waiting": waiting,
            "done": not waiting}


def diag_block():
    return (
        '<details class="block" open data-fold="diag"><summary>診斷</summary>'
        '<p class="meter">向每台生成機收集 GPU、進程停在哪、生成進度、日誌和 OBS 連通，收齊後按複製，貼給 Agent。'
        '簡版約 10 KB 每台；完整版多日誌和進程棧。要等新程式的面板才會回，最長約 1 分鐘。</p>'
        '<div class="listen-bar"><button id="diag-run" data-diag="short" type="button">收集診斷</button>'
        '<button class="ghost" data-diag="full" type="button">完整版</button>'
        '<button id="diag-copy" class="ghost" type="button">複製全部</button></div>'
        '<p id="diag-note" class="meter"></p>'
        '<textarea id="diag-text" readonly rows="12" style="width:100%;box-sizing:border-box;'
        'font:12px/1.4 ui-monospace,Menlo,Consolas,monospace;white-space:pre;overflow:auto"></textarea>'
        "</details>"
    )


def start_copy_local():
    with LOCK:
        if CURRENT["job"] not in (None, "copy_yue2_files") or copy_pids():
            return 409, {"error": "copy is already running", "job": CURRENT["job"] or "copy_yue2_files"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_copy_yue2_files.log"
        CURRENT["job"] = "copy_yue2_files"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    threading.Thread(target=run_job, args=("copy_yue2_files", log_name), daemon=True).start()
    return 202, {"started": "copy_yue2_files", "log": log_name}


def stop_copy_local():
    with LOCK:
        job = CURRENT.get("job")
        proc = CURRENT.get("proc") if job == "copy_yue2_files" else None
        pid = CURRENT.get("pid") if job == "copy_yue2_files" else None
    if proc is not None and pid is not None:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)
        with LOCK:
            if CURRENT.get("pid") == pid:
                CURRENT["exit"] = proc.returncode
                CURRENT["finished_id"] = "copy_yue2_files"
                CURRENT["proc"] = None
                CURRENT["pid"] = None
                CURRENT["job"] = None
        return 200, {"stopped": "copy_yue2_files"}
    if copy_pids():
        return kill_named(copy_pids(), "copy_yue2_files")
    return 200, {"stopped": "copy_yue2_files"}


def start_semantic_local(shard, shards):
    with LOCK:
        if CURRENT["job"] not in (None, "semantic_12w"):
            return 409, {"error": "a job is already running", "job": CURRENT["job"]}
        if sheetsage_pids():
            return 409, {"error": "transcription is using this machine"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_semantic_12w.log"
        CURRENT["job"] = "semantic_12w"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    try:
        shard_file().parent.mkdir(parents=True, exist_ok=True)
        shard_file().write_text(f"{shard}/{shards}\n", encoding="utf-8")
    except OSError:
        pass
    threading.Thread(
        target=run_job,
        args=("semantic_12w", log_name, ["--machine", str(shard), "--machines", str(shards)]),
        daemon=True,
    ).start()
    return 202, {"started": "semantic_12w", "log": log_name, "shard": f"{shard}/{shards}"}


def apply_semantic_local(action, shard, shards):
    if sheetsage_pids() or "34456" in machine_id():
        return 409, {"error": "這台在轉譜，不抽語義"}
    want = f"{int(shard)}/{int(shards)}"
    running = observed_job() == "semantic_12w" or bool(semantic_pids())
    if action == "stop":
        return stop_semantic_local()
    if action == "start" and running and current_shard() == want:
        return 202, {"started": "semantic_12w", "shard": want, "kept": True}
    other = observed_job()
    if other not in (None, "semantic_12w"):
        return 409, {"error": "a job is already running", "job": other}
    if running:
        stop_semantic_local()
    return start_semantic_local(int(shard), int(shards))


def route_semantic(action, machine=""):
    rows = extractor_rows()
    if not rows:
        return 409, {"error": "清單裡沒有抽語義的機器"}
    shards = len(rows)
    picked = [(index, row) for index, row in enumerate(rows) if not machine or row["id"] == machine]
    if machine and not picked:
        return 404, {"error": "這台不抽語義"}
    if machine and action in ("start", "rerun"):
        for index, row in enumerate(rows):
            if row.get("role") == "semantic" and row["id"] != machine and all(item[1]["id"] != row["id"] for item in picked):
                picked.insert(0, (index, row))
    failed = []
    names = []
    mid = machine_id()
    for index, row in picked:
        this_action = action
        if machine and row["id"] != machine:
            this_action = "start"
        if row["id"] == mid:
            code, _payload = apply_semantic_local(this_action, index, shards)
        else:
            code, _payload = send_remote_command(
                this_action, "semantic_12w", row["id"], {"shard": index, "shards": shards})
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names)
    elif action == "rerun":
        note = "已送出重跑：" + "、".join(names) + "。已上傳的歌會跳過，34456 的轉譜不會停。"
    else:
        note = "已送到 " + "、".join(names) + "，約 10 秒內按分片開始。已上傳的歌會跳過。"
    return 202, {"action": action, "job": "semantic_12w", "machines": names, "failed": failed, "note": note}


def sheetsage_shard_file():
    return panel_path("sheetsage_shard.txt")


def current_sheetsage_shard():
    try:
        return sheetsage_shard_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def stop_view_sheetsage():
    if observed_job() != "sheetsage_12w" and not sheetsage_pids():
        return 200, {"stopped": "sheetsage_12w"}
    return stop_job()


def start_sheetsage_local(shard, shards):
    with LOCK:
        if CURRENT["job"] not in (None, "sheetsage_12w"):
            return 409, {"error": "a job is already running", "job": CURRENT["job"]}
        if semantic_pids():
            return 409, {"error": "semantic extraction is using this machine"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_sheetsage_12w.log"
        CURRENT["job"] = "sheetsage_12w"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    try:
        sheetsage_shard_file().parent.mkdir(parents=True, exist_ok=True)
        sheetsage_shard_file().write_text(f"{shard}/{shards}\n", encoding="utf-8")
    except OSError:
        pass
    threading.Thread(
        target=run_job,
        args=("sheetsage_12w", log_name, ["--machine", str(shard), "--machines", str(shards)]),
        daemon=True,
    ).start()
    return 202, {"started": "sheetsage_12w", "log": log_name, "shard": f"{shard}/{shards}"}


def apply_sheetsage_local(action, shard, shards):
    if "34178" in machine_id() or semantic_pids():
        return 409, {"error": "這台在抽語義，不轉譜"}
    want = f"{int(shard)}/{int(shards)}"
    running = observed_job() == "sheetsage_12w" or bool(sheetsage_pids())
    if action == "stop":
        return stop_view_sheetsage()
    if action == "start" and running and current_sheetsage_shard() == want:
        return 202, {"started": "sheetsage_12w", "shard": want, "kept": True}
    other = observed_job()
    if other not in (None, "sheetsage_12w"):
        return 409, {"error": "a job is already running", "job": other}
    if running:
        stop_view_sheetsage()
    return start_sheetsage_local(int(shard), int(shards))


def route_sheetsage(action, machine=""):
    rows = transcribe_rows()
    if not rows:
        return 409, {"error": "清單裡沒有閒置機器"}
    shards = len(rows)
    own = machine_id()
    if machine and not any(row["id"] == machine for row in rows):
        if machine == own and action == "stop":
            return stop_view_sheetsage()
        if machine == own and action in ("start", "rerun"):
            return route_sheetsage(action, "")
        return 404, {"error": "這台不參與分批轉譜"}
    if not machine and action in ("start", "rerun", "stop"):
        if sheetsage_pids() and not any(row["id"] == own for row in rows):
            stop_view_sheetsage()
    picked = [(index, row) for index, row in enumerate(rows) if not machine or row["id"] == machine]
    failed = []
    names = []
    for index, row in picked:
        if row["id"] == own:
            code, _payload = apply_sheetsage_local(action, index, shards)
        else:
            code, _payload = send_remote_command(
                action, "sheetsage_12w", row["id"], {"shard": index, "shards": shards})
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names)
    elif action == "rerun":
        note = "已送出重跑：" + "、".join(names) + "。34456 的整份轉譜會停，已上傳的 ABC 會跳過。"
    else:
        note = "已送到 " + "、".join(names) + "，約 10 秒內開始分片轉譜。已上傳的 ABC 會跳過。"
    return 202, {"action": action, "job": "sheetsage_12w", "machines": names, "failed": failed, "note": note}


def retrain_rows():
    rows = []
    for row in machine_catalog():
        if str(row.get("port") or "") == "34456" or row.get("role") == "view":
            continue
        rows.append(row)
    return rows


def retrain_request_view():
    for snap in remote_snapshots():
        if snap.get("job") == "retrain_50k":
            RETRAIN_COMMAND.pop(snap.get("id"), None)
    if observed_job() == "retrain_50k":
        RETRAIN_COMMAND.pop(machine_id(), None)
    return dict(RETRAIN_COMMAND)


def retrain_fleet():
    snaps = {snap.get("id"): snap for snap in remote_snapshots()}
    mid = machine_id()
    running, pending, idle = [], [], []
    for row in retrain_rows():
        if row["id"] == mid:
            job = observed_job() or "idle"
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


def stop_retrain_local():
    if observed_job() != "retrain_50k" and not retrain_pids():
        return 200, {"stopped": "retrain_50k"}
    return stop_job()


def start_retrain_local(shard, shards, fresh=False):
    if "34456" in machine_id():
        return 409, {"error": "34456 繼續轉譜，不在這台生成"}
    if observed_job() in ("sheetsage_12w", "semantic_12w"):
        stop_job()
    if sheetsage_pids():
        kill_named(sheetsage_pids(), "sheetsage_12w")
    if semantic_pids():
        kill_named(semantic_pids(), "semantic_12w")
    with LOCK:
        if CURRENT["job"] not in (None, "retrain_50k"):
            return 409, {"error": "a job is already running", "job": CURRENT["job"]}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + "_retrain_50k.log"
        CURRENT["job"] = "retrain_50k"
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    threading.Thread(
        target=run_job,
        args=("retrain_50k", log_name, ["--machine", str(shard), "--machines", str(shards)] + (["--fresh"] if fresh else [])),
        daemon=True,
    ).start()
    return 202, {"started": "retrain_50k", "log": log_name, "shard": f"{shard}/{shards}"}


def apply_retrain_local(action, shard, shards, fresh=False):
    if action == "stop":
        return stop_retrain_local()
    if action == "rerun":
        stop_retrain_local()
        fresh = True
    return start_retrain_local(shard, shards, fresh=fresh)


def route_retrain(action, machine=""):
    rows = retrain_rows()
    if not rows:
        return 409, {"error": "清單裡沒有可生成的機器"}
    shards = len(rows)
    own = machine_id()
    if machine and not any(row["id"] == machine for row in rows):
        return 404, {"error": "這台不參與 5 萬首生成"}
    picked = [(index, row) for index, row in enumerate(rows) if not machine or row["id"] == machine]
    failed = []
    names = []
    for index, row in picked:
        if row["id"] == own:
            code, _payload = apply_retrain_local(action, index, shards)
        else:
            extra = {"shard": index, "shards": shards}
            if action == "rerun":
                extra["fresh"] = True
            code, _payload = send_remote_command(
                action, "retrain_50k", row["id"], extra)
        if code >= 400:
            failed.append(row["name"])
        else:
            names.append(row["name"])
    if failed and len(failed) == len(picked):
        return 502, {"error": "送不到：" + "、".join(failed)}
    if action == "stop":
        note = "已送出停止：" + "、".join(names) + "。34456 的轉譜不停。"
    else:
        note = "已送到 " + "、".join(names) + "。每台 1 萬首，34456 的轉譜不停。"
    return 202, {"action": action, "job": "retrain_50k", "machines": names, "failed": failed, "note": note}


def rerun_job(job_id, machine=""):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("rerun", machine)
    if job_id == "semantic_12w":
        return route_semantic("rerun", machine)
    if job_id == "sheetsage_12w":
        return route_sheetsage("rerun", machine)
    if job_id == "retrain_50k":
        return route_retrain("rerun", machine)
    if job_id == "semantic_probe":
        stop_side()
        return start_side(job_id)
    if semantic_pids() and job_id != "semantic_12w":
        return 409, {"error": "semantic extraction is running on this machine"}
    with LOCK:
        running = CURRENT.get("job")
    if running or sheetsage_pids() or semantic_pids():
        stop_job()
    return start_job(job_id)


def route_copy(action, machine=""):
    if machine and machine != machine_id():
        return send_remote_command(action, "copy_yue2_files", machine)
    if any(row["id"] == machine_id() for row in copy_rows()):
        if action == "stop":
            return stop_copy_local()
        if action == "rerun":
            stop_copy_local()
        return start_copy_local()
    return fan_copy(action)


def start_job(job_id, machine=""):
    if job_id not in JOBS:
        return 404, {"error": "unknown job"}
    if job_id == "copy_yue2_files":
        return route_copy("start", machine)
    if job_id == "semantic_12w":
        return route_semantic("start", machine)
    if job_id == "sheetsage_12w":
        return route_sheetsage("start", machine)
    if job_id == "retrain_50k":
        return route_retrain("start", machine)
    if job_id == "h200_demo" and not standalone():
        return 409, {"error": "H200 demo only runs on the H200 panel"}
    if job_id == "semantic_probe":
        return start_side(job_id)
    with LOCK:
        if CURRENT["job"] is not None or sheetsage_pids() or semantic_pids():
            return 409, {"error": "a job is already running", "job": CURRENT["job"] or "sheetsage_12w"}
        log_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_{job_id}.log"
        CURRENT["job"] = job_id
        CURRENT["log"] = log_name
        CURRENT["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        CURRENT["exit"] = None
    threading.Thread(target=run_job, args=(job_id, log_name), daemon=True).start()
    return 202, {"started": job_id, "log": log_name}


PAGE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>YuE2 V100</title>
<link rel="icon" type="image/png" href="/website_pic.png">
<style>
  :root { color-scheme: light; --ink:#1c1915; --muted:#5c564c; --line:#e4ddd2; --paper:#f7f4ee; --card:#fffdf9; --accent:#0f6e56; }
  * { box-sizing: border-box; }
  body { margin:0; font:16px/1.5 "Iowan Old Style", Palatino, "Songti SC", serif; color:var(--ink); background:var(--paper); }
  main { max-width:none; width:100%; margin:0; padding:0 20px 12px; }
  .topbar { position:sticky; top:0; z-index:40; background:var(--paper); margin:0 -20px 12px; padding:10px 20px; border-bottom:1px solid var(--line); }
  .topbar h1 { margin:0; display:flex; align-items:center; gap:10px; font-size:28px; }
  .brand { width:36px; height:36px; display:block; flex:none; }
  .topbar .sub { margin:0; font-size:14px; font-weight:400; }
  .layout { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,2fr); gap:12px; align-items:stretch; width:100%; height:calc(100vh - var(--side-top, 64px) - 16px); }
  .col { min-width:0; min-height:0; height:100%; display:flex; flex-direction:column; gap:12px; }
  .left { overflow:auto; }
  .mid, .right { overflow:hidden; }
  .mid > details.block, .right > details.block { flex:1 1 0; height:0; min-height:0; margin:0; display:flex; flex-direction:column; overflow:hidden; }
  .mid > details.block > summary, .right > details.block > summary { flex:none; }
  .mid > details.block::details-content, .right > details.block::details-content { flex:1 1 auto; min-height:0; display:flex; flex-direction:column; overflow:hidden; }
  .mid .reply.md { max-height:none; flex:1 1 auto; min-height:0; }
  .pager, .copy-row { display:flex; align-items:center; gap:8px; margin-bottom:8px; flex-wrap:wrap; }
  select.timepick { appearance:none; border:0; background:#efeae2; color:var(--ink); border-radius:999px; padding:8px 14px; font:600 14px/1 sans-serif; max-width:280px; }
  .step-split { display:flex; flex-direction:column; gap:12px; margin-top:10px; }
  .step-split > div { background:#f7f4ee; border-radius:12px; padding:12px; min-width:0; }
  .step-split .meter { margin:0 0 8px; font-weight:700; color:var(--ink); }
  .step-list { list-style:none; margin:0; padding:0; display:grid; gap:6px; }
  .step-list li { background:#fffdf9; border-radius:8px; padding:7px 10px; }
  .run-live { margin-top:8px; color:var(--muted); }
  .bar { height:10px; background:#e6e0d6; border-radius:999px; overflow:hidden; margin-top:8px; }
  .bar > span { display:block; height:100%; background:var(--accent); }
  #copy-note { margin:0; }
  @media (max-width: 900px) {
    .layout { grid-template-columns:1fr; height:auto; }
    .server-row { display:flex; flex-direction:column; align-items:stretch; }
    .server-row .pager { flex-wrap:wrap; }
    .mid, .right { overflow:visible; height:auto; }
    .mid > details.block, .right > details.block { height:auto; overflow:visible; }
  }
  h1 { font-size:32px; margin:0 0 4px; }
  h2 { font-size:18px; margin:0 0 12px; }
  h3 { font-size:16px; margin:0; }
  p, li { margin:0; }
  .sub { color:var(--muted); margin-bottom:20px; }
  .grid { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:16px; }
  .players { display:flex; flex-direction:column; gap:18px; }
  .player-head { display:flex; align-items:baseline; gap:10px; min-width:0; }
  .player-head h3 { margin:0; flex:none; }
  .player-head code { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; }
  .player audio { display:none; }
  .listen-bar { display:flex; align-items:center; gap:10px; margin-bottom:12px; }
  .spec-row { display:flex; align-items:center; gap:10px; margin-top:8px; }
  .transport { display:flex; flex-direction:column; gap:6px; flex:none; min-width:108px; }
  .play-btn, .restart-btn { min-width:72px; padding:8px 10px; }
  .play-time { font:600 12px/1 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color:var(--muted); text-align:center; }
  .spec-wrap { flex:1; min-width:0; }
  .spec-box { position:relative; max-width:100%; cursor:ew-resize; touch-action:none; }
  .spec-loading { position:absolute; left:0; top:0; right:0; height:148px; display:flex; align-items:center; justify-content:center; color:#f7f4ee; background:#1c1915; border-radius:10px; }
  .spec-loading[hidden] { display:none; }
  .playhead { position:absolute; top:0; bottom:0; width:16px; margin-left:-8px; cursor:ew-resize; touch-action:none; }
  .playhead::after { content:""; position:absolute; left:7px; top:0; bottom:0; width:2px; background:#fffdf9; }
  canvas.spec { display:block; height:148px; background:#1c1915; border-radius:10px; cursor:pointer; }
  @media (max-width: 900px) {
    .grid { grid-template-columns:1fr; }
  }
  details.block { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:4px 18px 14px; margin-bottom:16px; }
  details.block > summary { cursor:pointer; font-weight:700; font-size:18px; padding:14px 0 8px; }
  details.stage-fold { padding:10px 0; border-top:1px solid var(--line); }
  details.stage-fold > summary { cursor:pointer; display:flex; gap:12px; align-items:center; font-weight:700; }
  details.stage-fold .badge { min-width:72px; }
  ul { padding-left:18px; display:grid; gap:8px; }
  code { font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size:13px; display:block; overflow-x:auto; white-space:nowrap; }
  button { appearance:none; border:0; background:var(--accent); color:white; border-radius:999px; padding:10px 16px; font:600 15px/1 sans-serif; cursor:pointer; }
  button.ghost { background:#efeae2; color:var(--ink); }
  pre { white-space:pre-wrap; word-break:break-word; max-height:520px; overflow:auto; background:#1c1915; color:#f7f4ee; border-radius:12px; padding:14px; font:13px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  .reply.md { max-height:70vh; overflow:auto; background:#fffdf9; color:var(--ink); border:1px solid var(--line); border-radius:12px; padding:8px 16px 16px; }
  .reply.md strong { font-weight:700; }
  .reply.md h2 { font-size:20px; margin:16px 0 8px; }
  .reply.md h3 { font-size:17px; margin:12px 0 6px; }
  .reply.md p { margin:0 0 10px; }
  .reply.md ul, .reply.md ol { margin:0 0 12px; }
  .reply.md blockquote { margin:0 0 12px; padding-left:12px; border-left:3px solid var(--line); color:var(--muted); }
  .reply.md .md-table { overflow-x:auto; margin:0 0 12px; }
  .reply.md table { width:max-content; min-width:100%; border-collapse:collapse; }
  .reply.md th, .reply.md td { border:1px solid var(--line); padding:6px 8px; text-align:left; vertical-align:top; }
  .reply.md th { background:#f6f1e8; }
  .reply.md code { display:inline; white-space:normal; font-size:.92em; background:#f3efe8; padding:0 4px; border-radius:4px; }
  .reply.md pre { margin:0 0 12px; }
  .reply.md pre code { display:block; white-space:pre-wrap; background:transparent; color:inherit; padding:0; }
  .logpick { display:flex; flex-wrap:wrap; gap:8px; margin:8px 0 12px; }
  .task-actions { display:flex; flex-wrap:wrap; gap:8px; align-items:center; padding:0 14px 12px; }
  .task-actions button { margin:0; }
  .job { display:flex; justify-content:space-between; gap:16px; align-items:center; padding:12px 0; border-top:1px solid var(--line); }
  .job p { color:var(--muted); margin-top:4px; }
  table { width:100%; border-collapse:collapse; }
  td { padding:8px 0; border-top:1px solid var(--line); vertical-align:top; }
  .ok { color:var(--accent); } .miss { color:#9a3412; }
  #note { min-height:0; margin:0; color:var(--muted); }
  #note:not(:empty) { margin-top:8px; }
  #task-board { margin-bottom:0; }
  .meter { color:var(--muted); margin-bottom:8px; }
  .stage { display:grid; grid-template-columns:88px 1fr; gap:12px; padding:14px 0; border-top:1px solid var(--line); }
  .badge { font:600 12px/1 sans-serif; border-radius:999px; padding:6px 0; text-align:center; height:fit-content; }
  .done { background:#e5f4ef; color:#0f6e56; }
  .current { background:#0f6e56; color:white; }
  .later { background:#f3efe8; color:#5c564c; }
  .blocked { background:#f8e8e2; color:#9a3412; }
  .q { padding:12px 0; border-top:1px solid var(--line); }
  .choice { display:flex; flex-wrap:wrap; gap:8px; margin-top:8px; }
  .choice label { display:flex; gap:6px; align-items:center; background:#f7f4ee; border-radius:999px; padding:6px 12px; }
  .server-board { flex:1 1 auto; min-height:0; overflow:auto; padding:2px 6px 8px 0; display:flex; flex-direction:column; gap:14px; }
  .server-row { display:grid; grid-template-columns:minmax(400px, 0.9fr) minmax(0, 1.4fr); column-gap:14px; row-gap:4px; align-items:start; padding-bottom:12px; border-bottom:1px solid var(--line); }
  .host-title { grid-column:1 / -1; grid-row:1; font:700 13px/1.35 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .host-actions { grid-column:1; grid-row:2; display:flex; flex-wrap:wrap; gap:6px; min-width:0; align-items:center; }
  .host-actions button { height:32px; padding:0 12px; font-size:13px; }
  button.hold { background:#efeae2; color:var(--muted); cursor:default; }
  button.hold:disabled { opacity:1; }
  .server-row > .pager { grid-column:2; grid-row:2; margin:0; flex-wrap:nowrap; min-width:0; }
  .gpu-lines { grid-column:1; grid-row:3; align-self:start; min-width:0; overflow:hidden; display:grid; grid-template-columns:max-content max-content minmax(80px, 1fr); column-gap:8px; font-size:12px; }
  .log-pane { grid-column:2; grid-row:3; align-self:stretch; position:relative; min-width:0; min-height:0; }
  .log-pane .log-limit { position:absolute; top:0; left:0; right:0; margin:0; line-height:1.3; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .server-row .log-pane pre { position:absolute; left:0; right:0; top:1.45em; bottom:0; height:auto; max-height:none; min-height:0; margin:0; }
  .worker-logs { grid-column:1 / -1; grid-row:4; display:grid; grid-template-columns:1fr 1fr; gap:10px 12px; margin-top:8px; }
  .worker-log { min-width:0; }
  .worker-log h3 { margin:0 0 4px; font:600 12px/1.3 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  .worker-log pre { height:120px; margin:0; overflow:auto; }
  .icon-btn { width:32px; height:32px; min-width:32px; padding:0; display:inline-flex; align-items:center; justify-content:center; flex:none; }
  .pager .icon-btn, .pager select.timepick { height:32px; min-height:32px; box-sizing:border-box; }
  .pager select.timepick { padding:0 12px; line-height:32px; }
  .server-row .timepick { max-width:190px; }
  .gpu-line { display:grid; grid-template-columns:max-content max-content minmax(80px, 1fr); column-gap:8px; row-gap:0; align-items:center; min-width:0; padding:0; font-size:12px; line-height:1.25; }
  @supports (grid-template-columns: subgrid) {
    .gpu-line { grid-template-columns:subgrid; grid-column:1 / -1; }
  }
  .gpu-line + .gpu-line { margin-top:1px; }
  .gpu-line { min-height:30px; box-sizing:border-box; }
  .server-tools { flex:none; display:flex; gap:8px; margin:0 0 8px; }
  table.cmp { border-collapse:collapse; width:100%; margin:6px 0; font:13px/1.4 sans-serif; }
  table.cmp th, table.cmp td { border:1px solid var(--line); padding:3px 6px; text-align:right; }
  table.cmp th:first-child { text-align:left; background:#efeae2; font-weight:600; white-space:nowrap; }
  table.cmp thead th, table.cmp tr:first-child th { background:#efeae2; }
  details.old-runs { margin-top:8px; }
  details.old-runs > summary { cursor:pointer; font:600 14px/1.4 sans-serif; color:var(--muted); }
  .server-tools { align-items:center; flex-wrap:wrap; }
  .server-tools button { height:32px; padding:0 12px; font-size:13px; margin:0; }
  .server-tools .copy-all-note { font:13px/1.3 sans-serif; color:var(--muted); min-width:0; }
  .view-toggle { height:32px; min-height:32px; padding:0 12px; font-size:13px; flex:none; white-space:nowrap; }
  .prog-note { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .prog-pane { grid-column:2; grid-row:3; align-self:start; min-width:0; }
  .prog-line { height:30px; box-sizing:border-box; display:flex; flex-direction:column; justify-content:center; gap:3px; min-width:0; font-size:12px; line-height:1.25; }
  .prog-line + .prog-line { margin-top:1px; }
  .prog-line > small { color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .prog-line > .bar { height:8px; margin:0; background:#e4ddd2; border-radius:99px; overflow:hidden; }
  .prog-line > .bar > div { height:100%; background:#b45309; }
  .server-row:not(.show-prog) .prog-pane, .server-row:not(.show-prog) .prog-note { display:none; }
  .server-row.show-prog .log-pane, .server-row.show-prog .pager > :not(.view-toggle):not(.prog-note) { display:none; }
  .gpu-line > strong { grid-column:1; grid-row:1 / span 2; font-size:12px; font-weight:650; line-height:1.25; }
  .gpu-line > small { grid-column:2; color:var(--muted); font-size:12px; line-height:1.25; white-space:nowrap; }
  .gpu-line > small:nth-of-type(1) { grid-row:1; }
  .gpu-line > small:nth-of-type(2) { grid-row:2; }
  .gpu-line > .bar { grid-column:3; height:6px; width:100%; min-width:0; margin:0; background:#e4ddd2; border-radius:99px; overflow:hidden; }
  .gpu-line > div:nth-of-type(1) { grid-row:1; }
  .gpu-line > div:nth-of-type(2) { grid-row:2; }
  .gpu-line .bar > div { height:100%; background:#0f6e56; }
  .gpu-line .bar.mem > div { background:#1d4e89; }
  .mid > details.block, .right > details.block { flex:1 1 0; height:0; min-height:0; margin:0; display:flex; flex-direction:column; overflow:hidden; }
  .mid > details.block > summary, .right > details.block > summary { flex:none; }
  .mid > details.block::details-content, .right > details.block::details-content { flex:1 1 auto; min-height:0; display:flex; flex-direction:column; overflow:hidden; }
  #task-board { flex:1 1 auto; min-height:0; overflow:auto; padding:2px 6px 8px 0; margin:0 0 8px; display:flex; flex-direction:column; gap:12px; }
  .task-card { border:1px solid; border-radius:14px; padding:0; margin:0; display:block; }
  .task-card > summary { cursor:pointer; padding:12px 14px; }
  .task-card > p { margin:0; padding:0 14px 14px; color:var(--muted); }
  .task-card > .task-actions { margin:0; }
  .task-label { font:700 12px/1 sans-serif; letter-spacing:.04em; margin-right:6px; }
  .task-ready { background:#e7f6ef; border-color:#0f6e56; }
  .task-running { background:#e8f1fb; border-color:#1d4e89; }
  .task-done { background:#f3efe8; border-color:#cfc6ba; }
  .task-next { background:#fff6e0; border-color:#b7791f; }
  .task-later { background:#f7f4ee; border-color:#e4ddd2; }
  .task-group { display:grid; gap:10px; margin-top:12px; }
  .task-group h3 { margin:0; font-size:14px; }
  .sync-split { display:grid; grid-template-columns:minmax(0, 1fr) minmax(0, 1fr); gap:16px; align-items:stretch; }
  .sync-col, .tree-pane { display:flex; flex-direction:column; gap:8px; min-width:0; min-height:0; }
  .sync-col .meter, #tree-count { margin:0; }
  #tree-count { display:flex; align-items:center; gap:8px; min-width:0; overflow:hidden; }
  .sync-steps { list-style:none; margin:8px 0; padding:0; display:grid; grid-template-columns:repeat(8, minmax(0, 1fr)); gap:6px; }
  .sync-step { display:flex; align-items:center; justify-content:center; text-align:center; min-height:42px; padding:6px 2px; border-radius:8px; background:#f7f4ee; font:650 12px/1.2 sans-serif; }
  .sync-step.done { background:#e7f6ef; }
  .sync-step.current { background:#e8f1fb; }
  .sync-step.wait { color:var(--muted); }
  .tree-pane { position:relative; }
  .tree-scroll { position:relative; top:auto; height:320px; overflow:auto; border:1px solid var(--line); border-radius:12px; background:#fffdf9; }
  .tree-label { flex:none; }
  .chip-row { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .chip { display:inline-block; margin-right:6px; padding:2px 6px; border-radius:6px; font:700 11px/1.4 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  .tree, .tree ul { list-style:none; margin:0; padding:0; }
  .tree { margin:2px 0 2px 8px; padding-left:10px; border-left:1px solid #d4cbbf; position:relative; font:12px/1 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  .tree ul { margin-left:6px; padding-left:10px; border-left:1px solid #d4cbbf; position:relative; }
  .tree li { position:relative; }
  .tree > li::before, .tree ul > li::before { content:""; position:absolute; left:-10px; top:7px; width:10px; border-top:1px solid #d4cbbf; }
  .tree::before, .tree ul::before { content:""; position:absolute; left:-1px; top:0; width:2px; height:7px; background:#fffdf9; }
  .tree > li:last-child::after, .tree ul > li:last-child::after { content:""; position:absolute; left:-11px; top:8px; bottom:0; width:3px; background:#fffdf9; }
  .tree summary { display:flex; align-items:center; gap:4px; min-height:16px; padding:0 6px 0 0; border-radius:4px; cursor:pointer; list-style:none; }
  .tree summary::-webkit-details-marker { display:none; }
  .tree .chev { width:5px; height:5px; border-right:1.5px solid #8a8175; border-bottom:1.5px solid #8a8175; transform:rotate(-45deg); flex:none; }
  .tree details[open] > summary .chev { transform:rotate(45deg); margin-top:-1px; }
  .tree .file { display:flex; align-items:center; gap:4px; min-height:16px; padding:0 6px 0 0; border-radius:4px; color:#6d675e; }
  .tree .name { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .tree .meta { margin-left:auto; color:#8a8175; font:11px/1 sans-serif; }
  .tree .file.hit { background:#fff6e0; color:var(--ink); }
  .tree details.hit > summary { background:#f7f4ee; }
  .tree .tag { font:700 10px/1 sans-serif; border-radius:4px; padding:3px 4px; min-width:14px; text-align:center; }
  .tree .tag-A { background:#e5f4ef; color:#0f6e56; }
  .tree .tag-M { background:#fff1d6; color:#9a6700; }
  .tree .tag-D { background:#f8e8e2; color:#9a3412; }
  .tree .tag-R { background:#e8f1fb; color:#1d4e89; }
  .chip.tag-A { background:#e5f4ef; color:#0f6e56; }
  .chip.tag-M { background:#fff1d6; color:#9a6700; }
  .chip.tag-D { background:#f8e8e2; color:#9a3412; }
  .chip.tag-R { background:#e8f1fb; color:#1d4e89; }
  button[hidden] { display:none; }
  .log-pane + .log-pane { margin-top:14px; padding-top:12px; border-top:1px solid var(--line); }
  .log-pane h3 { margin:0 0 8px; }
  #git-notice, #done-notice, #log-notice { position:fixed; inset:0; z-index:80; display:flex; align-items:center; justify-content:center; padding:20px; background:rgba(28,25,21,.35); }
  #done-notice { z-index:81; }
  #git-notice[hidden], #done-notice[hidden], #log-notice[hidden] { display:none; }
  .notice-card { width:min(420px, 100%); background:#fffdf9; border-radius:16px; padding:22px 24px; box-shadow:0 12px 40px rgba(28,25,21,.18); }
  .notice-card h2 { margin:0 0 8px; }
  .notice-card p { margin:0 0 16px; }
  @media (max-width: 900px) {
    .sync-split { grid-template-columns:1fr; }
    .tree-scroll { position:relative; top:auto; height:280px; }
  }
  .stage.current-row { background:#f3faf7; margin:0 -18px; padding:14px 18px; }
</style>
</head>
<body data-head="__HEADFULL__">
<main>
  <div class="topbar">
    <h1><img class="brand" src="/website_pic.png" alt="">__BRAND__ <span class="sub" id="revision">__REVISION__</span></h1>
  </div>
  <div class="layout">
  <div class="col left">
  <details class="block" open data-fold="sync">
    <summary>Git 同步</summary>
    <p class="meter" id="sync-head">__SYNCHEAD__</p>
    <ol class="sync-steps" id="sync-steps">__SYNCSTEPS__</ol>
    <p class="meter" id="tree-count">__FILECOUNT__</p>
    <div class="tree-scroll" id="code-tree" data-mark="__FILEMARK__">__FILETREE__</div>
  </details>
  __OPTIONAL__
  <div id="flows">__FLOWS__</div>
  __H200__
  </div>
  <div class="col mid">
  <details class="block" open data-fold="reply">
    <summary>本輪Agent回答</summary>
    <div class="pager">
      <button id="reply-prev" class="ghost icon-btn" type="button" title="上一則" aria-label="上一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M10 3 L5 8 L10 13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
      <select id="reply-pick" class="timepick"></select>
      <button id="reply-next" class="ghost icon-btn" type="button" title="下一則" aria-label="下一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M6 3 L11 8 L6 13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
      <button id="reply-latest" class="ghost icon-btn" type="button" title="最新一則" aria-label="最新一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M3 3 H13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M8 13 V6 M5.2 8.6 L8 5.6 L10.8 8.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
    </div>
    <div class="reply md" id="reply">__REPLY__</div>
  </details>
  <details class="block" open data-fold="task">
    <summary>任務</summary>
    <div id="task-board">__TASKS__</div>
    <button id="copy-task-log" type="button" __COPYLOG__>複製目前日誌</button>
    <p id="note"></p>
  </details>
  </div>
  <div class="col right">
  <details class="block" open data-fold="gpu">
    <summary>服務器</summary>
    <div class="server-tools"><button class="ghost" type="button" data-all-view="progress">全部看進度</button><button class="ghost" type="button" data-all-view="log">全部看日誌</button><button class="ghost" type="button" data-copy-all="1">全部複製 yue2_files</button><span class="copy-all-note" id="copy-all-note"></span></div>
    <div class="server-board" id="servers"></div>
  </details>
  </div>
  </div>
</main>
<div id="done-notice" hidden>
  <div class="notice-card">
    <h2 id="done-title">任務已完成</h2>
    <p id="done-text"></p>
    <button id="copy-done" type="button">複製目前日誌</button>
    <button id="close-done" class="ghost" type="button">關閉</button>
  </div>
</div>
<div id="git-notice" hidden>
  <div class="notice-card">
    <h2 id="git-title">正在更新代碼</h2>
    <p id="git-text">正在更新代碼，請等待更新完成。</p>
    <button id="reload-page" type="button" hidden>重整畫面</button>
  </div>
</div>
<div id="log-notice" hidden>
  <div class="notice-card">
    <h2>日誌太長</h2>
    <p id="log-big-text">這份日誌超過 10000 行。</p>
    <button id="log-download" type="button">下載日誌檔</button>
    <button id="log-close" class="ghost" type="button">關閉</button>
  </div>
</div>
<script>
const note = document.getElementById("note");
function esc(value) {
  return String(value).replace(/[&<>"]/g, ch => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[ch]));
}
function list(id, items) {
  document.getElementById(id).innerHTML = (items || []).map(item => `<li>${esc(item)}</li>`).join("");
}
let questionMark = "";
let playerMark = "";
let wasBusy = false;
function renderQuestions(payload) {
  const root = document.getElementById("questions");
  if (!root) return;
  const mark = JSON.stringify(payload || {});
  if (mark === questionMark) return;
  questionMark = mark;
  const questions = (payload && payload.questions) || [];
  const intro = document.getElementById("question-intro");
  if (intro) intro.textContent = (payload && payload.intro) || "";
  document.getElementById("questions").innerHTML = questions.map((question, index) =>
    `<div class="q" data-question="${esc(question.id)}" data-prompt="${esc(question.prompt)}">
      <strong>${index + 1}. ${esc(question.prompt)}</strong>
      <div class="choice">${(question.options || []).map(option =>
        `<label><input type="radio" name="${esc(question.id)}" value="${esc(option.label)}">${esc(option.label)}</label>`
      ).join("")}</div>
    </div>`
  ).join("");
}
function answerText() {
  const lines = ["聽感結論"];
  document.querySelectorAll("[data-question]").forEach(block => {
    const chosen = block.querySelector("input:checked");
    lines.push(block.dataset.prompt + " " + (chosen ? chosen.value : "未選"));
  });
  return lines.join("\\n");
}
async function copyAnswers() {
  const text = answerText();
  const answerNote = document.getElementById("answer-note");
  try {
    await navigator.clipboard.writeText(text);
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = text;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  if (answerNote) answerNote.textContent = "已複製，可以直接貼回來";
}
const copyAnswersButton = document.getElementById("copy-answers");
if (copyAnswersButton) copyAnswersButton.onclick = copyAnswers;
const diagBox = document.getElementById("diag-text");
const diagNote = document.getElementById("diag-note");
let diagTimer = 0;
function diagBusy(on) {
  document.querySelectorAll("[data-diag]").forEach(button => { button.disabled = on; });
}
async function pollDiag(request, begun) {
  clearTimeout(diagTimer);
  let view = null;
  try {
    const response = await fetch("/api/diag");
    view = await response.json();
  } catch (error) {
    diagNote.textContent = "讀取診斷結果失敗：" + error;
  }
  if (view && view.stamp === request) {
    diagBox.value = view.text || "";
    const waited = Math.round((Date.now() - begun) / 1000);
    if (view.done || waited > 150) {
      diagBusy(false);
      diagNote.textContent = (view.done ? "已收齊 " : "等了 " + waited + " 秒，只收到 ") + view.ready.length + " 台"
        + (view.waiting.length ? "；沒回報：" + view.waiting.join("、") : "") + "。按「複製全部」貼回來。";
      return;
    }
    diagNote.textContent = "已收到 " + view.ready.length + " 台，等待：" + view.waiting.join("、") + "（" + waited + " 秒）";
  }
  diagTimer = setTimeout(() => pollDiag(request, begun), 3000);
}
async function runDiag(full) {
  diagBusy(true);
  diagBox.value = "";
  diagNote.textContent = "正在向各台要資料…";
  try {
    const response = await fetch("/api/diag" + (full ? "?full=1" : ""), { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      diagNote.textContent = data.error || "送出失敗";
      diagBusy(false);
      return;
    }
    pollDiag(data.stamp, Date.now());
  } catch (error) {
    diagNote.textContent = "送出失敗：" + error;
    diagBusy(false);
  }
}
document.querySelectorAll("[data-diag]").forEach(button => {
  button.onclick = () => runDiag(button.dataset.diag === "full");
});
const diagCopy = document.getElementById("diag-copy");
if (diagCopy) diagCopy.onclick = async function () {
  const text = diagBox.value;
  if (!text) { diagNote.textContent = "還沒有內容"; return; }
  try {
    await navigator.clipboard.writeText(text);
  } catch (error) {
    diagBox.select();
    document.execCommand("copy");
  }
  diagNote.textContent = "已複製 " + text.length + " 字，可以貼回來";
};
function paintMeter(id, info, label) {
  const bar = document.getElementById(id);
  if (!bar) return;
  if (!info || !info.total) { bar.hidden = true; return; }
  const pct = Math.max(0, Math.min(100, info.done * 100 / info.total));
  const width = pct.toFixed(1);
  const text = label + " " + info.done + " / " + info.total + "（" + width + "%）失敗 " + (info.failed || 0) + (info.eta ? "　" + info.eta : "");
  bar.hidden = false;
  if (bar.dataset.text === text) return;
  bar.dataset.text = text;
  bar.innerHTML = '<div class="bar"><span style="width:' + width + '%"></span></div><p class="meter">' + esc(text) + "</p>";
}
function pairButtons(job, machine, running) {
  if (running) {
    return `<button data-stop="${job}" data-machine="${machine}" type="button">殺死進程</button><button data-rerun="${job}" data-machine="${machine}" class="ghost" type="button">重跑</button>`;
  }
  return `<button data-job="${job}" data-machine="${machine}" type="button">執行</button><button data-rerun="${job}" data-machine="${machine}" class="ghost" type="button">重跑</button>`;
}
function hostActions(item, data) {
  const job = item.job || "idle";
  const machine = esc(item.id);
  const copyPending = data.copy_requests && data.copy_requests[item.id];
  const semanticPending = data.semantic_requests && data.semantic_requests[item.id];
  const sheetsagePending = data.sheetsage_requests && data.sheetsage_requests[item.id];
  const retrainPending = data.retrain_requests && data.retrain_requests[item.id];
  if (job === "h200_demo") {
    return pairButtons("h200_demo", machine, true);
  }
  if (job === "sheetsage_12w" || sheetsagePending === "start" || sheetsagePending === "rerun") {
    return pairButtons("sheetsage_12w", machine, true);
  }
  if (job === "semantic_12w" || semanticPending === "start" || semanticPending === "rerun") {
    return pairButtons("semantic_12w", machine, true);
  }
  if (job === "copy_yue2_files" || copyPending === "start" || copyPending === "rerun") {
    return pairButtons("copy_yue2_files", machine, true);
  }
  if (job === "retrain_50k" || retrainPending === "start" || retrainPending === "rerun") {
    return pairButtons("retrain_50k", machine, true);
  }
  if ((item.role === "spare" || item.role === "semantic") && job !== "尚未回報") {
    return pairButtons("retrain_50k", machine, false);
  }
  if (item.role === "h200" && job !== "尚未回報") {
    return pairButtons("h200_demo", machine, false);
  }
  if (job === "尚未回報") {
    return `<button class="ghost hold" type="button" disabled>尚未回報</button>`;
  }
  return `<button class="ghost hold" type="button" disabled>閒置中</button>`;
}
function jobPhrase(item, data) {
  const copyPending = data && data.copy_requests && data.copy_requests[item.id];
  const semanticPending = data && data.semantic_requests && data.semantic_requests[item.id];
  const sheetsagePending = data && data.sheetsage_requests && data.sheetsage_requests[item.id];
  const retrainPending = data && data.retrain_requests && data.retrain_requests[item.id];
  if (item.job === "copy_yue2_files" || copyPending === "start" || copyPending === "rerun" || copyPending === "stop") return "複製s3文件中";
  if (item.job === "h200_demo") return "跑通流程中";
  if (item.job === "sheetsage_12w" || sheetsagePending === "start" || sheetsagePending === "rerun") return "批量轉譜中";
  if (item.job === "semantic_12w" || semanticPending === "start" || semanticPending === "rerun") return "語義提取中";
  if (item.job === "retrain_50k" || retrainPending === "start" || retrainPending === "rerun") return "批量推理中";
  if (item.job === "尚未回報") return "尚未回報";
  if (!item.job || item.job === "idle") return "閒置中";
  return item.job_label || item.job;
}
function activeLogName(item) {
  if (!item.log) return "";
  return item.local ? item.log : "remote:" + item.id + ":" + item.log;
}
function paintSheetsage(info) {
  paintMeter("sheetsage-bar", info, "轉譜");
}
function paintSemantic(info) {
  paintMeter("semantic-bar", info, "語義");
}
function paintRetrain(info) {
  paintMeter("retrain-bar", info, "推理");
}
function h200Bar(text, pct) {
  const width = Math.max(0, Math.min(100, Number(pct) || 0)).toFixed(1);
  return "<p class='meter'>" + esc(text || "") + "</p><div class='bar'><span style='width:" + width + "%'></span></div>";
}
function longRunTable(runs) {
  if (!runs.length) return "";
  const cols = runs.length;
  const fmt = v => (v === null || v === undefined) ? "-" : Number(v).toFixed(4);
  const mark = values => {
    const nums = values.filter(v => v !== null && v !== undefined);
    const low = nums.length > 1 ? Math.min.apply(null, nums) : null;
    return values.map(v => (v === null || v === undefined) ? "-" : (low !== null && v === low ? "<b>" + Number(v).toFixed(4) + "</b>" : Number(v).toFixed(4)));
  };
  const head = "<tr><th></th>" + runs.map(r => "<th>" + esc(r.label.split(" ")[0]) + "</th>").join("") + "</tr>";
  const row = (name, cells) => "<tr><th>" + name + "</th>" + cells.map(c => "<td>" + c + "</td>").join("") + "</tr>";
  const rows = [
    row("進度", runs.map(r => r.pct.toFixed(1) + "%")),
    row("第幾輪", runs.map(r => r.done ? "完成" : r.epoch + " / " + r.epochs)),
    row("訓練損失", runs.map(r => r.loss === null ? "-" : r.loss.toFixed(3))),
    row("跳步", runs.map(r => String(r.skipped))),
    row("起點", runs.map(r => fmt(r.base))),
  ];
  const most = Math.max.apply(null, runs.map(r => r.epochs || 0));
  for (let e = 1; e <= most; e++) {
    const vals = runs.map(r => {
      const v = r.epoch_holdout ? r.epoch_holdout[String(e)] : undefined;
      return v === undefined ? null : v;
    });
    if (vals.every(v => v === null) && e > 1) { rows.push(row("第 " + e + " 輪", vals.map(() => "-"))); continue; }
    rows.push(row("第 " + e + " 輪", mark(vals)));
  }
  rows.push(row("最新", mark(runs.map(r => r.latest))));
  rows.push(row("最佳", mark(runs.map(r => r.best))));
  return "<table class='cmp'>" + head + rows.join("") + "</table>";
}
function longSpan(seconds) {
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60);
  return h ? h + " 小時 " + m + " 分" : m + " 分";
}
function longRunBars(runs) {
  return runs.map(r => {
    const state = r.done ? "完成" : "第 " + r.epoch + " / " + r.epochs + " 輪　" + r.step + " / " + r.total + " 步（" + r.pct.toFixed(1) + "%）　已跑 " + longSpan(r.elapsed) + "　剩餘約 " + longSpan(r.remain || 0) + "　每步 " + r.step_s.toFixed(1) + " 秒";
    return h200Bar(r.label + "　" + state, r.pct);
  }).join("");
}
function paintH200(info) {
  const box = document.getElementById("h200-monitor");
  if (!box || !info) return;
  const mark = JSON.stringify(info);
  if (box.dataset.mark === mark) return;
  box.dataset.mark = mark;
  box.innerHTML = "<p class='meter'>階段 " + esc(info.stage || "") + "　GPU " + esc(info.gpus || "") + "</p>"
    + h200Bar(info.gen_text, info.gen_pct)
    + (info.long_runs && info.long_runs.length
        ? "<p class='meter'>" + esc(info.long_note || "") + "</p>" + longRunBars(info.long_runs)
          + "<p class='meter'>各輪結束時的留出損失（越小越好，粗體是該列最好）</p>" + longRunTable(info.long_runs)
          + "<p class='meter'>" + esc(info.long_ref || "") + "</p>"
        : h200Bar(info.train_text, info.train_pct))
    + ((info.train_runs || []).length ? "<details class='old-runs'><summary>較早的訓練（A 到 K，已完成）</summary>" + (info.train_runs || []).map(item => h200Bar(item.text, item.pct)).join("") + "</details>" : "")
    + "<p class='meter'>TensorBoard</p><p><code>" + esc(info.tb_dir || "") + "</code></p><p>" + esc(info.tb_note || "") + "</p>";
}
let lastStatus = null;
function paintServers(data) {
  const board = document.getElementById("servers");
  if (!board) return;
  const machines = (data && data.machines) || [];
  const ids = machines.map(item => item.id).join("|");
  if (board.dataset.ids !== ids) {
    Object.keys(logState).forEach(key => {
      logState[key].shown = "";
      logState[key].at = 0;
    });
    board.dataset.ids = ids;
    board.innerHTML = machines.map(item =>
      `<section class="server-row" data-host="${esc(item.id)}" data-log-pane="${esc(item.id)}"><span class="host-title"></span><span class="host-actions"></span><div class="pager"><button class="ghost view-toggle" type="button" title="切換日誌和進度">看進度</button><button class="ghost icon-btn log-prev" type="button" title="上一則" aria-label="上一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M10 3 L5 8 L10 13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button><select class="timepick log-pick" title="日誌時間"></select><button class="ghost icon-btn log-next" type="button" title="下一則" aria-label="下一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M6 3 L11 8 L6 13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button><button class="ghost icon-btn log-latest" type="button" title="最新任務日誌" aria-label="最新任務日誌"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M3 3 H13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M8 13 V6 M5.2 8.6 L8 5.6 L10.8 8.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button><button class="ghost icon-btn log-copy" type="button" title="複製完整日誌" aria-label="複製完整日誌"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><rect x="6" y="2.5" width="7" height="8" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="3" y="5.5" width="7" height="8" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.4"/></svg></button><span class="meter log-note"></span><span class="meter prog-note"></span></div><div class="gpu-lines"></div><div class="prog-pane"></div><div class="log-pane"><p class="meter log-limit"></p><pre class="logtext">還沒有日誌</pre></div></section>`
    ).join("");
  }
  machines.forEach(item => {
    const host = board.querySelector('[data-host="' + item.id + '"]');
    if (!host) return;
    const title = host.querySelector(".host-title");
    const titleText = ((((item.ssh || "").replace(/^ssh:\\/\\//, "")) + " " + (item.name || item.label || "")).trim() + " " + jobPhrase(item, data)).trim();
    if (title && title.textContent !== titleText) title.textContent = titleText;
    const actions = host.querySelector(".host-actions");
    const buttons = hostActions(item, data);
    if (actions && actions.dataset.mark !== buttons) {
      actions.dataset.mark = buttons;
      actions.innerHTML = buttons;
    }
    const lines = host.querySelector(".gpu-lines");
    const gpuHtml = item.html || '<p class="meter">尚未回報</p>';
    if (lines && lines.dataset.mark !== gpuHtml) {
      lines.dataset.mark = gpuHtml;
      lines.innerHTML = gpuHtml;
    }
    const prog = host.querySelector(".prog-pane");
    const progHtml = item.prog_html || '<p class="meter">尚未回報</p>';
    if (prog && prog.dataset.mark !== progHtml) {
      prog.dataset.mark = progHtml;
      prog.innerHTML = progHtml;
    }
    const progNote = host.querySelector(".prog-note");
    if (progNote && progNote.textContent !== (item.prog_note || "")) progNote.textContent = item.prog_note || "";
    const toggle = host.querySelector(".view-toggle");
    if (toggle) toggle.hidden = !item.has_prog;
    applyView(host, Boolean(item.has_prog));
    host.dataset.logLocal = item.local ? "1" : "";
  });
  paintWorkerLogs(data);
}
function viewKey(id) { return "yue2.view." + id; }
function applyView(host, allowed) {
  let mode = "";
  try { mode = window.localStorage.getItem(viewKey(host.dataset.host)) || ""; } catch (error) { mode = ""; }
  const prog = allowed && mode === "progress";
  host.classList.toggle("show-prog", prog);
  const toggle = host.querySelector(".view-toggle");
  if (toggle) toggle.textContent = prog ? "看日誌" : "看進度";
}
function setAllViews(mode) {
  document.querySelectorAll("#servers .server-row").forEach(function (host) {
    try { window.localStorage.setItem(viewKey(host.dataset.host), mode); } catch (error) {}
    const toggle = host.querySelector(".view-toggle");
    applyView(host, Boolean(toggle) && !toggle.hidden);
  });
}
function toggleView(host) {
  const next = host.classList.contains("show-prog") ? "log" : "progress";
  try { window.localStorage.setItem(viewKey(host.dataset.host), next); } catch (error) {}
  applyView(host, true);
}
function confirmRerun(button) {
  if (button.dataset.rerun !== "retrain_50k") return true;
  return window.confirm("重跑會刪掉這台 /cache 裡的生成結果。5 萬首要生成完才一次過上傳，現在 OBS 上沒有這些歌，刪了就沒有了。確定要重跑嗎？");
}
function paintWorkerLogs(data) {
  const host = document.querySelector('.server-row[data-log-local="1"]');
  if (!host) return;
  const logs = (data && data.worker_logs) || [];
  let box = host.querySelector(".worker-logs");
  if (!logs.length) {
    if (box) box.remove();
    return;
  }
  if (!box) {
    box = document.createElement("div");
    box.className = "worker-logs";
    host.appendChild(box);
  }
  const ids = logs.map(item => item.id).join("|");
  if (box.dataset.ids !== ids) {
    box.dataset.ids = ids;
    box.innerHTML = logs.map(item =>
      '<div class="worker-log" data-worker="' + esc(item.id) + '"><h3>' + esc(item.title) + '</h3><pre class="logtext"></pre></div>'
    ).join("");
  }
  logs.forEach(item => {
    const pre = box.querySelector('[data-worker="' + item.id + '"] pre');
    if (!pre || pre.dataset.mark === item.text) return;
    const nearBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 28;
    pre.dataset.mark = item.text;
    pre.textContent = item.text;
    if (nearBottom) pre.scrollTop = pre.scrollHeight;
  });
}
function renderFlows(payload) {
  const labels = { done: "已完成", current: "目前", later: "之後", blocked: "受阻" };
  const flows = (payload && payload.flows) || [];
  document.getElementById("flows").innerHTML = flows.map(flow => {
    const meter = flow.total
      ? `已完成 ${flow.done} / ${flow.total}。目前：${flow.current_title || "未標明"}。`
      : "";
    const stages = (flow.stages || []).map((stage, index) =>
      `<div class="stage ${stage.status === "current" ? "current-row" : ""}">
        <div class="badge ${esc(stage.status)}">${labels[stage.status] || esc(stage.status)}</div>
        <div><strong>${index + 1}. ${esc(stage.title)}</strong><p>${esc(stage.detail || "")}</p></div>
      </div>`
    ).join("");
    return `<section><h2>${esc(flow.title)}</h2><p class="meter">${esc(meter)}</p>${stages}</section>`;
  }).join("");
}
function renderPlayers(artifacts) {
  const root = document.getElementById("players");
  if (!root) return;
  const mark = JSON.stringify(artifacts || []);
  if (mark === playerMark) return;
  playerMark = mark;
  document.getElementById("players").innerHTML = (artifacts || []).map(row =>
    `<div class="player"><div class="player-head"><h3>${esc(row.label)} <span class="${row.exists ? "ok" : "miss"}">${row.exists ? (row.bytes / (1024 * 1024)).toFixed(1) + " MB" : "不存在"}</span></h3><code>${esc(row.path)}</code></div>
     ${row.exists ? `<audio data-id="${esc(row.id)}" preload="auto" src="/audio/${esc(row.id)}"></audio><div class="spec-row"><div class="transport"><button class="play-btn" data-id="${esc(row.id)}" type="button">播放</button><button class="restart-btn ghost" data-id="${esc(row.id)}" type="button">從頭播放</button><span class="play-time" data-id="${esc(row.id)}">00:00.0/00:00.0</span></div><div class="spec-wrap"><div class="spec-box"><canvas class="spec" data-id="${esc(row.id)}"></canvas><div class="playhead" hidden></div><div class="spec-loading">載入中</div></div></div></div>` : ""}</div>`
  ).join("");
}
let last = "";
let seenHead = document.body.getAttribute("data-head") || "";
let taskSig = "";
let sawJob = false;
const logState = {};
function stateFor(kind) {
  if (!kind) return null;
  if (!logState[kind]) logState[kind] = { selected: "", shown: "", at: 0, rows: [] };
  return logState[kind];
}
function localLogKind() {
  const pane = document.querySelector('.server-row[data-log-local="1"]');
  return pane ? pane.dataset.logPane : "";
}
function paneRoot(kind) {
  if (!kind) return null;
  return document.querySelector('.server-row[data-log-pane="' + kind + '"]');
}
function isTaskLog(row) {
  const name = row && row.name ? row.name : "";
  return name.indexOf("panel.log") < 0;
}
function pinLog(area, state) {
  const pin = function () {
    state.pinning = true;
    area.scrollTop = area.scrollHeight;
    state.pinning = false;
  };
  pin();
  requestAnimationFrame(pin);
}
async function showPaneLog(kind, name, bytes) {
  const root = paneRoot(kind);
  const state = stateFor(kind);
  if (!root || !state) return;
  const fold = root.closest("details");
  const area = root.querySelector(".logtext");
  if (!area) return;
  if (fold && !fold.open) return;
  if (state.pinned !== name) {
    state.pinned = name;
    state.stick = true;
  }
  if (!area.dataset.stickBound) {
    area.dataset.stickBound = "1";
    area.addEventListener("scroll", function () {
      const current = stateFor(kind);
      if (!current || current.pinning) return;
      current.stick = area.scrollHeight - area.scrollTop - area.clientHeight < 48;
    });
  }
  if (!name) {
    area.textContent = "還沒有日誌";
    state.shown = "";
    return;
  }
  const mark = name + ":" + bytes;
  if (mark === state.shown) {
    if (state.stick !== false) pinLog(area, state);
    return;
  }
  if (Date.now() - state.at < 5000) return;
  state.at = Date.now();
  state.shown = mark;
  const response = await fetch("/api/log/" + encodeURIComponent(name));
  const payload = await response.json();
  const clipped = clipLog(payload.text || "");
  if (area.textContent !== clipped.text) area.textContent = clipped.text;
  if (state.stick !== false) pinLog(area, state);
  const limit = root.querySelector(".log-limit");
  if (limit) {
    const total = payload.bytes || 0;
    limit.textContent = (payload.truncated || clipped.clipped)
      ? "只顯示最後 " + Math.min(200, clipped.total) + " 行，全文 " + (total / (1024 * 1024)).toFixed(1) + " MB"
      : "";
  }
}
function clipLog(text) {
  const lines = String(text || "").split("\\n");
  if (lines.length <= 200) return { text: lines.join("\\n"), total: lines.length, clipped: false };
  return { text: lines.slice(-200).join("\\n"), total: lines.length, clipped: true };
}
function paintPane(kind, rows, forceName) {
  const root = paneRoot(kind);
  const state = stateFor(kind);
  if (!root || !state) return;
  state.rows = rows || [];
  const pick = root.querySelector(".log-pick");
  if (!pick) return;
  const sig = state.rows.map(row => row.name).join("|");
  if (pick.dataset.sig !== sig) {
    pick.dataset.sig = sig;
    pick.innerHTML = state.rows.map(row =>
      `<option value="${esc(row.name)}">${esc(row.mtime)}</option>`
    ).join("");
  }
  if (forceName && state.rows.some(row => row.name === forceName)) state.selected = forceName;
  if (!state.selected || !state.rows.some(row => row.name === state.selected)) {
    const task = state.rows.find(isTaskLog);
    state.selected = task ? task.name : (state.rows[0] ? state.rows[0].name : "");
  }
  if (state.selected) pick.value = state.selected;
  pick.onchange = function () {
    state.selected = pick.value;
    state.shown = "";
    state.at = 0;
    const row = state.rows.find(item => item.name === state.selected);
    showPaneLog(kind, state.selected, row ? row.bytes : 0);
  };
  const chosen = state.rows.find(row => row.name === state.selected);
  showPaneLog(kind, state.selected, chosen ? chosen.bytes : 0);
}
function stepPane(kind, direction) {
  const state = stateFor(kind);
  const root = paneRoot(kind);
  if (!state || !root) return;
  const index = state.rows.findIndex(row => row.name === state.selected);
  const next = index + direction;
  if (next < 0 || next >= state.rows.length) return;
  state.selected = state.rows[next].name;
  state.shown = "";
  state.at = 0;
  const pick = root.querySelector(".log-pick");
  if (pick) pick.value = state.selected;
  showPaneLog(kind, state.selected, state.rows[next].bytes);
}
function jumpLatest(kind) {
  const state = stateFor(kind);
  const root = paneRoot(kind);
  if (!state || !root) return;
  const task = state.rows.find(isTaskLog);
  if (!task) return;
  state.selected = task.name;
  state.shown = "";
  state.at = 0;
  const pick = root.querySelector(".log-pick");
  if (pick) pick.value = task.name;
  showPaneLog(kind, task.name, task.bytes);
}
async function copyFullLog(name, note) {
  if (!name) {
    if (note) note.textContent = "沒有日誌";
    return;
  }
  const response = await fetch("/api/log-full/" + encodeURIComponent(name));
  const data = await response.json();
  if (!response.ok) {
    if (note) note.textContent = data.error || "無法複製";
    return;
  }
  if (data.too_big) {
    const text = document.getElementById("log-big-text");
    const box = document.getElementById("log-notice");
    const download = document.getElementById("log-download");
    if (text) text.textContent = "這份日誌有 " + data.lines + " 行，超過 10000 行。可以下載檔案，也可以關閉不下載。";
    if (download) download.dataset.name = name;
    if (box) box.hidden = false;
    return;
  }
  const full = data.text || "";
  try {
    await navigator.clipboard.writeText(full);
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = full;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  if (note) note.textContent = "已複製 " + data.lines + " 行";
}
const serverFold = document.querySelector('details[data-fold="gpu"]');
if (serverFold) {
  serverFold.addEventListener("click", function (event) {
    const all = event.target.closest("button[data-all-view]");
    if (all) { setAllViews(all.dataset.allView); return; }
    const copyAll = event.target.closest("button[data-copy-all]");
    if (copyAll) { copyAllMachines(copyAll); return; }
    const row = event.target.closest(".server-row");
    if (row && event.target.closest(".pager, .log-pane")) {
      const kind = row.dataset.logPane;
      if (event.target.closest(".view-toggle")) toggleView(row);
      else if (event.target.closest(".log-prev")) stepPane(kind, -1);
      else if (event.target.closest(".log-next")) stepPane(kind, 1);
      else if (event.target.closest(".log-latest")) jumpLatest(kind);
      else if (event.target.closest(".log-copy")) {
        const state = stateFor(kind);
        copyFullLog(state ? state.selected : "", row.querySelector(".log-note"));
      }
      return;
    }
    const stop = event.target.closest("button[data-stop]");
    const rerun = event.target.closest("button[data-rerun]");
    const button = event.target.closest("button[data-job]");
    if (stop && !stop.disabled) {
      const which = stop.dataset.stop;
      const url = (!which || which === "1" ? "/api/stop" : "/api/stop/" + encodeURIComponent(which)) + machineQuery(stop);
      controlJob(url, "正在停止");
      return;
    }
    if (rerun && !rerun.disabled) { if (confirmRerun(rerun)) controlJob("/api/rerun/" + encodeURIComponent(rerun.dataset.rerun) + machineQuery(rerun), "正在重跑"); return; }
    if (button && !button.disabled) runJob(button.dataset.job, button.dataset.machine);
  });
  serverFold.addEventListener("toggle", function () {
    if (!serverFold.open) return;
    Object.keys(logState).forEach(kind => {
      const state = logState[kind];
      state.shown = "";
      state.at = 0;
      const row = state.rows.find(item => item.name === state.selected);
      showPaneLog(kind, state.selected, row ? row.bytes : 0);
    });
  });
}
const logDownload = document.getElementById("log-download");
if (logDownload) logDownload.onclick = function () {
  const name = logDownload.dataset.name || "";
  if (!name) return;
  const link = document.createElement("a");
  link.href = "/api/log-file/" + encodeURIComponent(name);
  link.download = name.split(":").pop() || "log.txt";
  document.body.appendChild(link);
  link.click();
  link.remove();
};
const logClose = document.getElementById("log-close");
if (logClose) logClose.onclick = function () {
  const box = document.getElementById("log-notice");
  if (box) box.hidden = true;
};
const copyTaskLog = document.getElementById("copy-task-log");
if (copyTaskLog) copyTaskLog.onclick = function () {
  const kind = localLogKind();
  const pane = paneRoot(kind);
  const state = stateFor(kind);
  copyFullLog(state ? state.selected : "", pane ? pane.querySelector(".log-note") : null);
};
const repliesSeed = __REPLIES__;
let replies = repliesSeed;
let repliesSig = "";
let replyIndex = replies.length ? replies.length - 1 : 0;
function showReply() {
  const box = document.getElementById("reply");
  const pick = document.getElementById("reply-pick");
  if (!box || !replies.length) return;
  const item = replies[replyIndex];
  box.innerHTML = item.html || "";
  if (pick) pick.value = String(replyIndex);
}
function fillReplyPick() {
  const pick = document.getElementById("reply-pick");
  if (!pick) return;
  pick.innerHTML = replies.map((item, index) =>
    `<option value="${index}">${esc(item.time || ("第 " + (index + 1) + " 則"))}</option>`
  ).join("");
  pick.onchange = function () {
    replyIndex = Number(pick.value);
    showReply();
  };
}
const replyPrev = document.getElementById("reply-prev");
const replyNext = document.getElementById("reply-next");
if (replyPrev) replyPrev.onclick = function () { if (replyIndex > 0) { replyIndex -= 1; showReply(); } };
if (replyNext) replyNext.onclick = function () { if (replyIndex < replies.length - 1) { replyIndex += 1; showReply(); } };
const replyLatest = document.getElementById("reply-latest");
if (replyLatest) replyLatest.onclick = function () {
  if (!replies.length) return;
  replyIndex = replies.length - 1;
  showReply();
};
fillReplyPick();
showReply();
function paintReplies(items) {
  if (!items || !items.length) return;
  const sig = items.map(item => (item.time || "") + ":" + String(item.html || "").length).join("|");
  if (sig === repliesSig) return;
  const stay = replyIndex === replies.length - 1;
  replies = items;
  repliesSig = sig;
  fillReplyPick();
  if (stay) replyIndex = replies.length - 1;
  showReply();
}
document.querySelector('details[data-fold="task"]').addEventListener("click", event => {
  const stop = event.target.closest("button[data-stop]");
  const rerun = event.target.closest("button[data-rerun]");
  const button = event.target.closest("button[data-job]");
  if (stop && !stop.disabled) {
    const which = stop.dataset.stop;
    const url = (!which || which === "1" ? "/api/stop" : "/api/stop/" + encodeURIComponent(which)) + machineQuery(stop);
    controlJob(url, "正在停止");
    return;
  }
  if (rerun && !rerun.disabled) { if (confirmRerun(rerun)) controlJob("/api/rerun/" + encodeURIComponent(rerun.dataset.rerun) + machineQuery(rerun), "正在重跑"); return; }
  if (button && !button.disabled) runJob(button.dataset.job, button.dataset.machine);
});
let gitPhase = "";
function paintGitNotice(data) {
  const box = document.getElementById("git-notice");
  if (!box) return;
  const headMoved = Boolean(data.head_full && seenHead && data.head_full !== seenHead);
  if (data.head_full) seenHead = data.head_full;
  const syncing = data.sync_state === "syncing";
  if (syncing) gitPhase = "wait";
  else if (gitPhase === "wait" || headMoved) gitPhase = "ready";
  if (gitPhase !== "wait" && gitPhase !== "ready") return;
  box.hidden = false;
  const title = document.getElementById("git-title");
  const text = document.getElementById("git-text");
  const button = document.getElementById("reload-page");
  if (gitPhase === "wait") {
    if (title) title.textContent = "正在更新代碼";
    if (text) text.textContent = "正在更新代碼，請等待更新完成。";
    if (button) button.hidden = true;
  } else {
    if (title) title.textContent = "代碼已更新";
    if (text) text.textContent = "更新已經完成。重整後才會看到新介面。";
    if (button) button.hidden = false;
  }
}
async function refresh() {
  let response;
  try {
    response = await fetch("/api/status");
  } catch (error) {
    document.getElementById("revision").textContent = "連不上控制台，請確認這個程序還在跑";
    return;
  }
  let data;
  try {
    data = await response.json();
  } catch (error) {
    document.getElementById("revision").textContent = "狀態不是有效資料，HTTP " + response.status;
    return;
  }
  if (data.error) {
    document.getElementById("revision").textContent = data.error;
    return;
  }
  paintGitNotice(data);
  const key = JSON.stringify(data);
  if (key === last) return;
  last = key;
  applyStatus(data);
}
function applyStatus(data) {
  try {
  document.getElementById("revision").textContent = `${data.branch} @ ${data.head}，未提交 ${data.dirty_count} 個路徑`;
  paintReplies(data.replies);
  pinSide();
  const busy = Boolean(data.running);
  if (data.running) sawJob = true;
  else if (sawJob) {
    sawJob = false;
    const doneBox = document.getElementById("done-notice");
    const doneTitle = document.getElementById("done-title");
    const doneText = document.getElementById("done-text");
    const ok = data.finished_exit === 0;
    if (doneTitle) doneTitle.textContent = ok ? ((data.finished_title || "任務") + "已完成") : "任務已結束";
    if (doneText) doneText.textContent = ok ? "日誌已留在右側。已完成的任務和對聽保持收起。" : ("exit=" + data.finished_exit);
  if (data.finished_log) {
    const kind = localLogKind();
    const state = stateFor(kind);
    if (state) state.selected = data.finished_log;
  }
    if (doneBox) doneBox.hidden = false;
  }
  if (note) note.textContent = data.copy_note || data.sheetsage_note || data.semantic_note || "";
  const live = document.getElementById("run-live");
  if (live) live.textContent = data.run_detail || "";
  paintSheetsage(data.sheetsage);
  paintSemantic(data.semantic);
  paintRetrain(data.retrain);
  paintH200(data.h200_run);
  lastStatus = data;
  paintServers(data);
  const board = document.getElementById("task-board");
  if (board && data.task_html && data.task_html !== taskSig) {
    taskSig = data.task_html;
    board.innerHTML = data.task_html;
    board.scrollTop = board.scrollHeight;
  }
  document.querySelectorAll("button[data-job]").forEach(button => {
    const id = button.dataset.job;
    if (id === "semantic_12w" || id === "copy_yue2_files" || id === "sheetsage_12w" || id === "retrain_50k") button.disabled = false;
    else if (id === "semantic_probe") button.disabled = Boolean(data.side);
    else button.disabled = busy;
  });
  if (busy && !wasBusy) {
    document.querySelectorAll("details.task-card.task-done[open]").forEach(node => node.removeAttribute("open"));
    const listen = document.querySelector('details[data-fold="listen"]');
    if (listen) listen.removeAttribute("open");
  }
  wasBusy = busy;
  const syncHead = document.getElementById("sync-head");
  if (syncHead && data.sync_head) syncHead.textContent = data.sync_head;
  const syncSteps = document.getElementById("sync-steps");
  if (syncSteps && data.sync_steps) syncSteps.innerHTML = data.sync_steps;
  const copyTaskLogButton = document.getElementById("copy-task-log");
  if (copyTaskLogButton) copyTaskLogButton.hidden = !data.show_copy_log;
  const tree = document.getElementById("code-tree");
  if (tree && data.tree_html && tree.dataset.mark !== (data.tree_mark || "")) {
    tree.innerHTML = data.tree_html;
    tree.dataset.mark = data.tree_mark || "";
  }
  const treeCount = document.getElementById("tree-count");
  if (treeCount && data.tree_count) treeCount.innerHTML = data.tree_count;
  (data.machines || []).forEach(item => {
    const state = stateFor(item.id);
    const active = activeLogName(item);
    let force = "";
    if (item.local && !data.running && data.finished_log && state && !state.selected) state.selected = data.finished_log;
    if (active && state && item.job && item.job !== "idle" && item.job !== "尚未回報" && (item.logs || []).some(row => row.name === active)) {
      if (state.follow !== active) {
        state.follow = active;
        state.selected = "";
        state.shown = "";
        state.at = 0;
        state.stick = true;
      }
      force = active;
    }
    paintPane(item.id, item.logs || [], force);
  });
  } catch (error) {
    document.getElementById("revision").textContent = "頁面填資料失敗：" + error;
  }
}
function machineQuery(button) {
  const machine = button && button.dataset.machine;
  return machine ? "?machine=" + encodeURIComponent(machine) : "";
}
async function controlJob(url, label) {
  const live = document.getElementById("run-live");
  if (live) live.textContent = label;
  const response = await fetch(url, { method: "POST" });
  const data = await response.json();
  if (live) live.textContent = response.ok ? label : (data.error || "無法執行");
  refresh();
}
async function runJob(id, machine) {
  const live = document.getElementById("run-live");
  if (live) live.textContent = "啟動中";
  const url = "/api/run/" + encodeURIComponent(id) + (machine ? "?machine=" + encodeURIComponent(machine) : "");
  const response = await fetch(url, { method: "POST" });
  const data = await response.json();
  if (note) note.textContent = response.ok ? (data.note || "已開始") : (data.error || "無法啟動");
  if (live) live.textContent = response.ok ? "已開始" : (data.error || "無法啟動");
  refresh();
}
async function copyAllMachines(button) {
  const note = document.getElementById("copy-all-note");
  if (!window.confirm("在清單裡所有機器的 /home/ma-user/work/YuE2/ 底下運行 python copy_files_from_s3_roma_sh.py，把 s3 的 yue2_files 複製到各台 /cache/yue2_files。確定嗎？")) return;
  button.disabled = true;
  if (note) note.textContent = "正在送出…";
  try {
    const response = await fetch("/api/copy-all", { method: "POST" });
    const data = await response.json();
    if (note) note.textContent = response.ok ? (data.note || "已送出") : (data.error || "無法送出");
  } catch (error) {
    if (note) note.textContent = "送不出去：" + error;
  }
  button.disabled = false;
  refresh();
}
function pinSide() {
  const bar = document.querySelector(".topbar");
  if (!bar) return;
  const gap = Math.ceil(bar.offsetHeight + parseFloat(getComputedStyle(bar).marginBottom));
  document.documentElement.style.setProperty("--side-top", gap + "px");
}
const SPEC_FFT = 512;
const SPEC_ROWS = 96;
const SPEC_HANN = new Float32Array(SPEC_FFT);
for (let i = 0; i < SPEC_FFT; i++) SPEC_HANN[i] = 0.5 * (1 - Math.cos(2 * Math.PI * i / (SPEC_FFT - 1)));
const specCache = {};
let specMode = "equal";
let viewMode = "wave";
function viewCaption() {
  const kind = viewMode === "wave" ? "波形" : "頻譜";
  const width = specMode === "equal" ? "相同寬度" : "音頻時長比例";
  return "三條" + kind + "使用" + width;
}
function fftInplace(real, imag) {
  const n = real.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      const tr = real[i]; real[i] = real[j]; real[j] = tr;
      const ti = imag[i]; imag[i] = imag[j]; imag[j] = ti;
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = -2 * Math.PI / len;
    const wrLen = Math.cos(ang);
    const wiLen = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let wr = 1, wi = 0;
      for (let k = 0; k < len / 2; k++) {
        const ur = real[i + k], ui = imag[i + k];
        const vr = real[i + k + len / 2] * wr - imag[i + k + len / 2] * wi;
        const vi = real[i + k + len / 2] * wi + imag[i + k + len / 2] * wr;
        real[i + k] = ur + vr;
        imag[i + k] = ui + vi;
        real[i + k + len / 2] = ur - vr;
        imag[i + k + len / 2] = ui - vi;
        const next = wr * wrLen - wi * wiLen;
        wi = wr * wiLen + wi * wrLen;
        wr = next;
      }
    }
  }
}
function analyzeBuffer(buffer) {
  const rate = buffer.sampleRate;
  const left = buffer.getChannelData(0);
  const right = buffer.numberOfChannels > 1 ? buffer.getChannelData(1) : null;
  const stride = Math.max(1, Math.round(rate / 12000));
  const count = Math.floor(left.length / stride);
  const mono = new Float32Array(count);
  for (let i = 0; i < count; i++) {
    const at = i * stride;
    mono[i] = right ? (left[at] + right[at]) * 0.5 : left[at];
  }
  const waveCols = 1400;
  const wave = new Float32Array(waveCols * 2);
  const chunk = Math.max(1, Math.floor(count / waveCols));
  for (let col = 0; col < waveCols; col++) {
    const start = col * chunk;
    const end = Math.min(count, start + chunk);
    let low = 0;
    let high = 0;
    if (end > start) {
      low = mono[start];
      high = mono[start];
      for (let i = start + 1; i < end; i++) {
        const sample = mono[i];
        if (sample < low) low = sample;
        if (sample > high) high = sample;
      }
    }
    wave[col * 2] = low;
    wave[col * 2 + 1] = high;
  }
  const maxCols = 960;
  let hop = Math.floor((count - SPEC_FFT) / maxCols);
  if (hop < 128) hop = 128;
  const cols = Math.max(1, Math.floor((Math.max(count, SPEC_FFT) - SPEC_FFT) / hop));
  const map = new Float32Array(cols * SPEC_ROWS);
  const real = new Float32Array(SPEC_FFT);
  const imag = new Float32Array(SPEC_FFT);
  const half = SPEC_FFT / 2;
  let peak = 1e-8;
  for (let col = 0; col < cols; col++) {
    const start = col * hop;
    for (let i = 0; i < SPEC_FFT; i++) {
      const sample = start + i < count ? mono[start + i] : 0;
      real[i] = sample * SPEC_HANN[i];
      imag[i] = 0;
    }
    fftInplace(real, imag);
    for (let row = 0; row < SPEC_ROWS; row++) {
      const b0 = Math.floor(row * half / SPEC_ROWS);
      const b1 = Math.max(b0 + 1, Math.floor((row + 1) * half / SPEC_ROWS));
      let acc = 0;
      for (let bin = b0; bin < b1; bin++) acc += real[bin] * real[bin] + imag[bin] * imag[bin];
      const mag = Math.sqrt(acc / (b1 - b0));
      map[col * SPEC_ROWS + row] = mag;
      if (mag > peak) peak = mag;
    }
  }
  return { map, cols, rows: SPEC_ROWS, duration: buffer.duration, peak, wave, waveCols };
}
function paintWave(canvas, spec, cssWidth) {
  const height = 148;
  const dpr = window.devicePixelRatio || 1;
  const width = Math.max(80, Math.floor(cssWidth));
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  canvas.width = Math.floor(width * dpr);
  canvas.height = Math.floor(height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#1c1915";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const mid = canvas.height / 2;
  ctx.strokeStyle = "rgba(247,244,238,.28)";
  ctx.beginPath();
  ctx.moveTo(0, mid);
  ctx.lineTo(canvas.width, mid);
  ctx.stroke();
  ctx.fillStyle = "#d7efe4";
  for (let x = 0; x < canvas.width; x++) {
    const col = Math.min(spec.waveCols - 1, Math.floor(x / canvas.width * spec.waveCols));
    const low = spec.wave[col * 2];
    const high = spec.wave[col * 2 + 1];
    const top = mid - high * mid * 0.9;
    const bottom = mid - low * mid * 0.9;
    ctx.fillRect(x, top, 1, Math.max(1, bottom - top));
  }
}
function paintSpec(canvas, spec, cssWidth) {
  const height = 148;
  const dpr = window.devicePixelRatio || 1;
  const width = Math.max(80, Math.floor(cssWidth));
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  canvas.width = Math.floor(width * dpr);
  canvas.height = Math.floor(height * dpr);
  const ctx = canvas.getContext("2d");
  const image = ctx.createImageData(canvas.width, canvas.height);
  const data = image.data;
  for (let y = 0; y < canvas.height; y++) {
    const row = spec.rows - 1 - Math.min(spec.rows - 1, Math.floor(y / canvas.height * spec.rows));
    for (let x = 0; x < canvas.width; x++) {
      const col = Math.min(spec.cols - 1, Math.floor(x / canvas.width * spec.cols));
      const mag = spec.map[col * spec.rows + row] / spec.peak;
      const level = Math.max(0, Math.min(1, (Math.log10(mag + 1e-6) * 20 + 72) / 72));
      const offset = (y * canvas.width + x) * 4;
      data[offset] = Math.min(255, level * 250);
      data[offset + 1] = Math.min(255, Math.max(0, level - 0.18) * 300);
      data[offset + 2] = Math.min(255, Math.max(0, level - 0.55) * 220);
      data[offset + 3] = 255;
    }
  }
  ctx.putImageData(image, 0, 0);
  ctx.fillStyle = "rgba(247,244,238,.85)";
  ctx.font = (11 * dpr) + "px sans-serif";
  ctx.fillText("高頻", 6 * dpr, 16 * dpr);
  ctx.fillText("低頻", 6 * dpr, canvas.height - 8 * dpr);
}
function layoutSpecs() {
  const canvases = [...document.querySelectorAll("canvas.spec")];
  const durations = canvases.map(canvas => (specCache[canvas.dataset.id] || {}).duration || 0);
  const maxDuration = Math.max(1, ...durations);
  const host = document.querySelector(".spec-wrap");
  const full = host ? host.clientWidth : 800;
  canvases.forEach(canvas => {
    const spec = specCache[canvas.dataset.id];
    if (!spec) return;
    const width = specMode === "equal" ? full : Math.max(80, full * spec.duration / maxDuration);
    const box = canvas.parentElement;
    if (box) box.style.width = width + "px";
    const loading = box ? box.querySelector(".spec-loading") : null;
    if (loading) loading.hidden = true;
    if (viewMode === "wave") paintWave(canvas, spec, width);
    else paintSpec(canvas, spec, width);
  });
}
async function loadSpecs() {
  const canvases = [...document.querySelectorAll("canvas.spec")];
  const note = document.getElementById("spec-note");
  if (!canvases.length) return;
  const context = new AudioContext();
  for (const canvas of canvases) {
    if (specCache[canvas.dataset.id]) continue;
    if (note) note.textContent = "正在計算 " + canvas.dataset.id;
    try {
      const response = await fetch("/audio/" + encodeURIComponent(canvas.dataset.id));
      const decoded = await context.decodeAudioData(await response.arrayBuffer());
      specCache[canvas.dataset.id] = analyzeBuffer(decoded);
    } catch (error) {
      const loading = canvas.parentElement.querySelector(".spec-loading");
      if (loading) loading.textContent = "沒有載入";
      if (note) note.textContent = canvas.dataset.id + " 的圖沒有算出來";
    }
  }
  if (context.close) context.close();
  if (note) note.textContent = viewCaption();
  layoutSpecs();
}
const viewButton = document.getElementById("view-mode");
if (viewButton) viewButton.onclick = function () {
  viewMode = viewMode === "wave" ? "spec" : "wave";
  viewButton.textContent = viewMode === "wave" ? "圖形：波形" : "圖形：頻譜";
  const note = document.getElementById("spec-note");
  if (note) note.textContent = viewCaption();
  layoutSpecs();
};
const specButton = document.getElementById("spec-mode");
if (specButton) specButton.onclick = function () {
  specMode = specMode === "equal" ? "relative" : "equal";
  specButton.textContent = specMode === "equal" ? "寬度：等寬" : "寬度：按長度";
  const note = document.getElementById("spec-note");
  if (note) note.textContent = viewCaption();
  layoutSpecs();
};
window.addEventListener("resize", function () {
  if (Object.keys(specCache).length) layoutSpecs();
});
loadSpecs();
function playerAudio(id) {
  return document.querySelector('audio[data-id="' + id + '"]');
}
function clock(seconds) {
  const value = seconds && !Number.isNaN(seconds) ? seconds : 0;
  const minutes = Math.floor(value / 60);
  const remain = value - minutes * 60;
  return String(minutes).padStart(2, "0") + ":" + remain.toFixed(1).padStart(4, "0");
}
let draggingId = "";
function seekTo(canvas, clientX) {
  const audio = playerAudio(canvas.dataset.id);
  const spec = specCache[canvas.dataset.id];
  if (!audio) return;
  const rect = canvas.getBoundingClientRect();
  const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
  const duration = (audio.duration && !Number.isNaN(audio.duration) ? audio.duration : 0) || (spec ? spec.duration : 0);
  if (!duration) return;
  audio.currentTime = ratio * duration;
  const head = canvas.parentElement.querySelector(".playhead");
  if (head) {
    head.style.left = (ratio * 100) + "%";
    head.hidden = false;
  }
}
function bindPlayers() {
  document.querySelectorAll(".play-btn").forEach(button => {
    button.onclick = function () {
      const audio = playerAudio(button.dataset.id);
      if (!audio) return;
      if (!audio.paused) {
        audio.pause();
        button.textContent = "播放";
        return;
      }
      document.querySelectorAll("audio[data-id]").forEach(other => {
        if (other === audio) return;
        other.pause();
        const otherButton = document.querySelector('.play-btn[data-id="' + other.dataset.id + '"]');
        if (otherButton) otherButton.textContent = "播放";
      });
      audio.play();
      button.textContent = "暫停";
    };
  });
  document.querySelectorAll(".restart-btn").forEach(button => {
    button.onclick = function () {
      const audio = playerAudio(button.dataset.id);
      if (!audio) return;
      document.querySelectorAll("audio[data-id]").forEach(other => {
        if (other === audio) return;
        other.pause();
        const otherButton = document.querySelector('.play-btn[data-id="' + other.dataset.id + '"]');
        if (otherButton) otherButton.textContent = "播放";
      });
      audio.currentTime = 0;
      audio.play();
      const playButton = document.querySelector('.play-btn[data-id="' + button.dataset.id + '"]');
      if (playButton) playButton.textContent = "暫停";
    };
  });
  document.querySelectorAll("audio[data-id]").forEach(audio => {
    audio.onended = function () {
      const button = document.querySelector('.play-btn[data-id="' + audio.dataset.id + '"]');
      if (button) button.textContent = "播放";
    };
  });
  document.querySelectorAll("canvas.spec").forEach(canvas => {
    const box = canvas.parentElement;
    if (!box) return;
    box.onpointerdown = function (event) {
      if (event.button !== 0) return;
      draggingId = canvas.dataset.id;
      box.setPointerCapture(event.pointerId);
      seekTo(canvas, event.clientX);
    };
    box.onpointermove = function (event) {
      if (draggingId !== canvas.dataset.id) return;
      seekTo(canvas, event.clientX);
    };
    box.onpointerup = function () { if (draggingId === canvas.dataset.id) draggingId = ""; };
    box.onpointercancel = function () { if (draggingId === canvas.dataset.id) draggingId = ""; };
  });
}
function tickHeads() {
  document.querySelectorAll("canvas.spec").forEach(canvas => {
    const audio = playerAudio(canvas.dataset.id);
    const head = canvas.parentElement.querySelector(".playhead");
    const stamp = canvas.parentElement.parentElement.parentElement.querySelector(".play-time");
    if (!audio) return;
    const duration = (audio.duration && !Number.isNaN(audio.duration) ? audio.duration : 0) || ((specCache[canvas.dataset.id] || {}).duration || 0);
    if (stamp) stamp.textContent = clock(audio.currentTime) + "/" + clock(duration);
    if (!head || !duration) return;
    if (draggingId !== canvas.dataset.id) head.style.left = (audio.currentTime / duration * 100) + "%";
    head.hidden = false;
  });
  requestAnimationFrame(tickHeads);
}
bindPlayers();
tickHeads();
const reloadPage = document.getElementById("reload-page");
if (reloadPage) reloadPage.onclick = function () { location.reload(); };
const copyDone = document.getElementById("copy-done");
if (copyDone) copyDone.onclick = async function () {
  const kind = localLogKind();
  const pane = paneRoot(kind);
  const state = stateFor(kind);
  await copyFullLog(state ? state.selected : "", pane ? pane.querySelector(".log-note") : null);
};
const closeDone = document.getElementById("close-done");
if (closeDone) closeDone.onclick = function () {
  const box = document.getElementById("done-notice");
  if (box) box.hidden = true;
};
pinSide();
window.addEventListener("resize", pinSide);
const taskBoard = document.getElementById("task-board");
if (taskBoard) taskBoard.scrollTop = taskBoard.scrollHeight;
refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>
"""


def reply_text():
    path = ROOT / "agent_instructions.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return "尚無回答。"


def optional_blocks(data):
    narrative_data = data.get("narrative") or {}
    blocks = []
    if narrative_data.get("show_listen"):
        blocks.append(
            '<details class="block" data-fold="listen"><summary>對聽</summary>'
            '<div class="listen-bar"><button id="view-mode" class="ghost" type="button">圖形：波形</button>'
            '<button id="spec-mode" class="ghost" type="button">寬度：等寬</button>'
            '<span class="meter" id="spec-note">三條波形使用相同寬度</span></div>'
            '<p class="meter">013117 的原曲和 v9 往返。004 的三份對聽已從頁面拿掉。</p>'
            f'<div class="players" id="players">{render_players(data.get("artifacts") or [])}</div>'
            "</details>"
        )
    if narrative_data.get("show_questions"):
        questions = data.get("questions") or {}
        blocks.append(
            '<details class="block" open data-fold="questions"><summary>選擇題</summary>'
            f'<p class="meter" id="question-intro">{html.escape(questions.get("intro") or "")}</p>'
            f'<div id="questions">{render_questions(questions)}</div>'
            '<button id="copy-answers" type="button">複製答案</button>'
            '<p id="answer-note" class="meter"></p></details>'
        )
    return "".join(blocks)


SYNC_STEPS = (
    ("ssh", "SSH"),
    ("pull", "拉取"),
    ("dirty", "檢查"),
    ("repo", "建庫"),
    ("remote", "遠端"),
    ("push", "推送"),
    ("verify", "核對"),
    ("done", "完成"),
)
TREE_CACHE = {"head": None, "html": "", "count": ""}


def sync_record():
    path = panel_path("sync_status.json")
    if not path.is_file():
        return {}
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return info if isinstance(info, dict) else {}


def sync_parts():
    info = sync_record()
    state = str(info.get("state") or "unknown")
    step = str(info.get("step") or "")
    sha = str(info.get("sha") or "")
    when = str(info.get("time") or "")
    labels = {"syncing": "正在同步", "synced": "已同步", "unknown": "尚無同步記錄"}
    head = f"{labels.get(state, state)}    {when or '無'}    {sha}".strip()
    order = [key for key, _title in SYNC_STEPS]
    if state == "synced" or step == "done":
        cursor = len(order)
    elif step in order:
        cursor = order.index(step)
    else:
        cursor = -1
    rows = []
    for index, (_key, title) in enumerate(SYNC_STEPS):
        if index < cursor:
            mark, klass = "完成", "done"
        elif index == cursor:
            mark, klass = "進行中", "current"
        else:
            mark, klass = "等待", "wait"
        rows.append(
            f'<li class="sync-step {klass}">{html.escape(title)}</li>'
        )
    return head, "".join(rows)


def change_map():
    info = sync_record()
    state = str(info.get("state") or "unknown")
    raw = info.get("files") if isinstance(info.get("files"), list) else None
    lines = [str(item) for item in raw if str(item).strip()] if raw else []
    if not lines and state != "syncing":
        shown = git_text(["show", "--name-status", "--pretty=format:", "-1"])
        lines = [line for line in shown.splitlines() if line.strip()]
    marks = {}
    for line in lines:
        parts = [part.strip() for part in line.split("\t") if part.strip()]
        if len(parts) < 2:
            continue
        letter = parts[0][0]
        if letter == "R" and len(parts) >= 3:
            marks[parts[2]] = "R"
            marks.setdefault(parts[1], "D")
        elif letter in {"A", "M", "D", "R", "C"}:
            marks[parts[-1]] = letter
        else:
            marks[parts[-1]] = "M"
    return marks


def render_file_tree(listing, marks):
    files = [line.strip() for line in listing.splitlines() if line.strip()]
    root = {}

    def ensure(path, letter):
        node = root
        parts = path.split("/")
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = letter

    seen = set(files)
    for path in files:
        ensure(path, marks.get(path, ""))
    for path, letter in marks.items():
        if path not in seen:
            ensure(path, letter)
    if not root:
        return "<p class='meter'>沒有讀到代碼樹</p>", "沒有讀到代碼樹"

    def tally(node):
        counts = {}
        for value in node.values():
            if isinstance(value, dict):
                for key, count in tally(value).items():
                    counts[key] = counts.get(key, 0) + count
            elif value:
                counts[value] = counts.get(value, 0) + 1
        return counts

    def file_count(node):
        total = 0
        for value in node.values():
            total += file_count(value) if isinstance(value, dict) else 1
        return total

    def tags(counts):
        return "".join(
            f'<span class="tag tag-{html.escape(letter)}">{html.escape(letter)} {counts[letter]}</span>'
            for letter in ("A", "M", "D", "R", "C")
            if counts.get(letter)
        )

    def walk(node, root=False):
        def sort_key(name):
            value = node[name]
            changed = bool(tally(value)) if isinstance(value, dict) else bool(value)
            return (not isinstance(value, dict), not changed, name.lower())

        chunks = []
        for name in sorted(node, key=sort_key):
            value = node[name]
            safe = html.escape(name)
            if isinstance(value, dict):
                counts = tally(value)
                hit = " hit" if counts else ""
                opened = " open" if counts else ""
                chunks.append(
                    "<li><details class=\"dir{hit}\"{opened}>"
                    "<summary><i class=\"chev\"></i><span class=\"name\">{name}/</span>{tags}"
                    "<span class=\"meta\">{count}</span></summary>{children}</details></li>".format(
                        hit=hit,
                        opened=opened,
                        name=safe,
                        tags=tags(counts),
                        count=file_count(value),
                        children=walk(value),
                    )
                )
            else:
                hit = " hit" if value else ""
                tag = f'<span class="tag tag-{html.escape(value)}">{html.escape(value)}</span>' if value else ""
                chunks.append(
                    f'<li><div class="file{hit}">{tag}<span class="name">{safe}</span></div></li>'
                )
        klass = ' class="tree"' if root else ""
        return f"<ul{klass}>{''.join(chunks)}</ul>"

    changed = sum(tally(root).values())
    chips = "".join(
        f'<span class="chip tag-{html.escape(letter)}">{html.escape(f"{letter} {Path(path).name}")}</span>'
        for path, letter in sorted(marks.items())
    )
    caption = (
        f'<span class="tree-label">代碼樹 {file_count(root)} 個文件，本次變更：</span>'
        f'<span class="chip-row">{chips}</span>'
    )
    return walk(root, True), caption


def code_tree():
    marks = change_map()
    head = git_text(["rev-parse", "HEAD"]) or ""
    signature = head + "|" + ",".join(f"{path}:{marks[path]}" for path in sorted(marks))
    if TREE_CACHE["head"] == signature and TREE_CACHE["html"]:
        return TREE_CACHE["html"], signature, TREE_CACHE["count"]
    html_tree, count = render_file_tree(git_text(["ls-files"]), marks)
    TREE_CACHE["head"] = signature
    TREE_CACHE["html"] = html_tree
    TREE_CACHE["count"] = count
    return html_tree, signature, count


def render_markdown(text):
    def inline(value):
        escaped = html.escape(value)
        parts = []
        position = 0
        pattern = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)]+)\)")
        for match in pattern.finditer(escaped):
            parts.append(escaped[position:match.start()])
            if match.group(1) is not None:
                parts.append(f"<code>{match.group(1)}</code>")
            elif match.group(2) is not None:
                parts.append(f"<strong>{match.group(2)}</strong>")
            else:
                parts.append(f'<a href="{match.group(4)}">{match.group(3)}</a>')
            position = match.end()
        parts.append(escaped[position:])
        return "".join(parts)

    def table_cells(line):
        body = line.strip()
        if body.startswith("|"):
            body = body[1:]
        if body.endswith("|"):
            body = body[:-1]
        return [cell.strip() for cell in body.split("|")]

    def table_separator(line):
        cells = table_cells(line)
        return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)

    lines = text.splitlines()
    blocks = []
    paragraph = []
    index = 0

    def flush_paragraph():
        if paragraph:
            blocks.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if line.startswith("```"):
            flush_paragraph()
            index += 1
            code_lines = []
            while index < len(lines) and not lines[index].startswith("```"):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            blocks.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
            continue
        if line.startswith("### "):
            flush_paragraph()
            blocks.append("<h3>" + inline(line[4:]) + "</h3>")
        elif line.startswith("## "):
            flush_paragraph()
            blocks.append("<h2>" + inline(line[3:]) + "</h2>")
        elif line.startswith("# "):
            flush_paragraph()
            blocks.append("<h1>" + inline(line[2:]) + "</h1>")
        elif line.startswith("- "):
            flush_paragraph()
            items = []
            while index < len(lines) and lines[index].startswith("- "):
                items.append("<li>" + inline(lines[index][2:]) + "</li>")
                index += 1
            blocks.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif re.match(r"\d+\. ", line):
            flush_paragraph()
            items = []
            while index < len(lines) and re.match(r"\d+\. ", lines[index]):
                items.append("<li>" + inline(re.sub(r"^\d+\. ", "", lines[index])) + "</li>")
                index += 1
            blocks.append("<ol>" + "".join(items) + "</ol>")
            continue
        elif line.startswith("> "):
            flush_paragraph()
            quotes = []
            while index < len(lines) and lines[index].startswith("> "):
                quotes.append(inline(lines[index][2:]))
                index += 1
            blocks.append("<blockquote><p>" + "<br>".join(quotes) + "</p></blockquote>")
            continue
        elif line.strip() in {"---", "***"}:
            flush_paragraph()
            blocks.append("<hr>")
        elif "|" in line and index + 1 < len(lines) and table_separator(lines[index + 1]):
            flush_paragraph()
            header = table_cells(line)
            index += 2
            body = []
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                cells = table_cells(lines[index])
                body.append("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in cells) + "</tr>")
                index += 1
            head = "<tr>" + "".join(f"<th>{inline(cell)}</th>" for cell in header) + "</tr>"
            blocks.append('<div class="md-table"><table><thead>' + head + "</thead><tbody>" + "".join(body) + "</tbody></table></div>")
            continue
        elif line.strip():
            paragraph.append(line.strip())
        else:
            flush_paragraph()
        index += 1
    flush_paragraph()
    return "".join(blocks)


def reply_history():
    path = ROOT / "public" / "panel_replies.jsonl"
    items = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("text"):
                text = item["text"]
                items.append({
                    "time": item.get("time") or "",
                    "text": text,
                    "html": render_markdown(text),
                })
    if not items:
        text = reply_text()
        items.append({"time": "", "text": text, "html": render_markdown(text)})
    return items


def render_h200_card():
    info = h200_info()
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


def panel_password():
    if not standalone():
        return ""
    try:
        return panel_path("access.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def page_html():
    data = status_payload()
    if data.get("error"):
        revision = data["error"]
    else:
        revision = f'{data["branch"]} @ {data["head"]}，未提交 {data["dirty_count"]} 個路徑'
    pieces = {
        "__REVISION__": html.escape(revision),
        "__PLAYERS__": render_players(data.get("artifacts") or []),
        "__QUESTION_INTRO__": html.escape((data.get("questions") or {}).get("intro") or ""),
        "__QUESTIONS__": render_questions(data.get("questions") or {}),
        "__HEADFULL__": html.escape(data.get("head_full") or ""),
        "__JOBS__": render_jobs(pipeline_view()[1]),
        "__JOBS_ATTR__": "open" if pipeline_view()[1] else "hidden",
        "__REPLY__": render_markdown(reply_text()),
        "__REPLIES__": json.dumps(reply_history(), ensure_ascii=False).replace("<", "\\u003c"),
        "__SYNCHEAD__": html.escape(data.get("sync_head") or ""),
        "__SYNCSTEPS__": data.get("sync_steps") or "",
        "__FILETREE__": data.get("tree_html") or "",
        "__FILEMARK__": html.escape(data.get("tree_mark") or ""),
        "__FILECOUNT__": html.escape(data.get("tree_count") or ""),
        "__COPYLOG__": "" if data.get("show_copy_log") else "hidden",
        "__TASKS__": pipeline_view()[0],
        "__OPTIONAL__": (h200_listen_block() if standalone() else optional_blocks(data)) + diag_block(),
        "__BRAND__": "YuE2 H200" if standalone() else "YuE2 V100",
        "__H200__": render_h200_monitor() if standalone() else render_h200_card(),
        "__FLOWS__": "" if standalone() else render_flows(
            data.get("flow") or {},
            (data.get("narrative") or {}).get("progress") or [],
        ),
    }
    page = PAGE
    for key, value in pieces.items():
        page = page.replace(key, value)
    if standalone():
        page = re.sub(r'<button class="ghost" type="button" data-copy-all="1">.*?</button><span class="copy-all-note" id="copy-all-note"></span>', "", page)
    return page


def render_items(items):
    return "".join(f"<li>{html.escape(str(item))}</li>" for item in items)


def loss8_is_done():
    summary = Path("/cache/yue2_outputs/suno_loss8/summary.txt")
    try:
        if summary.is_file() and summary.read_text(encoding="utf-8").count("abc_loss=") >= 8:
            return True
    except OSError:
        return False
    logs = log_rows()
    if not logs:
        return False
    return "abc_loss8_done=8" in (read_log(logs[0]["name"]) or "")


def batch7_is_done():
    packed = Path("/cache/yue2_outputs/suno_packed")
    if all((packed / f"{index:03d}" / "prefix.npy").is_file() for index in range(1, 8)):
        return True
    logs = log_rows()
    if not logs:
        return False
    return "batch7_done=7" in (read_log(logs[0]["name"]) or "")


def batch7_progress():
    logs = log_rows()
    if not logs:
        return ""
    lines = (read_log(logs[0]["name"]) or "").splitlines()
    ready = [line for line in lines if line.startswith("ready=")]
    stage = next((line for line in reversed(lines) if line.startswith("stage ")), "")
    parts = []
    if ready:
        parts.append(f"已打包 {len(ready)} / 7，最後 {ready[-1]}")
    if stage:
        parts.append(stage)
    return "；".join(parts)


def task_card(state, label, title, detail, button=None):
    actions = []
    if button and state != "running":
        actions.append(f'<button data-job="{html.escape(button["id"])}" type="button">執行</button>')
    if button:
        actions.append(f'<button data-rerun="{html.escape(button["id"])}" class="ghost" type="button">重跑</button>')
    if state == "running":
        stop_name = button["id"] if button else "1"
        actions.append(f'<button data-stop="{html.escape(stop_name)}" class="ghost" type="button">殺死進程</button>')
    action = f'<div class="task-actions">{"".join(actions)}</div>' if actions else ""
    open_attr = "" if state == "done" else " open"
    return (
        f'<details class="task-card task-{state}"{open_attr}>'
        f'<summary><span class="task-label">{html.escape(label)}</span> {html.escape(title)}</summary>'
        f'<p>{html.escape(detail)}</p>{action}</details>'
    )


def task_group(state, label, cards):
    return (
        f'<div class="task-group task-{state}"><h3>{html.escape(label)}</h3>{"".join(cards)}</div>'
    )


PIPELINE = ["transcribe7", "abc_loss8", "free004"]


def task_done(task_id):
    if task_id == "transcribe7":
        return batch7_is_done()
    if task_id == "abc_loss8":
        return loss8_is_done()
    if task_id == "free004":
        return Path("/cache/yue2_outputs/suno_free/suno_004_free/audio.mp3").is_file()
    return False


def job_record(task_id):
    job = dict(JOBS[task_id])
    job["id"] = task_id
    return job


def done_detail(task_id):
    if task_id == "transcribe7":
        return "batch7_done=7，001 到 007 已打包。"
    if task_id == "abc_loss8":
        return "8 首平均 abc_loss=0.4971。000 最低 0.3594，004 最高 0.6875。沒有更新權重。"
    if task_id == "free004":
        return "已生成 217.1 秒，耗時 501.5 秒。樂譜和語義都沒有截斷。"
    return JOBS[task_id]["detail"]


def running_detail(task_id):
    if task_id == "transcribe7":
        return batch7_progress()
    logs = log_rows()
    if not logs:
        return ""
    lines = [line for line in (read_log(logs[0]["name"]) or "").splitlines() if " abc_loss=" in line]
    return lines[-1] if lines else ""


def h200_pilot_view():
    valid = data_root() / "yue2_llm_valid" / "progress.json"
    path = valid if valid.is_file() else data_root() / "yue2_llm_pilot" / "progress.json"
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "尚未開始", "100 首還沒開始。進度會寫在這張卡上。"
    gpus = info.get("gpus") or {}
    parts = []
    for key in sorted(gpus, key=lambda item: int(item)):
        row = gpus[key]
        parts.append(f"GPU {key} {int(row.get('done') or 0)}/{int(row.get('total') or 0)}")
    detail = str(info.get("note") or "")
    if parts and int(info.get("total") or 0) <= 100:
        detail = (detail + " " + "，".join(parts)).strip()
    stage = str(info.get("stage") or "準備中")
    return stage, detail


def h200_worker_logs():
    if not standalone():
        return []
    folder = data_root() / "yue2_retrain" / "logs"
    rows = []
    for gpu in range(8):
        for worker in range(3):
            path = folder / f"gpu{gpu}_w{worker}.log"
            text = ""
            try:
                text = "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-24:])
            except OSError:
                text = ""
            rows.append({
                "id": f"gpu{gpu}_w{worker}",
                "title": f"GPU {gpu} worker {worker}",
                "text": text or "還沒有日誌",
            })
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


def compact_done_note(note):
    """One line for a finished training run: best holdout loss, step and minutes."""
    best = re.search(r"最佳 ([0-9.]+)（第 (\d+) 步）", note or "")
    start = re.search(r"起點 ([0-9.]+)", note or "")
    minutes = re.search(r"訓練 ([0-9.]+) 分", note or "")
    if not best:
        return note or "訓練完成"
    text = f"完成　留出最佳 {best.group(1)}（第 {best.group(2)} 步）"
    if start:
        text += f"，訓練前 {start.group(1)}"
    if minutes:
        text += f"，用時 {minutes.group(1)} 分"
    return text


LONG_RUNS = (
    ("v9code_l1", "L1 全部數據 8 輪（對照）"),
    ("v9code_l2", "L2 rank 32 / alpha 64"),
    ("v9code_l3", "L3 每步 16 首"),
    ("v9code_l4", "L4 LoRA lr 6e-4"),
)
LONG_CACHE = {}
LONG_EVAL_SECONDS = 17.5


def long_run_stats(root):
    """Progress of the four 8-epoch runs, read from their training logs (cached by file size)."""
    plan = {}
    try:
        for item in json.loads((root / "pipeline_plan.json").read_text(encoding="utf-8")).get("runs", []):
            plan[str(item.get("name"))] = item
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    out = []
    for key, label in LONG_RUNS:
        path = root / "logs" / f"train_{key}.log"
        try:
            size = path.stat().st_size
        except OSError:
            continue
        cached = LONG_CACHE.get(key)
        if cached and cached[0] == size:
            out.append(cached[1])
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        steps = re.findall(r"^step=(\d+)/(\d+) loss=(\S+) lr=(\S+) gnorm=\S+ skipped=(\d+) step_s=([0-9.]+)", text, re.M)
        evals = re.findall(r"^eval step=(\d+) holdout=([0-9.]+)", text, re.M)
        epochs_done = {int(a): float(c) for a, _b, c in re.findall(r"^saved_epoch epoch=(\d+) step=(\d+) holdout=([0-9.]+)", text, re.M)}
        base = re.search(r"^baseline holdout=([0-9.]+)", text, re.M)
        final = re.search(r"^final holdout=([0-9.]+) best=([0-9.]+)@step(\d*)", text, re.M)
        saved_best = re.findall(r"^saved_best step=(\d+) holdout=([0-9.]+)", text, re.M)
        item = {"key": key, "label": label, "step": 0, "total": 0, "pct": 0.0, "epoch": 0,
                "epochs": int((plan.get(key) or {}).get("epochs") or 8), "loss": None, "skipped": 0, "step_s": 0.0,
                "base": float(base.group(1)) if base else None,
                "latest": float(evals[-1][1]) if evals else None,
                "best": min((float(v) for _s, v in saved_best), default=None),
                "epoch_holdout": epochs_done, "elapsed": 0.0, "remain": None, "done": bool(final), "lr": ""}
        if steps:
            last = steps[-1]
            step_no, total = int(last[0]), int(last[1])
            recent = [float(row[2]) for row in steps[-10:] if row[2] not in ("nan", "inf")]
            times = [float(row[5]) for row in steps[-20:]]
            per = sum(times) / len(times) if times else 0.0
            every = int((plan.get(key) or {}).get("eval_every") or 100)
            left = max(0, total - step_no)
            item.update(step=step_no, total=total, pct=round(step_no * 100 / total, 1) if total else 0.0,
                        loss=sum(recent) / len(recent) if recent else None, skipped=int(last[4]), step_s=per,
                        lr=last[3], elapsed=step_no * per + (step_no // every) * LONG_EVAL_SECONDS,
                        remain=left * per + (left // every + 1) * LONG_EVAL_SECONDS)
            spe = total / item["epochs"] if item["epochs"] else 0
            item["epoch"] = min(item["epochs"], int((step_no - 1) // spe) + 1) if spe else 0
        if final:
            item.update(done=True, pct=100.0, remain=0.0, best=float(final.group(2)), latest=float(final.group(1)))
        LONG_CACHE[key] = (size, item)
        out.append(item)
    return out


def h200_run_view():
    root = data_root() / "yue2_retrain"
    try:
        progress = json.loads((root / "progress.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        progress = {}
    stage = str(progress.get("stage") or "等待確認")
    alive = h200_workers_alive()
    if not alive and stage not in {"驗證完成", "完成", "過擬合完成"}:
        stage = "等待確認"
    done = int(progress.get("done") or 0)
    total = int(progress.get("total") or 2000)
    failed = int(progress.get("failed") or 0)
    try:
        failed = max(failed, sum(1 for line in (root / "failures.tsv").read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()))
    except OSError:
        pass
    gen_pct = (done * 100 / total) if total else 0
    started = float(progress.get("gen_started") or 0)
    elapsed = max(0.0, time.time() - started) if started else 0.0
    ready_dir = root / "logs" / "ready"
    workers_file = root / "logs" / "workers.txt"
    expect = 0
    if workers_file.is_file():
        expect = sum(1 for line in workers_file.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    ready = sum(1 for path in ready_dir.glob("gpu*_w*") if path.is_file()) if ready_dir.is_dir() else 0
    if stage == "載入權重":
        gen_pct = (ready * 100 / expect) if expect else 0
        gen_text = f"載入權重 {ready} / {expect}　到齊後開始生成 {total} 首　預計約 9.6 小時，不含載入時間"
    elif done >= 1 and elapsed > 0 and total > done and stage in {"轉譜與 v9", "推理"}:
        remain = elapsed / done * (total - done)
        gen_text = (
            f"生成 {done} / {total}（{gen_pct:.1f}%）　失敗 {failed}　已跑 {format_span(elapsed)}　剩餘約 {format_span(remain)}"
        )
    elif done >= total > 0 or stage in {"驗證訓練", "過擬合完成", "驗證完成", "完成"}:
        used = f"　用時 {format_span(elapsed)}" if elapsed else ""
        gen_text = f"生成 {done} / {total}（100%）　失敗 {failed}{used}"
        gen_pct = 100
    else:
        hint = str(progress.get("latency") or "預計約 9.6 小時，完成幾首後改用實測")
        gen_text = f"生成 {done} / {total}（{gen_pct:.1f}%）　失敗 {failed}　{hint}"
    train_note = str(progress.get("train_note") or "")
    holdout_n = min(100, total // 2)
    train_songs = int(progress.get("train_pool") or 0) or max(total - holdout_n, 0)
    forecast_steps = max(1, -(-train_songs // 8) * 2) if train_songs else 1
    forecast = forecast_steps * 4.2 + (forecast_steps // 40 + 1) * 20 + 60
    found = re.search(r"第 (\d+)/(\d+) 步.*每步 ([0-9.]+) 秒", train_note)
    best_found = re.search(r"目前最佳 ([0-9.]+)", train_note)
    best_tail = f"　留出最佳 {best_found.group(1)}" if best_found else ""
    if found:
        step_no = int(found.group(1))
        step_total = int(found.group(2))
        per_step = float(found.group(3))
        train_pct = step_no * 100 / step_total if step_total else 0
        ran = step_no * per_step
        left = max(0, step_total - step_no) * per_step
        train_text = (
            f"訓練 {step_no} / {step_total} 步（{train_pct:.1f}%）　已跑 {format_span(ran)}　剩餘約 {format_span(left)}{best_tail}"
        )
    elif stage in {"過擬合完成", "驗證完成", "完成"}:
        spent = float(progress.get("train_seconds") or 0)
        train_pct = 100
        train_text = f"訓練完成　用時 {format_span(spent)}" if spent else "訓練完成"
        if stage == "完成" and train_note:
            train_text = compact_done_note(train_note)
    elif stage == "驗證訓練":
        train_pct = 0
        train_text = f"訓練準備中　{train_note}"
    else:
        train_pct = 0
        train_text = f"訓練 0 / {forecast_steps} 步（0%）　預計約 {format_span(forecast)}，生成結束後自動開始"
    tb_dir = root / "tb_full"
    tb_note = "尚未寫入。正式開跑後這裡會顯示 loss、留出損失和每步秒數。"
    for latest in (root / "tb_full" / "llm-full-a" / "tb_latest.json", root / "tb_latest.json"):
        try:
            tb_note = latest.read_text(encoding="utf-8")
            break
        except OSError:
            continue
    runs = []
    for key, label in (
        ("b", "B 學習率 1/3"),
        ("c", "C rank 32"),
        ("d", "D 學習率 1/10"),
        ("e", "E 學習率 1/5"),
        ("f", "F 只訓 LoRA"),
        ("g", "G rank 32 學習率 1/3"),
        ("h", "H 只訓 LoRA 學習率 1e-4"),
        ("i", "I 只訓 LoRA 學習率 6.7e-5"),
        ("j", "J 只訓 LoRA rank 32"),
        ("k", "K 只訓 LoRA rank 4"),
    ):
        try:
            extra = json.loads((root / f"progress_{key}.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        extra_stage = str(extra.get("stage") or "")
        extra_note = str(extra.get("train_note") or "")
        extra_found = re.search(r"第 (\d+)/(\d+) 步.*每步 ([0-9.]+) 秒", extra_note)
        extra_best = re.search(r"目前最佳 ([0-9.]+)", extra_note)
        extra_tail = f"　留出最佳 {extra_best.group(1)}" if extra_best else ""
        if extra_found:
            n, m, per = int(extra_found.group(1)), int(extra_found.group(2)), float(extra_found.group(3))
            pct = n * 100 / m if m else 0
            text = f"訓練 {n} / {m} 步（{pct:.1f}%）　已跑 {format_span(n * per)}　剩餘約 {format_span(max(0, m - n) * per)}{extra_tail}"
        elif extra_stage == "完成":
            pct, text = 100, compact_done_note(extra_note)
        else:
            pct, text = 0, extra_note or "訓練準備中"
        runs.append({"text": f"{label}　{text}", "pct": round(pct, 1)})
    long_runs = long_run_stats(root)
    if long_runs:
        train_text = ""
    elif runs:
        train_text = f"A 預設　{train_text}"
    return {
        "stage": stage,
        "gpus": "0–7",
        "gen_text": gen_text,
        "gen_pct": round(gen_pct, 1),
        "train_text": train_text,
        "train_pct": round(train_pct, 1),
        "train_runs": runs,
        "long_runs": long_runs,
        "long_note": train_note if long_runs else "",
        "long_ref": "起點（未訓練）3.8509　對照 W2（1865 首、4 輪學習率降到底）3.0583",
        "tb_dir": str(tb_dir),
        "tb_note": tb_note,
        "task_line": gen_text,
    }


def render_h200_monitor():
    return (
        '<details class="block" open data-fold="h200-run"><summary>H200 推理與訓練</summary>'
        '<div id="h200-monitor"><p class="meter">正在讀取這一輪的生成、失敗、訓練和時延。</p></div>'
        "</details>"
    )


def append_h200_valid(cards):
    info = h200_run_view()
    stage = info["stage"]
    if stage in {"過擬合完成", "完成", "驗證完成"}:
        state = "done"
    elif stage == "等待確認":
        state = "ready"
    else:
        state = "running"
    cards.append(task_card(state, stage, "推理與訓練", info["gen_text"] + "。" + info["train_text"]))


def append_h200_demo(cards, visible):
    title = "H200 跑通推理、轉譜、語義"
    detail = JOBS["h200_demo"]["detail"]
    record = job_record("h200_demo")
    if observed_job() == "h200_demo":
        cards.append(task_card("running", "正在進行", title, detail, record))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record))
        visible.append(record)


def pipeline_view():
    if standalone():
        cards = []
        append_h200_valid(cards)
        return "".join(cards), []
    running = observed_job()
    cards = []
    visible = []
    started = False
    for number, task_id in enumerate(PIPELINE, 1):
        task = JOBS[task_id]
        title = f"{number}. {task['title']}"
        if running == task_id:
            detail = running_detail(task_id) or task["detail"]
            cards.append(task_card("running", "正在進行", title, detail, job_record(task_id)))
            started = True
        elif task_done(task_id):
            cards.append(task_card("done", "已完成", title, done_detail(task_id)))
        elif not visible and not running:
            record = job_record(task_id)
            state = "next" if number > 1 else "ready"
            label = "可以開始下一步" if number > 1 else "可以開始"
            cards.append(task_card(state, label, title, task["detail"], record))
            visible.append(record)
            started = True
        else:
            cards.append(task_card("later", "之後", title, task["detail"]))
    listen_title = f"{len(PIPELINE) + 1}. 對聽第 004 首"
    if listen_recorded():
        cards.append(task_card(
            "done", "已完成", listen_title,
            "整體很像。旋律只有部分段落接近。段落對得上。伴奏接近原曲。人聲自然。",
        ))
        probe_title = f"{len(PIPELINE) + 2}. 32GB 顯存探針"
        probe_detail = JOBS["fit32_probe"]["detail"]
        if running == "fit32_probe":
            cards.append(task_card("running", "正在進行", probe_title, probe_detail, job_record("fit32_probe")))
        elif probe_is_done():
            cards.append(task_card("done", "已完成", probe_title, "峰值 9.54 GiB，abc_loss=0.3594。沒有更新權重。"))
            update_title = f"{len(PIPELINE) + 3}. 32GB 小更新"
            update_detail = JOBS["fit32_update"]["detail"]
            if running == "fit32_update":
                cards.append(task_card("running", "正在進行", update_title, update_detail, job_record("fit32_update")))
            elif update_is_done():
                cards.append(task_card("done", "已完成", update_title, "8 首各一步已完成。峰值 9.85 GiB。新權重在 fit32-suno8。"))
                listen_new = f"{len(PIPELINE) + 4}. 用新權重生成 004"
                listen_detail = JOBS["free004_fit32"]["detail"]
                if running == "free004_fit32":
                    cards.append(task_card("running", "正在進行", listen_new, listen_detail, job_record("free004_fit32")))
                elif Path("/cache/yue2_outputs/suno_free/suno_004_fit32/audio.mp3").is_file():
                    cards.append(task_card("done", "已完成", listen_new, "已生成 224.0 秒，耗時 517.2 秒。樂譜和語義都沒有截斷。"))
                    compare_title = f"{len(PIPELINE) + 5}. 三份對聽"
                    compare_detail = "整體差不多。旋律是新權重更接近。段落、伴奏、人聲和基模差不多。先停在這裡。"
                    if narrative().get("fit32_listen_done"):
                        cards.append(task_card("done", "已完成", compare_title, compare_detail))
                        append_v9(cards, visible, running)
                    else:
                        cards.append(task_card(
                            "next", "請對聽", compare_title,
                            "播放原曲、基模生成和新權重生成。選完選擇題後按複製答案。",
                        ))
                else:
                    record = job_record("free004_fit32")
                    cards.append(task_card("next", "下一步", listen_new, listen_detail, record))
                    visible.append(record)
            else:
                record = job_record("fit32_update")
                cards.append(task_card("next", "下一步", update_title, update_detail, record))
                visible.append(record)
        else:
            record = job_record("fit32_probe")
            cards.append(task_card("next", "下一步", probe_title, probe_detail, record))
            visible.append(record)
    elif listen_is_current():
        cards.append(task_card("next", "請對聽", listen_title, "播放原曲和這次生成。選完選擇題後按複製答案。"))
    else:
        cards.append(task_card("later", "之後", listen_title, "播放原曲和這次生成。選完選擇題後按複製答案。"))
    append_semantic_batch(cards, visible, running)
    append_copy_files(cards, visible)
    append_retrain(cards, visible)
    return "".join(cards), visible


def append_v9(cards, visible, running):
    title = f"{len(PIPELINE) + 6}. 一首 v9 往返"
    detail = JOBS["v9_one"]["detail"]
    if running == "v9_one":
        cards.append(task_card("running", "正在進行", title, detail, job_record("v9_one")))
    elif v9_one_done():
        cards.append(task_card("done", "已完成", title, "索引 116122 條。語義碼 4370 幀，往返 174.8 秒，峰值 9.91 GiB。SheetSage 已寫出。"))
        append_sheetsage(cards, visible, running)
    else:
        record = job_record("v9_one")
        cards.append(task_card("next", "下一步", title, detail, record))
        visible.append(record)


def v9_one_done():
    return Path("/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/audio.mp3").is_file()


def sheetsage_batch_done():
    return Path("/cache/yue2_outputs/suno12w_abc/upload_done.txt").is_file()


def append_sheetsage(cards, visible, running):
    del running
    title = f"{len(PIPELINE) + 7}. 四台分批轉譜"
    detail = JOBS["sheetsage_12w"]["detail"]
    record = job_record("sheetsage_12w")
    active, pending, idle, view_running = sheetsage_fleet()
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
        visible.append(record)
    append_semantic_probe(cards, visible)


def semantic_batch_done():
    return Path("/cache/yue2_outputs/suno12w_semlat/batch_done.txt").is_file()


def copy_request_view():
    for snap in remote_snapshots():
        if snap.get("job") == "copy_yue2_files":
            COPY_COMMAND.pop(snap.get("id"), None)
    return dict(COPY_COMMAND)


def append_copy_files(cards, visible):
    title = "新服務器複製 yue2_files"
    detail = JOBS["copy_yue2_files"]["detail"]
    record = job_record("copy_yue2_files")
    running = [snap.get("label") or snap.get("id") for snap in remote_snapshots() if snap.get("job") == "copy_yue2_files"]
    pending = [row["name"] for row in copy_rows() if COPY_COMMAND.get(row["id"]) in ("start", "rerun") and row["name"] not in running]
    if narrative().get("copy_done") and not running and not pending:
        cards.append(task_card("done", "已完成", title, "五台生成機器的 /cache/yue2_files 已經複製完成。"))
        return
    if running:
        cards.append(task_card("running", "正在進行", title, "正在複製：" + "、".join(str(name) for name in running), record))
    elif pending:
        cards.append(task_card("running", "已送出", title, "已送到 " + "、".join(pending) + "，約 10 秒內會開始。", record))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record))
        visible.append(record)


def append_semantic_batch(cards, visible, running):
    del running
    title = "五台分片語義與 latent"
    detail = JOBS["semantic_12w"]["detail"]
    record = job_record("semantic_12w")
    active, pending, idle = semantic_fleet()
    shards = len(extractor_rows()) or 5
    if active or pending:
        text = "只在 34178 上抽。8 張 GPU 各 2 個進程。四台閒置機器改去分批轉譜。"
        if active:
            text += "正在跑：" + "、".join(active) + "。"
        if pending:
            text += "已送到 " + "、".join(pending) + "，約 10 秒內開始。"
        if idle:
            text += "還沒開始：" + "、".join(idle) + "。按重跑會把這 " + str(shards) + " 台一起改成分片。"
        cards.append(task_card("running", "正在進行" if active else "已送出", title, text, record))
    elif narrative().get("semantic_done"):
        cards.append(task_card("done", "已完成", title, "五台的語義碼和 latent 已完成。"))
    else:
        cards.append(task_card("ready", "可以開始", title, detail, record))
        visible.append(record)


def append_retrain(cards, visible):
    title = "五台批量推理 5 萬首"
    detail = JOBS["retrain_50k"]["detail"]
    record = job_record("retrain_50k")
    active, pending, idle = retrain_fleet()
    view = retrain_view()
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
        visible.append(record)
    else:
        cards.append(task_card(
            "ready", "可以開始", title,
            detail + " 依先前 217 秒音頻花 501 秒估算每台約 6 天；按 12-03 的實際速度（每台 3 到 4 小時 150 多首）約 9 天。"
            "這段時間 OBS 上不會有新文件，重啟或清盤會丟掉該台全部進度。",
            record,
        ))
        visible.append(record)


def semantic_probe_done():
    folder = Path("/cache/yue2_outputs/suno12w_semantic_probe/suno_cn_013117_0")
    return (folder / "semantic.npy").is_file() and (folder / "latent.npy").is_file()


def append_semantic_probe(cards, visible):
    title = f"{len(PIPELINE) + 8}. 剩餘顯存語義測試"
    detail = JOBS["semantic_probe"]["detail"]
    with LOCK:
        side = CURRENT.get("side_job")
    if side == "semantic_probe":
        cards.append(task_card("running", "正在進行", title, detail, job_record("semantic_probe")))
    elif semantic_probe_done():
        cards.append(task_card("done", "已完成", title, "30 秒語義碼和 10 秒 latent 已寫出。"))
    else:
        record = job_record("semantic_probe")
        cards.append(task_card("next", "可以同時做", title, detail, record))
        visible.append(record)


def update_is_done():
    for row in log_rows():
        text = read_log(row["name"]) or ""
        if "saved=/cache/yue2_ckpts/fit32-suno8" in text and "base_unchanged=" in text:
            return True
    return False


def probe_is_done():
    for row in log_rows():
        text = read_log(row["name"]) or ""
        if "peak_gib=" in text and "no weights were updated" in text:
            return True
    return False


def listen_recorded():
    return bool(narrative().get("listen_done"))


def listen_is_current():
    with LOCK:
        if CURRENT["job"] is not None:
            return False
    return all(task_done(task_id) for task_id in PIPELINE) and not listen_recorded()


def copy_log_visible():
    with LOCK:
        running = CURRENT["job"]
        exit_code = CURRENT["exit"]
    return running is not None or exit_code is not None


def gpu_name_html(index, name):
    text = f"GPU {index}: {name}"
    marker = "V100-"
    if marker in text:
        head, tail = text.split(marker, 1)
        return html.escape(head + marker) + "<br>" + html.escape(tail)
    return html.escape(text)


def render_gpus(rows):
    if not rows:
        return "<p>沒有讀到 nvidia-smi</p>"
    cards = []
    for gpu in rows:
        try:
            util = max(0, min(100, int(float(gpu["util"]))))
            used_mib = float(gpu["memory_used"])
            total_mib = float(gpu["memory_total"])
            # This host's H200 cards report about 143771 MiB. A smaller total
            # means the query missed the real capacity, so keep the bar honest.
            if standalone() and total_mib < 100000:
                total_mib = 143771.0
            mem_pct = 0 if total_mib <= 0 else max(0.0, min(100.0, 100.0 * used_mib / total_mib))
            mem_text = f'{used_mib / 1024:.1f}/{total_mib / 1024:.1f} GB · {mem_pct:.0f}%'
        except (TypeError, ValueError):
            util, mem_pct = 0, 0.0
            mem_text = f'{gpu["memory_used"]}/{gpu["memory_total"]} MiB'
        cards.append(
            f'<div class="gpu-line"><strong>{gpu_name_html(gpu["index"], gpu["name"])}</strong>'
            f'<small>利用率: {util}%</small>'
            f'<div class="bar"><div style="width:{util}%"></div></div>'
            f'<small>顯存: {html.escape(mem_text)}</small>'
            f'<div class="bar mem"><div style="width:{mem_pct:.1f}%"></div></div></div>'
        )
    return "".join(cards)


def generates_songs(catalog):
    return str(catalog.get("port") or "") != "34456" and (catalog.get("role") or "") != "view"


def render_gpu_progress(gpus, retrain, catalog):
    """One bar per GPU, same row height as the GPU lines so the two sit side by side."""
    rows = {int(item["gpu"]): item for item in (retrain.get("gpus") or []) if isinstance(item, dict)}
    indexes = []
    for gpu in gpus:
        try:
            indexes.append(int(gpu.get("index")))
        except (TypeError, ValueError):
            continue
    if not indexes:
        indexes = sorted(rows)
    if not indexes:
        return '<p class="meter">尚未回報</p>'
    if not rows and not generates_songs(catalog):
        return '<p class="meter">這台不參與 5 萬首生成</p>'
    workers = max(1, min(8, len(indexes)))
    out = []
    for index in indexes:
        item = rows.get(index)
        if item:
            total = max(1, int(item.get("total") or 0))
            done = int(item.get("done") or 0)
            failed = int(item.get("failed") or 0)
            pct = max(0.0, min(100.0, 100.0 * done / total))
            text = f"GPU {index}　生成 {done} / {total}（{pct:.1f}%）" + (f"　失敗 {failed}" if failed else "")
        else:
            total = PER_MACHINE_SONGS // workers
            pct = 0.0
            text = f"GPU {index}　尚未開始 0 / {total}"
        out.append(f'<div class="prog-line"><small>{html.escape(text)}</small>'
                   f'<div class="bar"><div style="width:{pct:.1f}%"></div></div></div>')
    return "".join(out)


def progress_note(retrain, catalog):
    if not generates_songs(catalog):
        return ""
    done = int(retrain.get("done") or 0)
    total = int(retrain.get("total") or 0) or PER_MACHINE_SONGS
    uploaded = int(retrain.get("uploaded") or 0)
    text = f"生成 {done}/{total}　上傳 {uploaded}"
    if retrain.get("eta"):
        text += "　" + str(retrain["eta"])
    return text


def render_code(artifacts):
    parts = []
    for row in artifacts:
        state = f'{row["bytes"]} bytes' if row.get("exists") else "不存在"
        klass = "ok" if row.get("exists") else "miss"
        parts.append(
            f'<p><strong>{html.escape(row["label"])}</strong> '
            f'<span class="{klass}">{html.escape(state)}</span><br>'
            f'<code>{html.escape(row["path"])}</code></p>'
        )
    return "".join(parts)


def render_players(artifacts):
    parts = []
    for row in artifacts:
        exists = bool(row.get("exists"))
        state = f'{row["bytes"] / (1024 * 1024):.1f} MB' if exists else "不存在"
        klass = "ok" if exists else "miss"
        ident = html.escape(row["id"])
        body = ""
        if exists:
            body = (
                f'<audio data-id="{ident}" preload="auto" src="/audio/{ident}"></audio>'
                f'<div class="spec-row"><div class="transport">'
                f'<button class="play-btn" data-id="{ident}" type="button">播放</button>'
                f'<button class="restart-btn ghost" data-id="{ident}" type="button">從頭播放</button>'
                f'<span class="play-time" data-id="{ident}">00:00.0/00:00.0</span></div>'
                f'<div class="spec-wrap"><div class="spec-box">'
                f'<canvas class="spec" data-id="{ident}"></canvas>'
                f'<div class="playhead" hidden></div><div class="spec-loading">載入中</div>'
                f"</div></div></div>"
            )
        parts.append(
            f'<div class="player"><div class="player-head"><h3>{html.escape(row["label"])} '
            f'<span class="{klass}">{html.escape(state)}</span></h3>'
            f'<code>{html.escape(row["path"])}</code></div>{body}</div>'
        )
    return "".join(parts)


def render_questions(payload):
    blocks = []
    for index, question in enumerate(payload.get("questions") or [], 1):
        options = "".join(
            '<label><input type="radio" name="{name}" value="{label}">{label}</label>'.format(
                name=html.escape(question["id"]),
                label=html.escape(option["label"]),
            )
            for option in question.get("options") or []
        )
        blocks.append(
            f'<div class="q" data-question="{html.escape(question["id"])}" '
            f'data-prompt="{html.escape(question["prompt"])}">'
            f'<strong>{index}. {html.escape(question["prompt"])}</strong>'
            f'<div class="choice">{options}</div></div>'
        )
    return "".join(blocks)


def render_flows(payload, progress=None):
    labels = {"done": "已完成", "current": "目前", "later": "之後", "blocked": "受阻"}
    sections = []
    for flow in payload.get("flows") or []:
        stages = flow.get("stages") or []
        meter = ""
        if flow.get("total"):
            meter = f'已完成 {flow["done"]} / {flow["total"]}。目前：{flow.get("current_title") or "未標明"}。'
        open_flow = " open" if any(stage.get("status") == "current" for stage in stages) else ""
        stage_html = []
        for index, stage in enumerate(stages, 1):
            status = stage.get("status") or ""
            open_stage = " open" if status == "current" else ""
            extra = ""
            if status == "current":
                extra = (
                    '<div class="step-split"><div><p class="meter">目前進度</p>'
                    + '<ul class="step-list">' + render_items(progress or []) + "</ul>"
                    + '<p id="run-live" class="run-live"></p>'
                    + '<div id="sheetsage-bar" hidden></div><div id="semantic-bar" hidden></div><div id="retrain-bar" hidden></div></div><div><p class="meter">下一步</p>'
                    + '<ul class="step-list">' + render_items(stage.get("next") or []) + "</ul>"
                    + "</div></div>"
                )
            stage_html.append(
                f'<details class="stage-fold"{open_stage}><summary>'
                f'<span class="badge {html.escape(status)}">{html.escape(labels.get(status, status))}</span>'
                f'{index}. {html.escape(stage.get("title") or "")}</summary>'
                f'<p>{html.escape(stage.get("detail") or "")}</p>{extra}</details>'
            )
        sections.append(
            f'<details class="block"{open_flow}><summary>{html.escape(flow.get("title") or "")}</summary>'
            f'<p class="meter">{html.escape(meter)}</p>{"".join(stage_html)}</details>'
        )
    return "".join(sections)


def render_jobs(jobs):
    return "".join(
        f'<div class="job"><div><strong>{html.escape(job["title"])}</strong>'
        f'<p>{html.escape(job["detail"])}</p></div>'
        f'<button data-job="{html.escape(job["id"])}" type="button">執行</button></div>'
        for job in jobs
    )


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_log_download(self, name):
        target = resolve_log_path(name)
        if target is None:
            self.send_json(404, {"error": "log not found"})
            return
        filename = name.split(":")[-1] or "log.txt"
        filename = "".join(ch for ch in filename if ch.isalnum() or ch in "._-") or "log.txt"
        size = target.stat().st_size
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with target.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def send_audio(self, file_path):
        if not file_path.is_file():
            self.send_json(404, {"error": "audio not found"})
            return
        size = file_path.stat().st_size
        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            bounds = range_header[6:].split(",", 1)[0].split("-", 1)
            if bounds[0]:
                start = int(bounds[0])
            if len(bounds) > 1 and bounds[1]:
                end = int(bounds[1])
            end = min(end, size - 1)
            if start < 0 or start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = 206
        length = end - start + 1
        try:
            self.send_response(status)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with file_path.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def allowed(self):
        password = panel_password()
        if not password:
            if standalone():
                self.send_json(503, {"error": "missing access.txt"})
                return False
            return True
        import base64
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                decoded = base64.b64decode(header.split(" ", 1)[1].strip()).decode("utf-8")
            except Exception:
                decoded = ""
            _user, _, secret = decoded.partition(":")
            if secret == password:
                return True
        body = "需要登入".encode("utf-8")
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="YuE2 H200"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return False
        return False

    def do_GET(self):
        if not self.allowed():
            return
        path = unquote(urlparse(self.path).path)
        if path in ("/website_pic.png", "/favicon.ico"):
            icon = ROOT / "public" / "website_pic.png"
            if not icon.is_file():
                self.send_json(404, {"error": "icon not found"})
                return
            body = icon.read_bytes()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                return
            return
        if path in ("/", "/index.html"):
            body = page_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/status":
            self.send_json(200, status_payload())
            return
        if path == "/api/diag":
            self.send_json(200, diag_view())
            return
        if path.startswith("/audio/"):
            audio_id = path[len("/audio/"):]
            chosen = next((item for item in listen_targets() if item[0] == audio_id), None)
            if chosen is None:
                self.send_json(404, {"error": "unknown audio"})
                return
            self.send_audio(chosen[2])
            return
        if path.startswith("/api/log-full/"):
            payload = full_log_payload(unquote(path[len("/api/log-full/"):]))
            if payload is None:
                self.send_json(404, {"error": "log not found"})
                return
            self.send_json(200, payload)
            return
        if path.startswith("/api/log-file/"):
            self.send_log_download(unquote(path[len("/api/log-file/"):]))
            return
        if path.startswith("/api/log/"):
            view = read_log_view(path[len("/api/log/"):])
            if view is None:
                self.send_json(404, {"error": "log not found"})
                return
            self.send_json(200, view)
            return
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed():
            return
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        machine = (parse_qs(parsed.query).get("machine") or [""])[0]
        if machine and not safe_log_part(machine):
            self.send_json(400, {"error": "bad machine"})
            return
        if path == "/api/diag":
            code, payload = start_diag("full" in parse_qs(parsed.query))
            self.send_json(code, payload)
            return
        prefix = "/api/run/"
        if path.startswith(prefix):
            code, payload = start_job(path[len(prefix):], machine)
            self.send_json(code, payload)
            return
        if path == "/api/copy-all":
            code, payload = fan_copy_all()
            self.send_json(code, payload)
            return
        if path == "/api/stop/copy_yue2_files":
            code, payload = route_copy("stop", machine)
            self.send_json(code, payload)
            return
        if path == "/api/stop":
            code, payload = stop_job()
            self.send_json(code, payload)
            return
        if path == "/api/stop/retrain_50k":
            code, payload = route_retrain("stop", machine)
            self.send_json(code, payload)
            return
        if path == "/api/stop/sheetsage_12w":
            code, payload = route_sheetsage("stop", machine)
            self.send_json(code, payload)
            return
        if path == "/api/stop/semantic_12w":
            code, payload = route_semantic("stop", machine)
            self.send_json(code, payload)
            return
        if path == "/api/stop/semantic_probe":
            code, payload = stop_side()
            self.send_json(code, payload)
            return
        rerun = "/api/rerun/"
        if path.startswith(rerun):
            code, payload = rerun_job(path[len(rerun):], machine)
            self.send_json(code, payload)
            return
        self.send_json(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        message = f"{self.address_string()} {fmt % args}"
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[panel] {stamp} {message}"
        with QUIET_LOCK:
            previous = QUIET["line"]
            same = QUIET["key"] == message
            QUIET["key"] = message
            QUIET["line"] = line
            if previous is None:
                print(line, end="", flush=True)
            elif same:
                pad = max(0, len(previous) - len(line))
                print("\r" + line + (" " * pad), end="", flush=True)
            else:
                print("\n" + line, end="", flush=True)


class PanelServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main():
    global START_HEAD, SERVER
    START_HEAD = git_text(["rev-parse", "HEAD"])
    SERVER = PanelServer((HOST, PORT), Handler)
    threading.Thread(target=watch_git, daemon=True).start()
    threading.Thread(target=publish_machine_loop, daemon=True).start()
    threading.Thread(target=diag_service_loop, daemon=True).start()
    print(f"panel http://{HOST}:{PORT}", flush=True)
    print(f"logs {LOG_DIR}", flush=True)
    try:
        SERVER.serve_forever()
    except KeyboardInterrupt:
        return
    SERVER.server_close()
    if RESTART:
        os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    main()
