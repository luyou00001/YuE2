"""Paths, the two runnable jobs and the shared mutable state of the panel.

Other modules import names from here. The dicts below are mutated in place and never rebound,
so `from .config import CURRENT` gives every module the same object.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def data_root():
    chosen = os.environ.get("YUE2_DATA", "").strip()
    if chosen:
        return Path(chosen)
    if Path("/cache").is_dir():
        return Path("/cache")
    return Path("/public/sunchoi")


def standalone():
    """True on the H200 box (YUE2_STANDALONE=1), False on the V100 machines."""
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
STATIC_DIR = Path(__file__).resolve().parent / "static"

JOBS = {
    "copy_yue2_files": {
        "title": "新服務器複製 yue2_files",
        "detail": "在清單裡的六台機器同時執行 copy_files_from_s3_roma_sh.py，把 s3 的 yue2_files 複製到各台 /cache/yue2_files。/cache 被清空後用這個重新複製。",
        "script": "copy_files_from_s3_roma_sh.py",
        "at_root": True,
    },
    "sync_code_north": {
        "title": "同步代碼到華北一",
        "detail": "把這台機器上的 YuE2 倉庫複製到 s3://bucket-1857/z60109380/sun_data_processing/yue2_code/日期時間。",
        "script": "sync_code_north.py",
    },
    "lisi_abc_v9": {
        "title": "六台提取 240 萬 ABC 和 v9",
        "detail": "六台 V100 一起抽。順序是 94 萬、suno_134w、最後是 suno_10w。suno_10w 全是純音樂，沒有歌詞是正常的。每台用 nvidia-smi 看得到的卡，最多 8 張，一張卡一個 worker。權重讀 /cache/yue2_files 的 MERT、SheetSage2 和 v9 head。輸出在各台 /cache/yue2_lisi_240w_abc_v9。abc 和 token 照重訓的目錄。audio、prompt、latent 不另寫。已有的檔會跳過。",
        "script": "lisi_abc_v9.py",
    },
    "retrain_50k": {
        "title": "六台批量推理 5 萬首",
        "detail": "六台各 8 個 GPU worker，共 48 個，平均分配還沒生成的歌（public/retrain_done_ids.txt 裡已完成的不重做）。機器按清單順序編號，編號決定它拿哪 8 份。/cache 和 OBS 的路徑一樣，也和 H200 一樣：{audio、prompt、abc、token、latent、meta}/batch_XXXXX/batch_YYYYY，XXXXX 是歌在 5 萬首清單裡的位置（每 1 萬一個），YYYYY 每 100 首。生成時只寫 /cache，不碰 OBS；該台分到的歌都生成完才一次過上傳。按重跑只會停掉再開始，已生成的歌保留，正在做的那幾首會重做。每個 worker 做完 6 首就換新進程，內存或 RSS 超線也會換，避免內存慢慢吃滿。",
        "script": "yue2_retrain.py",
    },
}

# Shared state. Mutated in place everywhere, never rebound.
LOCK = threading.Lock()
CURRENT = {"job": None, "log": None, "started": None, "exit": None, "finished_id": None, "proc": None, "pid": None}
REMOTE_COMMAND = {"action": "", "at": ""}
COPY_COMMAND = {}
COPY_ERROR = {"text": ""}
RETRAIN_COMMAND = {}
LISI_COMMAND = {}
RETRAIN_PROGRESS = {"at": 0.0, "done": 0, "total": 0, "failed": 0, "eta": "", "oldest": 0, "newest": 0, "uploaded": 0, "gpus": []}
RETRAIN_KEYS = ("done", "total", "failed", "eta", "oldest", "newest", "uploaded", "gpus")
QUIET_LOCK = threading.Lock()
QUIET = {"key": None, "line": None}
# head: git HEAD when the panel started; restart: set by the git watcher; server: the HTTP server.
DIAG_SERVICE = {"stage": "idle", "since": 0.0, "last_stamp": "", "last_done": "", "error": "", "error_at": ""}
STATE = {"head": "", "restart": False, "server": None, "since": ""}
