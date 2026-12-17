"""The HTTP server: page, /api/* routes and the main loop."""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from . import content, diag, h200, jobs, listen, logs, procs, review, status, system, views
from .config import HOST, LOG_DIR, PORT, QUIET, QUIET_LOCK, ROOT, STATE, STATIC_DIR, panel_path, standalone


def panel_password():
    if not standalone():
        return ""
    try:
        return panel_path("access.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


COPY_ALL_BUTTON = (
    '<button class="ghost" type="button" data-copy-all="1">全部複製 yue2_files</button>'
    '<button class="ghost" type="button" data-sync-code="1">同步代碼到華北一</button>'
    '<span class="copy-all-note" id="copy-all-note"></span>'
)
STATIC_FILES = {"panel.css": "text/css; charset=utf-8", "panel.js": "text/javascript; charset=utf-8"}


def static_stamp():
    """Changes when the html, css or js change: used as ?v= so browsers cache them until then."""
    parts = []
    for name in ("panel.html", *STATIC_FILES):
        try:
            info = (STATIC_DIR / name).stat()
            parts.append(f"{info.st_mtime_ns}{info.st_size}")
        except OSError:
            parts.append("0")
    return hashlib.md5("|".join(parts).encode()).hexdigest()[:10]


def page_html():
    """The page: the static template filled with what is known at load time. Everything else arrives via /api/status."""
    git = system.git_summary()
    sync_head, sync_steps = content.sync_parts()
    tree_html, tree_mark, tree_count = content.code_tree()
    revision = f'{git["branch"]} @ {git["head"]}，未提交 {git["dirty"]} 個路徑'
    standalone_page = standalone()
    pieces = {
        "__ASSET__": static_stamp(),
        "__BRAND__": "YuE2 H200" if standalone_page else "YuE2 V100",
        "__REVISION__": html.escape(revision),
        "__HEADFULL__": html.escape(git["head_full"]),
        "__REPLY__": content.reply_html(-1),
        "__REPLYSTAMP__": html.escape(content.reply_stamp()),
        "__SYNCHEAD__": html.escape(sync_head),
        "__SYNCSTEPS__": sync_steps,
        "__FILETREE__": tree_html,
        "__FILEMARK__": html.escape(tree_mark),
        "__FILECOUNT__": html.escape(tree_count),
        "__TASKS__": views.pipeline_view(),
        "__LISI__": views.lisi_page(),
        "__DIAG__": diag.diag_block(),
        "__H200__": h200.render_h200_monitor() if standalone_page else h200.render_h200_card(),
        "__REVIEW__": review.render_card(),
        "__COPYALL__": "" if standalone_page else COPY_ALL_BUTTON,
        "__STANDALONE__": "1" if standalone_page else "0",
    }
    page = (STATIC_DIR / "panel.html").read_text(encoding="utf-8")
    for key, value in pieces.items():
        page = page.replace(key, value)
    return page


def json_ready(value):
    """Browser JSON.parse rejects NaN and Infinity. Training loss can be nan; keep the status body valid."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    return value


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code, payload):
        body = json.dumps(json_ready(payload), ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_log_download(self, name):
        target = logs.resolve_log_path(name)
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

    def send_file(self, target, content_type, filename):
        if target is None or not Path(target).is_file():
            self.send_json(404, {"error": "not found"})
            return
        target = Path(target)
        size = target.stat().st_size
        try:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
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

    def send_audio(self, target):
        """An mp3 with HTTP Range support, so browsers can seek without downloading the whole file."""
        if target is None:
            self.send_json(404, {"error": "audio not found"})
            return
        size = target.stat().st_size
        chosen = listen.parse_range(self.headers.get("Range", ""), size)
        if chosen is False:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start, end = chosen if chosen else (0, size - 1)
        try:
            self.send_response(206 if chosen else 200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            if chosen:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            with target.open("rb") as handle:
                handle.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = handle.read(min(1024 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def send_static(self, name):
        kind = STATIC_FILES.get(name)
        target = STATIC_DIR / name
        if kind is None or not target.is_file():
            self.send_json(404, {"error": "not found"})
            return
        body = target.read_bytes()
        try:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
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
            query = parse_qs(urlparse(self.path).query)
            known = {"tree": (query.get("tree") or [""])[0], "wl": (query.get("wl") or [""])[0],
                     "run": (query.get("run") or [""])[0]}
            self.send_json(200, status.status_payload(known))
            return
        if path == "/api/replies":
            latest_text, latest_html = content.reply_at(-1)
            self.send_json(200, {"times": content.reply_times(), "stamp": content.reply_stamp(),
                                 "latest_html": latest_html, "latest_text": latest_text})
            return
        if path.startswith("/api/reply/"):
            tail = path[len("/api/reply/"):]
            if not tail.isdigit():
                self.send_json(404, {"error": "bad index"})
                return
            text, rendered = content.reply_at(int(tail))
            self.send_json(200, {"html": rendered, "text": text})
            return
        if path.startswith("/static/"):
            self.send_static(path[len("/static/"):])
            return
        if path == "/review/pack.zip":
            self.send_file(review.pack_zip(), "application/zip", "yue2_review_pack.zip")
            return
        if path == "/review":
            body = review.page_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/abc":
            body = listen.page_html(listen.abc_dir(), "/abc/file", "a b c 對照").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/abc/file/"):
            folder, _, name = path[len("/abc/file/"):].partition("/")
            self.send_audio(listen.resolve_file(folder, name, listen.abc_dir()))
            return
        if path == "/suno-check/pack.zip":
            packed = listen.suno_pack()
            if packed is not None:
                self.send_file(packed, "application/zip", "yue2_suno_check.zip")
                return
            root = listen.suno_check_dir()
            dest = root / "_pack.zip"
            count = listen.write_mp3_zip(root, dest) if root.is_dir() else 0
            if not count:
                dest.unlink(missing_ok=True)
                self.send_json(404, {"error": "還沒有 mp3"})
                return
            self.send_file(dest, "application/zip", "suno-check.zip")
            return
        if path == "/suno-check":
            body = listen.page_html(listen.suno_check_dir(), "/suno-check/file").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/suno-check/file/"):
            folder, _, name = path[len("/suno-check/file/"):].partition("/")
            self.send_audio(listen.resolve_file(folder, name, listen.suno_check_dir()))
            return
        if path == "/api/train-run":
            name = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
            row = progress.train_detail(name)
            if row is None:
                self.send_json(404, {"error": "找不到這個訓練"})
                return
            self.send_json(200, {"row": row})
            return
        if path == "/infer-listen/pack.zip":
            query = parse_qs(urlparse(self.path).query)
            name = (query.get("run") or [""])[0]
            root = listen.infer_run_dir(name)
            if root is None:
                self.send_json(404, {"error": "找不到這個輸出"})
                return
            dest = root / "_pack.zip"
            count = listen.write_mp3_zip(root, dest)
            if not count:
                dest.unlink(missing_ok=True)
                self.send_json(404, {"error": "還沒有 mp3"})
                return
            self.send_file(dest, "application/zip", name + ".zip")
            return
        if path == "/infer-listen":
            query = parse_qs(urlparse(self.path).query)
            name = (query.get("run") or [""])[0]
            root = listen.infer_run_dir(name)
            if root is None:
                body = "<p>還沒有這次的推理輸出。</p>".encode("utf-8")
            else:
                body = listen.page_html(root, "/infer-listen/file/" + name, "推理對聽").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/infer-listen/file/"):
            parts = path[len("/infer-listen/file/"):].split("/")
            if len(parts) == 3:
                root = listen.infer_run_dir(parts[0])
                self.send_audio(listen.resolve_file(parts[1], parts[2], root) if root else None)
            else:
                self.send_json(404, {"error": "not found"})
            return
        if path == "/train-listen/pack.zip":
            query = parse_qs(urlparse(self.path).query)
            name = (query.get("run") or [""])[0]
            root = listen.train_steps_dir()
            if name and "/" not in name and "\\" not in name and name not in (".", ".."):
                nested = root / name
                if nested.is_dir():
                    root = nested
            dest = root / "_pack.zip"
            count = listen.write_mp3_zip(root, dest)
            if not count:
                dest.unlink(missing_ok=True)
                self.send_json(404, {"error": "還沒有 mp3"})
                return
            label = (name or "train") + ".zip"
            self.send_file(dest, "application/zip", label)
            return
        if path == "/train-listen":
            query = parse_qs(urlparse(self.path).query)
            name = (query.get("run") or [""])[0]
            root = listen.train_steps_dir()
            if name and "/" not in name and "\\" not in name and name not in (".", ".."):
                nested = root / name
                if nested.is_dir():
                    root = nested
            prefix = "/train-listen/file" + (("/" + name) if root != listen.train_steps_dir() else "")
            body = listen.page_html(root, prefix, "訓練權重對聽").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/train-listen/file/"):
            parts = path[len("/train-listen/file/"):].split("/")
            if len(parts) == 3:
                self.send_audio(listen.resolve_file(parts[1], parts[2], listen.train_steps_dir() / parts[0]))
            elif len(parts) == 2:
                self.send_audio(listen.resolve_file(parts[0], parts[1], listen.train_steps_dir()))
            else:
                self.send_json(404, {"error": "not found"})
            return
        if path == "/listen/pack.zip":
            root = listen.sets_dir()
            dest = root / "_pack.zip"
            count = listen.write_mp3_zip(root, dest) if root.is_dir() else 0
            if not count:
                dest.unlink(missing_ok=True)
                self.send_json(404, {"error": "還沒有 mp3"})
                return
            self.send_file(dest, "application/zip", "listen.zip")
            return
        if path == "/abc/pack.zip":
            root = listen.abc_dir()
            dest = root / "_pack.zip"
            count = listen.write_mp3_zip(root, dest) if root.is_dir() else 0
            if not count:
                dest.unlink(missing_ok=True)
                self.send_json(404, {"error": "還沒有 mp3"})
                return
            self.send_file(dest, "application/zip", "abc.zip")
            return
        if path == "/listen":
            body = listen.page_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/listen/file/"):
            folder, _, name = path[len("/listen/file/"):].partition("/")
            self.send_audio(listen.resolve_file(folder, name))
            return
        if path == "/api/diag":
            self.send_json(200, diag.diag_view())
            return
        if path.startswith("/api/log-full/"):
            payload = logs.full_log_payload(unquote(path[len("/api/log-full/"):]))
            if payload is None:
                self.send_json(404, {"error": "log not found"})
                return
            self.send_json(200, payload)
            return
        if path.startswith("/api/log-file/"):
            self.send_log_download(unquote(path[len("/api/log-file/"):]))
            return
        if path.startswith("/api/log/"):
            view = logs.read_log_view(path[len("/api/log/"):])
            if view is None:
                self.send_json(404, {"error": "log not found"})
                return
            self.send_json(200, view)
            return
        if path == "/api/retrain-ids":
            self.send_json(200, jobs.gather_done_ids())
            return
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed():
            return
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        machine = (parse_qs(parsed.query).get("machine") or [""])[0]
        if machine and not logs.safe_log_part(machine):
            self.send_json(400, {"error": "bad machine"})
            return
        if path == "/api/diag":
            query = parse_qs(parsed.query)
            mode = (query.get("mode") or ["full" if "full" in query else "short"])[0]
            code, payload = diag.start_diag(mode)
            self.send_json(code, payload)
            return
        prefix = "/api/run/"
        if path.startswith(prefix):
            chosen = None
            body = self.raw_text()
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            if body:
                try:
                    data = json.loads(body)
                except json.JSONDecodeError:
                    data = {}
                if isinstance(data, dict) and isinstance(data.get("machines"), list):
                    chosen = [str(item) for item in data["machines"] if str(item)]
            code, payload = jobs.start_job(path[len(prefix):], machine, chosen)
            self.send_json(code, payload)
            return
        if path == "/api/retrain-upload":
            code, payload = jobs.upload_retrain()
            self.send_json(code, payload)
            return
        if path == "/api/retrain-ids":
            code, payload = jobs.request_done_ids()
            self.send_json(code, payload)
            return
        if path == "/api/shell":
            script = self.raw_text()
            if script is None:
                self.send_json(400, {"error": "指令太長"})
                return
            code, payload = jobs.start_shell(machine, script)
            self.send_json(code, payload)
            return
        if path == "/api/stop/panel_shell":
            code, payload = jobs.stop_shell(machine)
            self.send_json(code, payload)
            return
        if path == "/api/copy-all":
            code, payload = jobs.fan_copy_all()
            self.send_json(code, payload)
            return
        if path == "/api/sync-code":
            code, payload = jobs.start_sync_code(machine)
            self.send_json(code, payload)
            return
        if path == "/api/abc-listen":
            body = self.raw_text()
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            try:
                data = json.loads(body) if body else {}
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            code, payload = jobs.start_abc(data.get("machine") or machine, data.get("keys") or [])
            self.send_json(code, payload)
            return
        if path == "/api/stop/copy_yue2_files":
            code, payload = jobs.route_copy("stop", machine)
            self.send_json(code, payload)
            return
        if path == "/api/stop":
            code, payload = procs.stop_job()
            self.send_json(code, payload)
            return
        if path == "/api/prompt-files":
            self.send_json(200, {"songs": jobs.read_prompt_dir()})
            return
        if path == "/api/fixed-listen":
            self.send_json(200, {"songs": jobs.read_fixed_listen()})
            return
        if path == "/api/infer-sync":
            body = self.raw_text()
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            try:
                data = json.loads(body) if body else {}
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            code, payload = jobs.start_infer_sync(data.get("machine") or "", data.get("run") or "")
            self.send_json(code, payload)
            return
        if path == "/api/custom-listen":
            body = self.raw_text(limit=200000)
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            try:
                data = json.loads(body) if body else {}
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            code, payload = jobs.start_custom_listen(data, data.get("machine") or "")
            self.send_json(code, payload)
            return
        if path == "/api/train-listen":
            body = self.raw_text()
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            try:
                data = json.loads(body) if body else {}
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            code, payload = jobs.start_train_listen(
                data.get("out"), data.get("step"), data.get("gpus") or data.get("gpu") or 0,
                data.get("machine") or "", data.get("songs") or 2, data.get("prompts") or "")
            self.send_json(code, payload)
            return
        if path == "/api/stop/train_listen":
            code, payload = jobs.stop_train_listen()
            self.send_json(code, payload)
            return
        if path == "/api/train":
            body = self.raw_text()
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            try:
                data = json.loads(body) if body else {}
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            code, payload = jobs.start_train(
                data.get("mode"), data.get("gpus") or [], data.get("model"),
                data.get("machine") or "", data.get("params") or {})
            self.send_json(code, payload)
            return
        if path == "/api/stop/suno_train":
            code, payload = jobs.stop_train()
            self.send_json(code, payload)
            return
        if path == "/api/stop/retrain_50k":
            code, payload = jobs.route_retrain("stop", machine)
            self.send_json(code, payload)
            return
        if path == "/api/lisi-pkgs":
            body = self.raw_text()
            if body is None:
                self.send_json(400, {"error": "內容太長"})
                return
            chosen = None
            if body:
                try:
                    data = json.loads(body)
                except json.JSONDecodeError:
                    data = {}
                if isinstance(data, dict) and isinstance(data.get("machines"), list):
                    chosen = [str(item) for item in data["machines"] if str(item)]
            code, payload = jobs.install_lisi_pkgs(chosen)
            self.send_json(code, payload)
            return
        if path == "/api/stop/lisi_abc_v9":
            code, payload = jobs.route_lisi("stop", machine)
            self.send_json(code, payload)
            return
        rerun = "/api/rerun/"
        if path.startswith(rerun):
            code, payload = jobs.rerun_job(path[len(rerun):], machine)
            self.send_json(code, payload)
            return
        self.send_json(404, {"error": "not found"})

    def raw_text(self, limit=12000):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return ""
        if length > limit:
            return None
        if length <= 0:
            return ""
        return self.rfile.read(length).decode("utf-8", "replace")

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
    STATE["head"] = system.git_text(["rev-parse", "HEAD"])
    STATE["since"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        STATE["server"] = PanelServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f"panel bind {HOST}:{PORT} failed: {exc}. Another process is still listening on this port.", flush=True)
        raise
    threading.Thread(target=procs.watch_git, daemon=True).start()
    threading.Thread(target=jobs.publish_machine_loop, daemon=True).start()
    threading.Thread(target=diag.diag_service_loop, daemon=True).start()
    print(f"panel http://{HOST}:{PORT}", flush=True)
    print(f"logs {LOG_DIR}", flush=True)
    try:
        STATE["server"].serve_forever()
    except KeyboardInterrupt:
        return
    STATE["server"].server_close()
    if STATE["restart"]:
        os.execv(sys.executable, [sys.executable, *sys.argv])
