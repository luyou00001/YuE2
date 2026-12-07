"""Paths, the four runnable jobs and the shared mutable state of the panel.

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
    return Path("/public/sun")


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
    "sheetsage_12w": {
        "title": "四台分批轉譜",
        "detail": "四台閒置機器各 8 張 GPU、每張 4 個進程，按索引切成 4 份。已經上傳的 ABC 會跳過。按重跑會先停掉 34456 上的整份轉譜。語義那台不動。",
        "script": "suno12w_sheetsage.py",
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
}

# Shared state. Mutated in place everywhere, never rebound.
LOCK = threading.Lock()
CURRENT = {"job": None, "log": None, "started": None, "exit": None, "finished_id": None, "proc": None, "pid": None}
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
QUIET_LOCK = threading.Lock()
QUIET = {"key": None, "line": None}
# head: git HEAD when the panel started; restart: set by the git watcher; server: the HTTP server.
STATE = {"head": "", "restart": False, "server": None}
