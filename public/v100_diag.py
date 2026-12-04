#!/usr/bin/env python3
"""Collect the facts needed to see why batch generation stopped counting.

One text report per machine: a summary, the GPUs, the generation processes, the
progress files, the job log and the OBS link. The V100 panel runs this from a button
on every generation server and joins the answers; it also works by hand:

    cd /home/ma-user/work/YuE2 && python3 public/v100_diag.py            # short
    cd /home/ma-user/work/YuE2 && python3 public/v100_diag.py --full     # long

Nothing here writes into the generation tree or changes a process. Every command has a
time limit; a command that does not answer is reported as such, which is itself a clue.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OBS_ROOT = "s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain"
JOB_PATTERN = r"yue2_retrain|h200_retrain|v100_panel|moxing|suno12w|copy_files_from_s3"
ERROR_PATTERN = re.compile(
    r"Traceback|Error|error|fail|Killed|OOM|out of memory|CUDA|moxing|upload|Timeout|timed out|Xid", re.I)


def run(args, timeout=10, limit=6000, shell=False):
    try:
        done = subprocess.run(args, shell=shell, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=timeout, check=False)
        text = done.stdout or ""
    except subprocess.TimeoutExpired:
        return f"(超過 {timeout} 秒沒有回應)"
    except OSError as exc:
        return f"(無法執行：{exc})"
    text = text.rstrip()
    if len(text) > limit:
        text = text[:limit] + f"\n... (截掉 {len(text) - limit} 字)"
    return text or "(沒有輸出)"


def ago(seconds):
    if seconds is None:
        return "沒有"
    seconds = max(0, seconds)
    if seconds < 90:
        return f"{seconds:.0f} 秒前"
    if seconds < 5400:
        return f"{seconds / 60:.1f} 分鐘前"
    return f"{seconds / 3600:.1f} 小時前"


def tail_lines(path, count, max_bytes=400000):
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
            raw = handle.read()
    except OSError as exc:
        return [f"(讀不到 {path}：{exc})"]
    lines = raw.decode("utf-8", errors="replace").splitlines()
    return [line[:260] for line in lines[-count:]]


def section(title, body):
    return f"\n===== {title} =====\n{str(body).rstrip()}\n"


def gpu_table():
    fields = "index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,clocks.sm"
    text = run(["nvidia-smi", f"--query-gpu={fields},clocks_throttle_reasons.active", "--format=csv"], 15)
    if "not a valid field" in text.lower() or "invalid" in text.lower() or "unknown" in text.lower():
        text = run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv"], 15)
    return text


def gpu_numbers():
    text = run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits"], 15)
    rows = []
    for line in text.splitlines():
        parts = [item.strip() for item in line.split(",")]
        if len(parts) == 4 and all(item.replace(".", "").isdigit() for item in parts):
            rows.append((int(parts[0]), float(parts[1]), float(parts[2]), float(parts[3])))
    return rows


def process_rows():
    text = run(["ps", "-eo", "pid,ppid,stat,etimes,pcpu,pmem,rss,wchan:18,args", "--sort=-pcpu"], 10, limit=200000)
    lines = text.splitlines()
    if len(lines) < 2:
        return text, [], []
    head, rest = lines[0], lines[1:]
    me = str(os.getpid())
    kept = [line[:240] for line in rest if re.search(JOB_PATTERN, line) and "grep" not in line
            and " ps -eo" not in line and line.split(None, 1)[0] != me]
    workers = []
    for line in kept:
        match = re.search(r"--worker\s+(\d+)", line)
        if match and re.search(r"retrain\.py", line):
            parts = line.split(None, 8)
            workers.append({"pid": parts[0], "worker": int(match.group(1)), "stat": parts[2],
                            "age": float(parts[3]) if parts[3].isdigit() else 0.0, "cpu": parts[4]})
    return head, kept, workers


def stack_dump(pid, limit_lines):
    if shutil.which("py-spy") is None:
        return "(py-spy 沒裝，看不到進程停在哪一行)"
    text = run(["py-spy", "dump", "--pid", str(pid)], 20, limit=20000)
    return "\n".join(text.splitlines()[:limit_lines])


def scan_done(root):
    """.ok markers: root/batch_XXXXX/batch_YYYYY/audio/<id>.ok (current layout) and
    root/audio/batch_XXXXX/... (the older kind-first layout)."""
    stamps, per_batch = [], Counter()
    sources = sorted(path for path in root.glob("batch_*") if path.is_dir()) if root.is_dir() else []
    if (root / "audio").is_dir():
        sources.append(root / "audio")
    for source in sources:
        base = root if source.parent == root and source.name.startswith("batch_") else source
        for dirpath, _dirs, files in os.walk(source):
            for name in files:
                if not name.endswith(".ok"):
                    continue
                try:
                    stamp = os.stat(os.path.join(dirpath, name)).st_mtime
                except OSError:
                    continue
                stamps.append((stamp, name[:-3]))
                try:
                    per_batch[Path(dirpath).relative_to(base).parts[0]] += 1
                except (ValueError, IndexError):
                    per_batch["."] += 1
    stamps.sort()
    return stamps, per_batch


def progress_report(root, now):
    stamps, per_batch = scan_done(root)
    out = [f"目錄 {root}（{'存在' if root.is_dir() else '不存在'}）"]
    shard = root / "shard.txt"
    if shard.is_file():
        out.append("shard.txt：" + shard.read_text(encoding="utf-8", errors="replace").strip())
    out.append(f"已完成 {len(stamps)} 首（.ok 標記）" + ("；按批次：" + "，".join(
        f"{name} {count}" for name, count in sorted(per_batch.items())) if per_batch else ""))
    newest = stamps[-1][0] if stamps else None
    oldest = stamps[0][0] if stamps else None
    out.append(f"最早一首 {ago(now - oldest) if oldest else '沒有'}，最近一首 {ago(now - newest) if newest else '沒有'}")
    rates = []
    for label, span in (("10 分鐘", 600), ("1 小時", 3600), ("6 小時", 21600)):
        rates.append(f"近 {label} {sum(1 for stamp, _ in stamps if now - stamp <= span)} 首")
    out.append("；".join(rates))
    if stamps:
        out.append("最近 6 首：" + "，".join(f"{name}（{ago(now - stamp)}）" for stamp, name in stamps[-6:][::-1]))
    work = root / "work"
    if work.is_dir():
        try:
            folders = sorted((path for path in work.iterdir() if path.is_dir()), key=lambda path: path.stat().st_mtime)
        except OSError:
            folders = []
        out.append(f"work 目錄裡正在做的歌 {len(folders)} 首（越舊越久沒收尾）：")
        for path in folders[:12]:
            try:
                names = sorted(item.name for item in path.iterdir())[:6]
                out.append(f"  {path.name} 建立於 {ago(now - path.stat().st_ctime)}，最後變動 {ago(now - path.stat().st_mtime)}，"
                           f"裡面 {','.join(names) or '空'}")
            except OSError:
                continue
    else:
        out.append("沒有 work 目錄")
    failures = root / "failures.tsv"
    failed = 0
    if failures.is_file():
        rows = [line for line in failures.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        failed = len(rows)
        kinds = Counter(line.split("\t", 1)[-1][:70] for line in rows)
        out.append(f"失敗 {failed} 首；最常見：" + "；".join(f"{text} ×{count}" for text, count in kinds.most_common(4)))
        out.append("最近 8 行失敗：")
        out.extend("  " + line[:240] for line in rows[-8:])
    else:
        out.append("沒有 failures.tsv（沒有失敗記錄）")
    return "\n".join(out), len(stamps), newest, failed


def log_report(logs, panel_log, tail, now):
    out = []
    files = []
    if logs.is_dir():
        files = sorted((path for path in logs.glob("*.log") if path.is_file()), key=lambda path: path.stat().st_mtime,
                       reverse=True)
    job_logs = [path for path in files if "retrain" in path.name] or files
    out.append(f"日誌目錄 {logs}，共 {len(files)} 份；最近幾份：")
    for path in files[:5]:
        stat = path.stat()
        out.append(f"  {path.name}  {stat.st_size} 位元組，最後寫入 {ago(now - stat.st_mtime)}")
    last_write = None
    if job_logs:
        main = job_logs[0]
        last_write = main.stat().st_mtime
        lines = tail_lines(main, 3000)
        done_lines = [line for line in lines if "done=" in line and "song=" in line]
        fail_lines = [line for line in lines if line.startswith("fail ")]
        out.append(f"\n[{main.name}] 最近 3000 行裡有 done 行 {len(done_lines)}、fail 行 {len(fail_lines)}。")
        marks = [line for line in tail_lines(main, 100000, max_bytes=3000000)
                 if re.search(r"worker_start|worker_done|retrain_start|retrain_failed|retrain_done|jsonl_recopy|cleared", line)]
        out.append("流程標記行（worker_start、worker_done、retrain_failed 等，最多 30 行）：")
        out.extend("  " + line for line in marks[-30:])
        errors = [line for line in lines if ERROR_PATTERN.search(line) and "done=" not in line]
        out.append("最後 12 行像錯誤的日誌：" if errors else "沒有看起來像錯誤的日誌行。")
        out.extend("  " + line for line in errors[-12:])
        out.append(f"\n日誌末尾 {tail} 行：")
        out.extend("  " + line for line in tail_lines(main, tail))
    else:
        out.append("沒有任何 .log")
    if panel_log is not None and panel_log.is_file():
        out.append(f"\n[panel.log] 最後寫入 {ago(now - panel_log.stat().st_mtime)}，末尾 12 行：")
        out.extend("  " + line for line in tail_lines(panel_log, 12))
    return "\n".join(out), last_write


def machine_report(cache, repo):
    boot = run(["uptime", "-s"], 5)
    lines = [f"開機時間 {boot}，{run(['uptime', '-p'], 5)}"]
    lines.append(f"{cache} 內容：\n" + run(f"ls -la --time-style=+%m-%d_%H:%M '{cache}' 2>&1 | head -n 25", 8, shell=True))
    marks = []
    for rel in ("yue2_files/YuE2-3B", "yue2_files/YuE2-Vae", "yue2_panel/machine_id", "yue2_retrain/shard.txt"):
        marks.append(f"  {rel}：{'有' if (cache / rel).exists() else '沒有'}")
    lines.append("關鍵檔案：\n" + "\n".join(marks))
    try:
        ident = (cache / "yue2_panel" / "machine_id").read_text(encoding="utf-8").strip()
    except OSError:
        ident = ""
    lines.append(f"machine_id 檔：{ident or '沒有（面板會當成 local，狀態會寫到錯的機器名下）'}")
    lines.append("程式版本：" + run(["git", "-C", str(repo), "log", "-1", "--format=%h %ad %s", "--date=format:%m-%d %H:%M"], 5))
    return "\n".join(lines), boot, (cache / "yue2_files" / "YuE2-3B").exists()


def status_report(status_path, now, done):
    """What the panel last wrote for the other machines to read (the number shown on the page)."""
    if status_path is None:
        return "沒有檢查。", None
    path = Path(status_path)
    if not path.is_file():
        return f"{path} 不存在（面板的發佈迴圈從沒寫過）。", None
    import json
    age = now - path.stat().st_mtime
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"{path} 讀不了：{exc!r}", age
    retrain = data.get("retrain") or {}
    shown = retrain.get("done")
    lines = [f"{path} 最後寫入 {ago(age)}（面板每 10 秒寫一次）",
             f"裡面的時間 {data.get('time')}，任務 {data.get('job')}，批量推理 done={shown} total={retrain.get('total')} failed={retrain.get('failed')}"]
    if shown is not None and done is not None and abs(int(shown) - int(done)) > 20:
        lines.append(f"面板顯示的 {shown} 和硬碟上實際的 {done} 差很多：面板數字落後，不一定是生成停了。")
    if age > 90:
        lines.append("面板的發佈迴圈超過 90 秒沒更新：它可能卡在 OBS 上傳，頁面上的數字會一起停住。")
    return "\n".join(lines), age


def obs_report(enabled):
    if not enabled:
        return "沒有檢查。"
    try:
        import moxing as mox
    except Exception as exc:
        return f"moxing 載入失敗：{exc!r}"
    result = {}

    def probe():
        started = time.time()
        for name in ("exists", "file_exists"):
            check = getattr(mox.file, name, None)
            if check is None:
                continue
            try:
                result["ok"] = bool(check(OBS_ROOT))
            except Exception as exc:
                result["error"] = repr(exc)
            break
        result["seconds"] = time.time() - started

    thread = threading.Thread(target=probe, daemon=True)
    thread.start()
    thread.join(15)
    if thread.is_alive():
        return f"OBS 查 {OBS_ROOT} 超過 15 秒沒有回應（可能網路或 OBS 卡住，上傳會一起卡住）"
    if "error" in result:
        return f"OBS 查詢出錯：{result['error']}（{result['seconds']:.1f} 秒）"
    return f"OBS 目錄 {'存在' if result.get('ok') else '不存在'}，查詢用 {result['seconds']:.1f} 秒"


def collect(root=None, logs=None, panel_log=None, obs=True, full=False, machine="", note="", status_path=None):
    root = Path(root or os.environ.get("YUE2_DIAG_ROOT", "/cache/yue2_retrain"))
    logs = Path(logs or os.environ.get("YUE2_DIAG_LOGS", "/cache/yue2_panel/logs"))
    if panel_log is None:
        guess = logs.parent / "panel.log"
        panel_log = guess if guess.is_file() else None
    now = time.time()
    started = time.time()
    tail = 120 if full else 30
    gpus = gpu_numbers()
    head, kept, workers = process_rows()
    progress, done, newest, failed = progress_report(root, now)
    logtext, last_write = log_report(logs, panel_log, tail, now)
    obs_text = obs_report(obs)
    status_text, status_age = status_report(status_path, now, done)
    repo = Path(os.environ.get("YUE2_DIAG_REPO", "/home/ma-user/work/YuE2"))
    machine_text, boot, has_weights = machine_report(root.parent, repo if repo.is_dir() else ROOT)

    states = Counter(item["stat"][:1] for item in workers)
    summary = [
        f"機器 {machine or socket.gethostname()}，主機名 {socket.gethostname()}，時間 {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"已完成 {done} 首，最近一首 {ago(now - newest) if newest else '沒有'}，失敗 {failed} 首",
        f"生成進程 {len(workers)} 個（worker 編號 {sorted(item['worker'] for item in workers)}），狀態 {dict(states) or '無'}",
    ]
    if gpus:
        summary.append("GPU 利用率 " + " ".join(f"{int(row[1])}%" for row in gpus)
                       + "；顯存 " + " ".join(f"{row[2] / 1024:.0f}/{row[3] / 1024:.0f}G" for row in gpus))
    else:
        summary.append("nvidia-smi 讀不到 GPU（可能卡住或驅動出錯）")
    summary.append(f"主日誌最後寫入 {ago(now - last_write) if last_write else '沒有日誌'}")
    summary.append(f"機器開機於 {boot}")
    summary.append(obs_text.splitlines()[0])
    if status_path is not None:
        summary.append("面板狀態檔：" + status_text.splitlines()[0] + (
            "；" + status_text.splitlines()[-1] if len(status_text.splitlines()) > 2 else ""))
    hints = []
    if not workers:
        hints.append("沒有生成進程在跑。")
    else:
        busy = sum(1 for row in gpus if row[1] >= 20)
        idle_for = now - newest if newest else None
        if gpus and busy == 0 and (idle_for is None or idle_for > 1800):
            hints.append("進程在、GPU 都閒置、很久沒出新歌：可能卡在上傳 OBS、載入模型或等鎖。")
        elif gpus and busy > 0 and idle_for is not None and idle_for > 3600:
            hints.append("GPU 在算，但超過 1 小時沒出新歌：可能單首變得很慢，或卡在後處理。")
        if states.get("D"):
            hints.append("有進程在 D 狀態（等 IO），常見是磁碟或網路掛載卡住。")
    if root.parent.name == "cache" and not has_weights:
        hints.append("/cache 裡沒有權重 YuE2-3B：實例可能重啟過，/cache 被清空了。")
    if hints:
        summary.append("線索（只是提示，不是結論）：" + " ".join(hints))

    report = ["【摘要】" + "\n".join(summary)]
    report.append(section("機器", machine_text))
    report.append(section("GPU", gpu_table() + "\n\n使用 GPU 的進程：\n"
                          + run(["nvidia-smi", "--query-compute-apps=gpu_bus_id,pid,used_memory,name", "--format=csv"], 15)))
    if full:
        report.append(section("nvidia-smi 全表", run(["nvidia-smi"], 15, limit=9000)))
    report.append(section("相關進程（pid ppid 狀態 已跑秒數 CPU% 記憶體% rss wchan 指令）",
                          head + "\n" + ("\n".join(kept[:40]) if kept else "(沒有找到 yue2_retrain 等進程)")))
    panels = [line.split()[0] for line in kept if "v100_panel.py" in line][:1]
    if workers or panels:
        dumps = []
        for item in sorted(workers, key=lambda row: row["worker"])[: (4 if full else 2)]:
            dumps.append(f"worker {item['worker']} pid {item['pid']}：\n" + stack_dump(item["pid"], 40 if full else 25))
        for pid in panels:
            dumps.append(f"面板 pid {pid}：\n" + stack_dump(pid, 60 if full else 40))
        report.append(section("進程停在哪裡（py-spy）", "\n\n".join(dumps)))
    report.append(section("生成進度", progress))
    report.append(section("日誌", logtext))
    report.append(section("OBS 連通", obs_text))
    report.append(section("面板狀態檔（頁面上的數字從這裡來）", status_text))
    system = [run(["free", "-m"], 5), run(["df", "-h", "/cache", "/tmp"], 8), "loadavg " + run(["cat", "/proc/loadavg"], 3)]
    kernel = run("dmesg -T 2>&1 | grep -iE 'xid|nvrm|out of memory|killed process' | tail -n 8", 8, shell=True)
    system.append("核心日誌（Xid、OOM）：" + kernel)
    report.append(section("系統", "\n".join(system)))
    if note:
        report.append(section("備註", note))
    report.append(f"\n（收集用了 {time.time() - started:.1f} 秒，{'完整版' if full else '簡版'}）\n")
    return "\n".join(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true", help="longer log tail, more stacks, full nvidia-smi")
    parser.add_argument("--no-obs", action="store_true", help="skip the OBS check")
    parser.add_argument("--root", help="generation tree, default /cache/yue2_retrain")
    parser.add_argument("--logs", help="job log directory, default /cache/yue2_panel/logs")
    parser.add_argument("--out", help="also write the report to this file")
    args = parser.parse_args()
    text = collect(root=args.root, logs=args.logs, obs=not args.no_obs, full=args.full)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
