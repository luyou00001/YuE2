"""Log files: list, read (tail, full, download) and upload to OBS."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from . import machines
from .config import LOG_DIR, LOG_TAIL_BYTES, LOG_TAIL_LINES, panel_path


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
                mox.file.copy(str(source), f"{machines.OBS_MACHINES}/{machine}/logs/{filename}")
                LOG_UPLOAD_STAMP[key] = sig
            uploaded.append(entry)
        except Exception:
            continue
    return uploaded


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
        uri = f"{machines.OBS_MACHINES}/{machine}/logs/{filename}"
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
