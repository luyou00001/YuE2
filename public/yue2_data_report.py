"""Report what one V100 server has generated under /cache/yue2_retrain.

Run it on each server (stdlib only, read-only, a few seconds):

    cd /home/ma-user/work/YuE2 && python public/yue2_data_report.py

Stop the generation workers first if you want the numbers to stay still; the script
prints a warning if workers are still running. The whole report is printed and also saved
as /cache/yue2_panel/data_report.txt. Copy everything between the two ===== lines.

What is in it: this machine's identity and shard, disk and memory, the number of finished
songs, which files each finished song has, half-finished leftovers, failures, the upload
ledger, and (at the end) the list of finished song ids by folder. The id list is what the
new generation logic needs to hand out only the songs nobody has made yet.

Read-only: nothing under /cache/yue2_retrain is changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import time
from collections import Counter, defaultdict
from pathlib import Path

KINDS = ("audio", "prompt", "abc", "token", "latent", "meta")
# Every song should end with these files (see song_files in yue2_retrain.py).
EXPECTED = {
    "audio": (".mp3", ".flac"),
    "prompt": (".json",),
    "abc": (".abc",),
    "token": (".semantic.npy", ".abc_tokens.npy", ".prefix.npy"),
    "latent": (".npy",),
    "meta": (".result.json",),
}


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def count_lines(path):
    try:
        with open(path, "rb") as handle:
            return sum(1 for line in handle if line.strip())
    except OSError:
        return 0


def age(seconds):
    if seconds < 90:
        return f"{int(seconds)} 秒前"
    if seconds < 5400:
        return f"{seconds / 60:.1f} 分鐘前"
    if seconds < 172800:
        return f"{seconds / 3600:.1f} 小時前"
    return f"{seconds / 86400:.1f} 天前"


def split_name(name):
    """('suno_en_000994_0', '.semantic.npy') from 'suno_en_000994_0.semantic.npy'."""
    for suffix in (".semantic.npy", ".abc_tokens.npy", ".prefix.npy", ".result.json", ".mp3", ".flac", ".json", ".abc", ".npy", ".ok"):
        if name.endswith(suffix):
            return name[: -len(suffix)], suffix
    return name, ""


def worker_processes():
    found = []
    try:
        names = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return found
    for pid in names:
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            continue
        if "yue2_retrain.py" in args and "yue2_data_report" not in args:
            found.append((int(pid), args))
    return found


def memory_lines():
    info = {}
    for line in read_text("/proc/meminfo").splitlines():
        key, _, value = line.partition(":")
        try:
            info[key] = int(value.split()[0]) / 1048576
        except (ValueError, IndexError):
            continue
    if not info:
        return ["內存：讀不到 /proc/meminfo"]
    return [f"內存：共 {info.get('MemTotal', 0):.0f} GB，可用 {info.get('MemAvailable', 0):.0f} GB，swap {info.get('SwapTotal', 0):.0f} GB"]


def disk_line(path):
    try:
        stat = os.statvfs(path)
    except OSError:
        return f"磁碟 {path}：讀不到"
    total = stat.f_blocks * stat.f_frsize / 1e12
    free = stat.f_bavail * stat.f_frsize / 1e12
    return f"磁碟 {path}：共 {total:.2f} TB，剩 {free:.2f} TB"


def prompt_shards(root):
    lines = []
    shards = {}
    for path in sorted(root.glob("prompts_*.jsonl")) + sorted((root / "plan").glob("w*.jsonl")):
        ids = []
        try:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        ids.append(f"{json.loads(line)['song_id']}_0")
        except (OSError, ValueError, KeyError):
            lines.append(f"  {path.relative_to(root).as_posix()}：讀取失敗")
            continue
        digest = hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()[:16]
        shards[path.relative_to(root).as_posix()] = set(ids)
        first = ids[0] if ids else "-"
        last = ids[-1] if ids else "-"
        lines.append(f"  {path.relative_to(root).as_posix()}：{len(ids)} 首，first={first} last={last} sha256={digest}")
    return lines, shards


def scan_tree(root):
    """Walk the kind folders once. Returns songs[id] = {kind: {suffix: size}}, folders[id] = rel folder."""
    songs = defaultdict(lambda: defaultdict(dict))
    folders = {}
    markers = {}
    zero = []
    for kind in KINDS:
        base = root / kind
        if not base.is_dir():
            continue
        for current, _dirs, files in os.walk(base):
            rel = os.path.relpath(current, base)
            for name in files:
                ident, suffix = split_name(name)
                full = os.path.join(current, name)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                if kind == "audio" and suffix == ".ok":
                    markers[ident] = (rel, stat.st_mtime)
                    continue
                if not suffix:
                    continue
                songs[ident][kind][suffix] = stat.st_size
                folders.setdefault(ident, rel)
                if stat.st_size == 0:
                    zero.append(f"{kind}/{rel}/{name}")
    return songs, folders, markers, zero


def build_report(root, panel):
    now = time.time()
    out = []
    add = out.append
    add(f"主機 {socket.gethostname()}　時間 {time.strftime('%Y-%m-%d %H:%M:%S')}")
    node = read_text(panel / "machine_id").strip() or "(沒有 machine_id)"
    add(f"面板機器編號 {node}")
    shard = read_text(root / "shard.txt").strip().splitlines()
    add("shard.txt：" + (" | ".join(shard) if shard else "沒有"))
    add(disk_line(root if root.exists() else "/cache"))
    for line in memory_lines():
        add(line)
    running = worker_processes()
    if running:
        add(f"警告：還有 {len(running)} 個 yue2_retrain.py 進程在跑，下面的數字不是定格的（先停掉再跑一次最準）")
    else:
        add("生成進程：沒有在跑")
    if not root.is_dir():
        add(f"{root} 不存在，這台沒有任何生成資料。")
        return out, []

    add("")
    add("===== 提示詞分片 =====")
    shard_lines, shard_ids = prompt_shards(root)
    out.extend(shard_lines or ["  沒有 prompts_*.jsonl，也沒有 plan/w*.jsonl"])

    songs, folders, markers, zero = scan_tree(root)
    done_ids = sorted(markers)
    complete, partial = [], []
    missing_kinds = Counter()
    for ident in done_ids:
        have = songs.get(ident, {})
        lacking = []
        for kind, suffixes in EXPECTED.items():
            present = have.get(kind, {})
            if kind == "audio":
                if not any(s in present and present[s] > 0 for s in suffixes):
                    lacking.append("audio")
            elif not all(s in present and present[s] > 0 for s in suffixes):
                lacking.append(kind)
        if lacking:
            partial.append((ident, lacking))
            for kind in lacking:
                missing_kinds[kind] += 1
        else:
            complete.append(ident)
    no_marker = sorted(ident for ident in songs if ident not in markers)

    add("")
    add("===== 已生成 =====")
    add(f"有 .ok 完成標記的歌：{len(done_ids)} 首")
    add(f"  其中檔案齊全（audio、prompt、abc、3 個 token、latent、result.json）：{len(complete)} 首")
    add(f"  其中缺檔：{len(partial)} 首" + (f"，缺的種類 {dict(missing_kinds)}" if partial else ""))
    for ident, lacking in partial[:15]:
        add(f"    {ident} 缺 {','.join(lacking)}")
    if len(partial) > 15:
        add(f"    …另外 {len(partial) - 15} 首")
    add(f"沒有 .ok 但有檔案的歌（半成品，會被重做）：{len(no_marker)} 首")
    for ident in no_marker[:10]:
        add(f"    {ident}：" + ",".join(sorted(songs[ident])))
    add(f"大小為 0 的檔案：{len(zero)} 個" + ("，例如 " + "、".join(zero[:3]) if zero else ""))

    sizes = Counter()
    for ident in done_ids:
        for suffix, size in songs.get(ident, {}).get("audio", {}).items():
            sizes[suffix] += size
    mp3 = sum(1 for ident in done_ids if ".mp3" in songs.get(ident, {}).get("audio", {}))
    flac = sum(1 for ident in done_ids if ".flac" in songs.get(ident, {}).get("audio", {}))
    add(f"音頻：mp3 {mp3} 個，flac {flac} 個；mp3 合計 {sizes.get('.mp3', 0) / 1e9:.2f} GB，flac 合計 {sizes.get('.flac', 0) / 1e9:.2f} GB")

    add("")
    add("===== 按資料夾 =====")
    per_top = Counter()
    per_sub = Counter()
    for ident in done_ids:
        rel = markers[ident][0]
        top, _, sub = rel.partition(os.sep)
        per_top[top] += 1
        per_sub[rel] += 1
    for top, count in sorted(per_top.items()):
        add(f"  {top}：{count} 首")
    add(f"  分到 {len(per_sub)} 個 batch_YYYYY 資料夾，最多一個 {max(per_sub.values()) if per_sub else 0} 首")

    if shard_ids and done_ids:
        own = None
        for name, ids in shard_ids.items():
            hits = sum(1 for ident in done_ids if ident in ids)
            if own is None or hits > own[1]:
                own = (name, hits)
        outside = [ident for ident in done_ids if not any(ident in ids for ids in shard_ids.values())]
        add(f"完成的歌落在 {own[0]} 的有 {own[1]} 首；不在本機任何 prompts / plan 檔裡的有 {len(outside)} 首（新方案裡，凍結名單的舊歌預期在這裡）")

    add("")
    add("===== 時間 =====")
    if markers:
        times = sorted(value[1] for value in markers.values())
        add(f"最早一首 {age(now - times[0])}，最近一首 {age(now - times[-1])}")
        recent = sum(1 for t in times if now - t < 3600)
        add(f"近 1 小時 {recent} 首")

    add("")
    add("===== 其他 =====")
    work = root / "work"
    work_dirs = sorted(path.name for path in work.iterdir() if path.is_dir()) if work.is_dir() else []
    add(f"work 目錄裡殘留 {len(work_dirs)} 個（沒做完的歌，重啟會清掉重做）")
    failures = count_lines(root / "failures.tsv")
    add(f"failures.tsv：{failures} 行")
    if failures:
        for line in read_text(root / "failures.tsv").splitlines()[-5:]:
            add(f"    {line[:160]}")
    add(f"uploaded.txt（已上傳 OBS 的歌）：{count_lines(root / 'uploaded.txt')} 首")
    wp = root / "worker_progress"
    if wp.is_dir():
        rows = []
        for path in sorted(wp.glob("w*.json")):
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
                rows.append(f"w{item.get('worker')} {item.get('done')}/{item.get('total')}")
            except (OSError, ValueError):
                continue
        if rows:
            add("worker_progress：" + "，".join(rows))

    ids_block = ["", "===== 已完成歌曲 id（按資料夾；新的生成邏輯用它來排除） ====="]
    by_folder = defaultdict(list)
    for ident in done_ids:
        by_folder[markers[ident][0]].append(ident)
    for folder in sorted(by_folder):
        ids_block.append(f"{folder}: " + " ".join(by_folder[folder]))
    digest = hashlib.sha256("\n".join(done_ids).encode("utf-8")).hexdigest()[:16]
    ids_block.append(f"共 {len(done_ids)} 首，id 清單 sha256={digest}")
    return out, ids_block


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default="/cache/yue2_retrain", help="generation output folder")
    parser.add_argument("--panel", default="/cache/yue2_panel", help="panel folder (machine_id, report copy)")
    parser.add_argument("--no-ids", action="store_true", help="leave out the finished-id list")
    args = parser.parse_args()
    root, panel = Path(args.root), Path(args.panel)
    started = time.time()
    lines, ids_block = build_report(root, panel)
    lines.append("")
    lines.append(f"（掃描用了 {time.time() - started:.1f} 秒）")
    if not args.no_ids:
        lines.extend(ids_block)
    text = "\n".join(lines) + "\n"
    print("=====")
    print(text, end="")
    print("=====")
    try:
        panel.mkdir(parents=True, exist_ok=True)
        (panel / "data_report.txt").write_text(text, encoding="utf-8")
        print(f"已另存 {panel / 'data_report.txt'}")
    except OSError as exc:
        print(f"沒能另存：{exc}")


if __name__ == "__main__":
    main()
