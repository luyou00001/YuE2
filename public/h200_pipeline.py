"""H200 pipeline: generation -> v9 extraction -> flag unusable songs -> training comparison.

Started once, after h200_retrain.py generation groups are running. It survives its own
restart: every stage checks what already exists and skips what is done.

  h200_pipeline.py run               supervise the four stages (writes pipeline.json, logs/pipeline.log)
  h200_pipeline.py flag [--dry-run]  only the flag step, from v9_check.json
  h200_pipeline.py plan              print the training plan (pipeline_plan.json, written on first use)
  h200_pipeline.py status            print pipeline.json

Only the GPUs in YUE2_PIPE_GPUS (default 0,1,2,3) run generation and extraction. The 8 list files
stay as they are: songs of the lists of GPUs 4-7 are made by GPUs 0-3 in a cleanup pass after
the main pass, with the same index and therefore the same batch folders.

Training never starts by itself. After the flag stage the supervisor waits (stage await_confirm)
until the user's go-ahead is recorded by creating /public/sunchoi/yue2_retrain/TRAIN_CONFIRMED.
Create PAUSE_BEFORE_TRAIN as well if a hold is wanted after the confirmation; remove it to go on.

Stages
  generate  watches the generation groups of the GPUs in YUE2_PIPE_GPUS (logs/gpu*_group.pid), starts
            a group again when it died with songs left, then spreads what is missing (first the
            songs of the GPU 4-7 lists) over those GPUs, ends when everything is generated.
  extract   h200_v9_extract.py group on those GPUs (20 workers each), then `check` over all songs.
  flag      a song whose v9 codes agree with the sampled codes on under 10% of frames gets
            train:false in v9_exclude.jsonl, the same rule used on the first 2000 songs.
  train     the runs in pipeline_plan.json, one process per GPU, all on the fixed holdout
            holdout_v9_100.txt (the 100 songs the W-series used), then a comparison table.

Everything lives under /public/sunchoi. The plan file can be edited until the train stage starts.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "public"))
sys.path.insert(0, str(ROOT / "src"))

import h200_retrain as rt  # noqa: E402  (generation constants, list and id helpers)
import h200_v9_extract as ex  # noqa: E402

DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
OUT = rt.OUT
LOGS = OUT / "logs"
CKPTS = DATA / "yue2_ckpts"
PY = sys.executable
TRAIN = Path(os.environ.get("YUE2_PIPE_TRAIN", str(ROOT / "public" / "h200_llm_train.py")))
STATE = OUT / "pipeline.json"
EVENTS = LOGS / "pipeline.log"
PLAN = OUT / "pipeline_plan.json"
EXCLUDE = OUT / "v9_exclude.jsonl"
CHECK = OUT / "v9_check.json"
REPORT_JSON = OUT / "v9_flag_report.json"
REPORT_MD = OUT / "v9_flag_report.md"
RESULT_JSON = OUT / "pipeline_result.json"
RESULT_MD = OUT / "pipeline_result.md"
HOLDOUT = OUT / "holdout_v9_100.txt"
PAUSE = OUT / "PAUSE_BEFORE_TRAIN"   # create this file to hold the train stage until it is removed
CONFIRM = OUT / "TRAIN_CONFIRMED"    # training starts only after this file exists (the user's go-ahead)
GPUS = rt.GPUS
# GPUs 4-7 are mostly taken by a colleague's tasks; generation and extraction use only these
RUN_GPUS = tuple(int(item) for item in os.environ.get("YUE2_PIPE_GPUS", "0,1,2,3").split(",") if item.strip())
THRESHOLD = 0.10
BASELINE = 3.8509          # base model on the 100-song holdout, from the W series
MAX_GROUP_RELAUNCH = 30
MIN_USABLE_RATIO = 0.90    # below this share of songs the chain stops instead of training
POLL_S = int(os.environ.get("YUE2_PIPE_POLL", "60"))
REFERENCES = (("W2", "llm-v9code-w2"), ("W1", "llm-v9code-w1"), ("W3", "llm-v9code-w3"), ("W4", "llm-v9code-w4"))


def stamp():
    return time.strftime("%F %T")


def log(text):
    line = f"{stamp()} {text}"
    print(line, flush=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    with EVENTS.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def write_atomic(path, text):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"stage": "generate", "stages": {}, "alerts": [], "runs": {}, "relaunch": {}, "started": stamp()}


def save_state(state):
    state["updated"] = stamp()
    write_atomic(STATE, json.dumps(state, ensure_ascii=False, indent=2))


def alert(state, level, text):
    """level: warn wakes the user's watcher, fatal ends the chain."""
    state["alert_seq"] = int(state.get("alert_seq", len(state.get("alerts", [])))) + 1
    state.setdefault("alerts", []).append({"id": state["alert_seq"], "t": stamp(), "level": level, "msg": text})
    state["alerts"] = state["alerts"][-60:]
    if level == "fatal":
        state["stage"] = "failed"
    log(f"ALERT[{level}] {text}")
    save_state(state)


def stage_done(state, name, **info):
    state.setdefault("stages", {})[name] = {"status": "done", "at": stamp(), **info}
    save_state(state)
    log(f"stage {name} done {json.dumps(info, ensure_ascii=False)}")


def patch_progress(**fields):
    """progress.json is what the H200 panel reads."""
    rt.PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    with rt.PROGRESS.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        payload = json.loads(raw) if raw.strip() else {}
        payload.update(fields)
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2))
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def pid_alive(path, needle=""):
    try:
        pid = int(Path(path).read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        if needle:
            return needle in Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
        return True
    except (OSError, ValueError):
        return False


# ----------------------------------------------------------------------------- generate

def generation_songs():
    """(gpu, row, id, marker) for every row in lists/."""
    songs = []
    for listing in sorted((OUT / "lists").glob("gpu*_w*.jsonl")):
        gpu = int(listing.name.split("_")[0][3:])
        for line in listing.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                ident = rt.song_id(row)
                songs.append((gpu, row, ident, OUT / "audio" / rt.batch_rel(int(row["index"])) / f"{ident}.ok"))
    return songs


def launch_group(gpu):
    handle = (LOGS / f"gpu{gpu}_group.log").open("a", encoding="utf-8")
    env = dict(os.environ, GPU_PRIO="spot", PATH=f"{DATA / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
               YUE2_RUN_GPUS=",".join(str(item) for item in RUN_GPUS))
    process = subprocess.Popen([PY, str(ROOT / "public" / "h200_retrain.py"), "group", str(gpu)],
                               cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, start_new_session=True)
    (LOGS / f"gpu{gpu}_group.pid").write_text(str(process.pid), encoding="utf-8")
    return process.pid


GPU_STATUS = Path("/run/gpu-manager/status.json")
PARK_AFTER_S = 30 * 60      # a GPU taken by someone else this long no longer holds the main pass back
FREE_HOLD_S = 10 * 60       # after a colleague used a GPU, wait this long free before starting there again


def gpu_available(gpu):
    """False while the GPU manager shows a colleague's real task there (availability starts with a cross)."""
    try:
        entry = json.loads(GPU_STATUS.read_text(encoding="utf-8"))["gpus"][gpu]
        return str(entry.get("availability", "")).startswith("\u2713")
    except (OSError, ValueError, KeyError, IndexError):
        return True


def gpu_owner(gpu):
    try:
        entry = json.loads(GPU_STATUS.read_text(encoding="utf-8"))["gpus"][gpu]
        return f"{entry.get('owner')} {entry.get('cmd')}"
    except (OSError, ValueError, KeyError, IndexError):
        return "unknown"


def group_log_size(gpu):
    try:
        return (LOGS / f"gpu{gpu}_group.log").stat().st_size
    except OSError:
        return 0


def supervise_groups(state, songs, label, offsets):
    """Wait until every group is finished; start dead groups again. Returns (present ids, gave-up GPUs)."""
    total = len(songs)
    finished, present, gave_up = set(), set(), set()
    waiting = {}      # gpu -> when it was first seen taken by someone else
    while True:
        for gpu, _, ident, marker in songs:
            if ident not in present and marker.is_file():
                present.add(ident)
        left_by_gpu = {gpu: 0 for gpu in RUN_GPUS}
        for gpu, _, ident, _ in songs:
            if ident not in present and gpu in left_by_gpu:     # songs in lists of unused GPUs wait for the cleanup pass
                left_by_gpu[gpu] += 1
        alive = {gpu: pid_alive(LOGS / f"gpu{gpu}_group.pid", "h200_retrain.py") for gpu in RUN_GPUS}
        for gpu in RUN_GPUS:
            if alive[gpu] or gpu in finished or gpu in gave_up:
                continue
            path = LOGS / f"gpu{gpu}_group.log"
            text = path.read_bytes()[offsets.get(gpu, 0):].decode("utf-8", "replace") if path.is_file() else ""
            if "all workers finished" in text or left_by_gpu[gpu] == 0:
                finished.add(gpu)
                log(f"{label}: group gpu={gpu} finished, songs left {left_by_gpu[gpu]}")
                continue
            if not gpu_available(gpu):
                state.setdefault("last_taken", {})[str(gpu)] = time.time()
                if gpu not in waiting:
                    waiting[gpu] = time.time()
                    alert(state, "warn", f"GPU {gpu} is in use by {gpu_owner(gpu)} (real task); generation there waits "
                                         f"({left_by_gpu[gpu]} songs left) and is not touched")
                continue
            quiet = time.time() - float(state.get("last_taken", {}).get(str(gpu), 0))
            if quiet < FREE_HOLD_S:
                waiting.setdefault(gpu, time.time())
                continue      # free, but a colleague was here moments ago; a song needs 21 quiet minutes
            if gpu in waiting:
                log(f"{label}: GPU {gpu} stayed free for {quiet / 60:.0f} min, starting again "
                    f"(was held back {(time.time() - waiting.pop(gpu)) / 60:.0f} min)")
            used = int(state["relaunch"].get(str(gpu), 0))
            if used >= MAX_GROUP_RELAUNCH:
                gave_up.add(gpu)
                alert(state, "warn", f"GPU {gpu} generation group died {used + 1} times, gave up with {left_by_gpu[gpu]} songs left")
                continue
            state["relaunch"][str(gpu)] = used + 1
            pid = launch_group(gpu)
            # the first two restarts of a GPU wake the user, later ones are only logged
            alert(state, "warn" if used < 2 else "info",
                  f"GPU {gpu} generation group was dead with {left_by_gpu[gpu]} songs left, started again as pid {pid} "
                  f"(relaunch {used + 1}/{MAX_GROUP_RELAUNCH})")
        parked = {gpu for gpu, since in waiting.items() if time.time() - since >= PARK_AFTER_S}
        state["generate"] = {"label": label, "done": len(present), "total": total, "groups_alive": sum(alive.values()),
                             "finished": sorted(finished), "gave_up": sorted(gave_up), "waiting_for_gpu": sorted(waiting)}
        save_state(state)
        if not any(alive.values()) and all(gpu in finished or gpu in gave_up or gpu in parked for gpu in RUN_GPUS):
            return present, gave_up | parked
        time.sleep(POLL_S)


def cleanup_lists(songs, present, gpus):
    """Spread the songs that are still missing over the workers of the free GPUs (originals go to lists_main)."""
    main = OUT / "lists_main"
    if not main.exists():
        shutil.copytree(OUT / "lists", main)
    missing = sorted((row for _, row, ident, _ in songs if ident not in present), key=lambda row: int(row["index"]))
    slots = [(gpu, worker) for gpu in gpus for worker in range(rt.WORKERS_PER_GPU)]
    buckets = {(gpu, worker): [] for gpu in GPUS for worker in range(rt.WORKERS_PER_GPU)}
    for number, row in enumerate(missing):
        buckets[slots[number % len(slots)]].append(row)
    for (gpu, worker), rows in buckets.items():
        write_atomic(OUT / "lists" / f"gpu{gpu}_w{worker}.jsonl", "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    return len(missing)


CLEANUP_MIN_SONGS = 50     # fewer missing songs than this are left as ordinary failures


def stage_generate(state):
    main_songs = generation_songs_main()
    total = len(main_songs)
    if total != rt.RUN_TOTAL:
        raise SystemExit(f"lists hold {total} songs, expected {rt.RUN_TOTAL}")
    gpu_text = ",".join(str(gpu) for gpu in RUN_GPUS)
    unused = [gpu for gpu in GPUS if gpu not in RUN_GPUS]
    unused_text = ",".join(str(gpu) for gpu in unused)
    if unused:
        note = (f"只用 GPU {gpu_text} 生成：先做這幾張卡自己的歌，再做原本分給 GPU {unused_text} 的歌（批次路徑不變），"
                "接著抽取 v9 並標記。訓練要等你確認後才開始。")
    else:
        note = "生成完成後做 v9 抽取並標記。訓練要等你確認後才開始。"
    patch_progress(train_note=note)
    present, gave_up = supervise_groups(state, generation_songs(), "generate", {})
    present = {ident for _, _, ident, marker in main_songs if marker.is_file()}
    cleanup_passes = int(state.get("cleanup_passes", 0))
    while total - len(present) >= CLEANUP_MIN_SONGS and cleanup_passes < 6:
        free = [gpu for gpu in RUN_GPUS if gpu_available(gpu)]
        if not free:
            log("cleanup: every generation GPU is in use by someone else, waiting")
            time.sleep(POLL_S)
            continue
        cleanup_passes += 1
        state["cleanup_passes"] = cleanup_passes
        left = cleanup_lists(main_songs, present, free)
        if cleanup_passes == 1 and unused:
            alert(state, "warn", f"GPUs {gpu_text} finished their own lists ({len(present)} of {total} songs exist); now generating the "
                                 f"{left} songs of the GPU {unused_text} lists on GPUs {free} (same index, same batch folders)")
            text = f"第二段：{left} 首原本分給 GPU {unused_text} 的歌，平均分給 GPU {free}。"
        else:
            alert(state, "warn", f"{left} songs are still missing after the previous pass (GPUs left unfinished: {sorted(gave_up)}); "
                                 f"cleanup pass {cleanup_passes} spreads them over the free GPUs {free}")
            text = f"補生成：{left} 首沒做完的歌平均分給空閒的卡 {free}。"
        patch_progress(stage="推理", note=text, latency=f"第 {cleanup_passes} 輪補生成，剩 {left} 首。")
        offsets = {gpu: group_log_size(gpu) for gpu in RUN_GPUS}
        for gpu in free:
            launch_group(gpu)
        _, gave_up = supervise_groups(state, generation_songs(), f"cleanup{cleanup_passes}", offsets)
        present = {ident for _, _, ident, marker in main_songs if marker.is_file()}
    failures = 0
    if rt.FAILURES.is_file():
        failures = sum(1 for line in rt.FAILURES.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    ratio = len(present) / total
    info = {"generated": len(present), "total": total, "failed_rows": failures, "gave_up_gpus": sorted(gave_up),
            "cleanup_passes": cleanup_passes}
    if ratio < MIN_USABLE_RATIO:
        alert(state, "fatal", f"only {len(present)} of {total} songs were generated, stopping before extraction")
        raise SystemExit(1)
    patch_progress(stage="驗證訓練", done=len(present), failed=total - len(present),
                   train_note=f"生成結束：{len(present)} / {total} 首。現在做 v9 抽取。",
                   latency=f"生成結束，成功 {len(present)} 首，失敗 {total - len(present)} 首。")
    stage_done(state, "generate", **info)


def generation_songs_main():
    """All 8000 songs, read from lists_main when a cleanup pass replaced lists/."""
    base = OUT / ("lists_main" if (OUT / "lists_main").exists() else "lists")
    songs = []
    for listing in sorted(base.glob("gpu*_w*.jsonl")):
        gpu = int(listing.name.split("_")[0][3:])
        for line in listing.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                ident = rt.song_id(row)
                songs.append((gpu, row, ident, OUT / "audio" / rt.batch_rel(int(row["index"])) / f"{ident}.ok"))
    return songs


# ----------------------------------------------------------------------------- extract

def extract_counts():
    songs = ex.list_songs()
    have = sum(1 for song in songs if song["v9"].is_file())
    return have, len(songs)


def run_extract_pass(state, number, gpus):
    processes = {}
    LOGS.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GPU_PRIO="spot", PATH=f"{DATA / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
    (LOGS / "v9_started.txt").write_text(stamp() + "\n", encoding="utf-8")
    for position, gpu in enumerate(gpus):
        handle = (LOGS / f"v9_gpu{gpu}_group.log").open("a", encoding="utf-8")
        process = subprocess.Popen(
            [PY, str(ROOT / "public" / "h200_v9_extract.py"), "group", str(gpu), str(position), str(len(gpus)), "20"],
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        (LOGS / f"v9_gpu{gpu}_group.pid").write_text(str(process.pid), encoding="utf-8")
        processes[gpu] = process
    log(f"extract pass {number}: started {len(processes)} groups on GPUs {list(gpus)}")
    while any(process.poll() is None for process in processes.values()):
        have, total = extract_counts()
        state["extract"] = {"pass": number, "v9_files": have, "songs": total}
        save_state(state)
        patch_progress(stage="驗證訓練", train_note=f"v9 抽取中：{have} / {total} 首。",
                       latency=f"v9 抽取第 {number} 輪，{have} / {total} 首。")
        time.sleep(20)
    bad = {gpu: process.returncode for gpu, process in processes.items() if process.returncode}
    (LOGS / "v9_finished.txt").write_text(stamp() + "\n", encoding="utf-8")
    if bad:
        alert(state, "warn", f"extract pass {number}: groups exited non-zero {bad}")
    return bad


def stage_extract(state):
    have, total = extract_counts()
    number = 0
    while have < total and number < 4:
        gpus = [gpu for gpu in RUN_GPUS if gpu_available(gpu)]
        if not gpus:
            log("extract: every generation GPU is in use by someone else, waiting")
            time.sleep(POLL_S)
            continue
        number += 1
        before = have
        run_extract_pass(state, number, gpus)
        have, total = extract_counts()
        log(f"extract after pass {number}: v9 files {have} / {total}")
        if number >= 2 and have == before:
            break      # a further pass would fail on the same songs
    if have < total * MIN_USABLE_RATIO:
        alert(state, "fatal", f"only {have} of {total} songs have v9 codes after {number} passes")
        raise SystemExit(1)
    missing = total - have
    result = subprocess.run([PY, str(ROOT / "public" / "h200_v9_extract.py"), "check"], cwd=ROOT,
                            capture_output=True, text=True)
    (LOGS / "v9_check.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode != 0:
        alert(state, "fatal", f"v9 check failed: {(result.stderr or result.stdout).strip()[-200:]}")
        raise SystemExit(1)
    stage_done(state, "extract", v9_files=have, songs=total, without_v9=missing, passes=number)


# ----------------------------------------------------------------------------- flag

def read_exclude():
    rows = []
    if EXCLUDE.is_file():
        for line in EXCLUDE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def flag(dry_run=False):
    """Apply the 10% rule to every checked song and merge the result into v9_exclude.jsonl."""
    check = json.loads(CHECK.read_text(encoding="utf-8"))
    rows = check["rows"]
    old = read_exclude()
    old_ids = {row["id"] for row in old}
    values = sorted(row["frame_equal"] for row in rows)
    below = [value for value in values if value < THRESHOLD]
    above = [value for value in values if value >= THRESHOLD]
    next_up = above[0] if above else 1.0
    top_down = below[-1] if below else 0.0
    flagged = [row for row in rows if row["frame_equal"] < THRESHOLD]
    new_rows = []
    for row in sorted(flagged, key=lambda item: item["id"]):
        if row["id"] in old_ids:
            continue
        new_rows.append({"id": row["id"], "train": False,
                         "reason": f"v9 codes agree with the sampled codes on under 10% of frames (gap: next song is {next_up:.1%})",
                         "frame_equal": round(row["frame_equal"], 4), "frames": row["v9"],
                         "distinct_v9": row["distinct_v9"], "distinct_sampled": row["distinct_sampled"]})
    flagged_ids = {row["id"] for row in flagged}
    old_in_check = [row for row in old if row["id"] in {item["id"] for item in rows}]
    old_reproduced = sum(1 for row in old_in_check if row["id"] in flagged_ids)
    old_missed = [row["id"] for row in old_in_check if row["id"] not in flagged_ids]
    bins = [(0.0, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.12), (0.12, 0.15), (0.15, 0.20), (0.20, 0.30), (0.30, 1.01)]
    histogram = [{"from": low, "to": min(high, 1.0), "songs": sum(1 for value in values if low <= value < high)} for low, high in bins]
    ambiguous = [row["id"] for row in rows if 0.08 <= row["frame_equal"] < 0.14]
    languages = {}
    for row in rows:
        language = row["id"].split("_")[1] if row["id"].count("_") >= 2 else "?"
        entry = languages.setdefault(language, [0, 0])
        entry[0] += 1
        entry[1] += 1 if row["frame_equal"] < THRESHOLD else 0
    mismatch = [row["id"] for row in rows if row["sampled"] != row["v9"]]
    ordered = sorted(row["frame_equal"] for row in rows)
    median = ordered[len(ordered) // 2]
    mean = sum(ordered) / len(ordered)
    report = {
        "rule": f"frame_equal < {THRESHOLD}", "songs_checked": len(rows), "flagged_total": len(flagged),
        "flagged_new_rows": len(new_rows), "already_listed": len(old_ids), "exclude_rows_after": len(old) + len(new_rows),
        "old_rows_reproduced_by_rule": f"{old_reproduced}/{len(old_in_check)}", "old_rows_not_flagged_now": old_missed,
        "highest_flagged": top_down, "lowest_kept": next_up, "mean_frame_equal": mean, "median_frame_equal": median,
        "histogram": histogram, "ambiguous_band_8_to_14_percent": len(ambiguous),
        "by_language": {key: {"songs": value[0], "flagged": value[1]} for key, value in languages.items()},
        "length_mismatch_songs": len(mismatch),
        "new_ids": [row["id"] for row in new_rows],
    }
    lines = [
        f"# v9 flag report ({stamp()})",
        "",
        f"- Songs checked: {len(rows)}. Rule: v9 codes equal the sampled codes on under {THRESHOLD:.0%} of frames means train:false.",
        f"- Flagged by the rule: {len(flagged)} songs. Newly added to v9_exclude.jsonl: {len(new_rows)}. Rows after: {len(old) + len(new_rows)}.",
        f"- The rule reproduces {old_reproduced} of the {len(old_in_check)} rows already listed from the first 2000 songs.",
        f"- Highest flagged value {top_down:.1%}, lowest kept value {next_up:.1%}. Songs between 8% and 14%: {len(ambiguous)}.",
        f"- Mean frame_equal {mean:.4f}, median {median:.4f}. Songs whose v9 and sampled lengths differ: {len(mismatch)}.",
        "",
        "| frame_equal | songs |", "|---|---|",
    ] + [f"| {item['from']:.0%} to {item['to']:.0%} | {item['songs']} |" for item in histogram] + [
        "", "| language | songs | flagged |", "|---|---|---|",
    ] + [f"| {key} | {value[0]} | {value[1]} |" for key, value in sorted(languages.items())]
    text = "\n".join(lines) + "\n"
    print(text)
    if dry_run:
        print("dry run: nothing written")
        return report
    if not (OUT / "v9_exclude_first2000.jsonl").exists() and old:
        write_atomic(OUT / "v9_exclude_first2000.jsonl", "\n".join(json.dumps(row, ensure_ascii=False) for row in old) + "\n")
    merged = old + new_rows
    write_atomic(EXCLUDE, "\n".join(json.dumps(row, ensure_ascii=False) for row in merged) + "\n")
    write_atomic(REPORT_JSON, json.dumps(report, ensure_ascii=False, indent=2))
    write_atomic(REPORT_MD, text)
    return report


def usable_summary():
    """Songs the trainer will see: finished, with v9 codes, prefix and meta, and not excluded."""
    skip = {row["id"] for row in read_exclude()}
    usable = []
    for song in ex.list_songs():
        rel = song["audio"].parent.relative_to(OUT / "audio")
        ident = song["id"]
        if ident in skip or not song["v9"].is_file():
            continue
        if (OUT / "token" / rel / f"{ident}.prefix.npy").is_file() and (OUT / "meta" / rel / f"{ident}.result.json").is_file():
            usable.append(ident)
    wanted = [line.strip() for line in HOLDOUT.read_text(encoding="utf-8").splitlines() if line.strip()]
    lost = [ident for ident in wanted if ident not in set(usable)]
    return {"usable": len(usable), "excluded_rows": len(skip), "holdout": len(wanted), "holdout_lost": lost,
            "train_pool": len(usable) - len(wanted)}


def stage_flag(state):
    report = flag()
    summary = usable_summary()
    if summary["holdout_lost"]:
        alert(state, "fatal", f"holdout songs became unusable: {summary['holdout_lost'][:3]}")
        raise SystemExit(1)
    state["data"] = summary
    patch_progress(train_pool=summary["train_pool"], stage="驗證訓練",
                   train_note=(f"v9 標記完成：標記不可用 {report['flagged_total']} 首，可用 {summary['usable']} 首，"
                               f"留出 {summary['holdout']} 首，訓練 {summary['train_pool']} 首。訓練要等你確認後才開始。"),
                   latency="v9 標記完成。")
    stage_done(state, "flag", flagged=report["flagged_total"], new_rows=report["flagged_new_rows"], **summary)


# ----------------------------------------------------------------------------- train

BASE_RUN = {"epochs": 8, "lr_lora": 3e-4, "lr_codec": 1.6667e-4, "rank": 8, "alpha": 16, "seed": 0,
            "train_limit": 0, "eval_every": 100, "accum": 8, "warmup": 20, "lr_floor": 0.1, "clip": 1.0,
            "max_len": 14336, "patience": 99, "save_epochs": 1}


def default_plan():
    runs = [
        ("v9code_l1", 0, {}, "all songs, 8 epochs, W2 settings (long-run control)", "L1 全部數據 8 輪（對照）"),
        ("v9code_l2", 1, {"rank": 32, "alpha": 64}, "L1 with LoRA rank 32 alpha 64 (model capacity)", "L2 rank 32 / alpha 64"),
        ("v9code_l3", 2, {"accum": 16, "eval_every": 50}, "L1 with 16 songs per step (batch size; eval every 800 songs like L1)", "L3 每步 16 首"),
        ("v9code_l4", 3, {"lr_lora": 6e-4}, "L1 with LoRA lr 6e-4, twice the peak (learning rate; codec-row lr unchanged)", "L4 LoRA lr 6e-4"),
    ]
    # "label" is the short Chinese name the panel shows; "reference_text" is the line under the comparison table.
    return {"holdout_file": str(HOLDOUT), "baseline_reference": BASELINE,
            "reference_run": "W2 (llm-v9code-w2): 1865 train songs, 4 epochs (cosine fully decayed), LoRA lr 3e-4, holdout 3.0583",
            "reference_text": "起點（未訓練）3.8509　對照 W2（1865 首、4 輪學習率降到底）3.0583",
            "runs": [{"name": name, "gpu": gpu, **{**BASE_RUN, **change}, "note": note, "label": label}
                     for name, gpu, change, note, label in runs]}


def load_plan():
    if not PLAN.is_file():
        write_atomic(PLAN, json.dumps(default_plan(), ensure_ascii=False, indent=2))
    return json.loads(PLAN.read_text(encoding="utf-8"))


def ckpt_dir(name):
    return CKPTS / f"llm-{name.replace('_', '-')}"


def run_log(name):
    return LOGS / f"train_{name}.log"


def run_finished(name):
    return (ckpt_dir(name) / "train_summary.json").is_file()


def launch_run(plan, run, attempt):
    name, gpu = run["name"], int(run["gpu"])
    env = os.environ.copy()
    env.update(
        YUE2_DATA=str(DATA), CUDA_VISIBLE_DEVICES=str(gpu), YUE2_TRAIN_GPU=str(gpu), YUE2_CODES="v9",
        YUE2_CKPT=str(ckpt_dir(name)), YUE2_PROGRESS=str(OUT / f"progress_{name}.json"), YUE2_EXCLUDE=str(EXCLUDE),
        YUE2_HOLDOUT_FILE=plan["holdout_file"], YUE2_TRAIN_LIMIT=str(int(run.get("train_limit", 0))),
        YUE2_EPOCHS=str(run["epochs"]), YUE2_LR_LORA=str(run["lr_lora"]), YUE2_LR_CODEC=str(run["lr_codec"]),
        YUE2_RANK=str(run["rank"]), YUE2_ALPHA=str(run["alpha"]), YUE2_SEED=str(run["seed"]),
        YUE2_EVAL_EVERY=str(run["eval_every"]), YUE2_PATIENCE="99", PYTHONUNBUFFERED="1",
        YUE2_SAVE_EPOCHS=str(int(run.get("save_epochs", 1))))      # one checkpoint and one holdout eval per epoch
    # optional trainer knobs, only set when the plan names them (the trainer defaults stay otherwise)
    for key, env_name in (("accum", "YUE2_ACCUM"), ("warmup", "YUE2_WARMUP"), ("lr_floor", "YUE2_LR_FLOOR"),
                          ("clip", "YUE2_CLIP"), ("max_len", "YUE2_MAX_LEN"), ("patience", "YUE2_PATIENCE"),
                          ("exclude", "YUE2_EXCLUDE")):
        if key in run:
            env[env_name] = str(run[key])
    if attempt > 0:
        env["YUE2_OVERWRITE"] = "1"
    handle = run_log(name).open("a", encoding="utf-8")
    process = subprocess.Popen([PY, "-u", str(TRAIN)], cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, start_new_session=True)
    (LOGS / f"train_{name}.pid").write_text(str(process.pid), encoding="utf-8")
    return process.pid


def tail_text(path, size=40000, offset=0):
    """Last SIZE bytes of the file, never reading before OFFSET (the start of the current attempt)."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(offset, handle.tell() - size))
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return ""


def log_size(name):
    try:
        return run_log(name).stat().st_size
    except OSError:
        return 0


def run_health(name, offset=0):
    """Returns (problem or '', one-line progress)."""
    text = tail_text(run_log(name), offset=offset)
    steps = re.findall(r"^step=(\d+)/(\d+) loss=(\S+) .*?skipped=(\d+) step_s=([0-9.]+)", text, re.M)
    evals = re.findall(r"^eval step=(\d+) holdout=([0-9.]+)", text, re.M)
    line = ""
    if steps:
        s = steps[-1]
        line = f"step {s[0]}/{s[1]} loss {s[2]} skipped {s[3]} {s[4]}s/step"
        if evals:
            line += f" holdout {evals[-1][1]}@{evals[-1][0]}"
    problem = ""
    if "Traceback" in text:
        problem = "traceback: " + " | ".join(text.strip().splitlines()[-3:])
    elif re.search(r"loss=(nan|inf)", text):
        problem = "loss is not finite"
    return problem, line


def wait_for_confirmation(state):
    """Nothing trains until the user has said go and TRAIN_CONFIRMED exists."""
    if CONFIRM.is_file():
        return
    data = state.get("data") or {}
    state["stage"] = "await_confirm"
    state["stage_since"] = stamp()
    save_state(state)
    patch_progress(stage="驗證訓練", latency="生成、抽取、標記都完成了，等你確認後才開始訓練。",
                   train_note=(f"等你確認：資料已就緒（可訓練 {data.get('train_pool', '?')} 首，留出 {data.get('holdout', '?')} 首）。"
                               "確認前不會開始任何訓練。"))
    if not state.get("confirm_alerted"):      # a supervisor restart must not wake the watcher again
        state["confirm_alerted"] = True
        alert(state, "warn", "generation, v9 extraction and flagging are done; training waits for the user's confirmation "
                             f"(it starts only after {CONFIRM} exists)")
    while not CONFIRM.is_file():
        time.sleep(POLL_S)
    state["stage"] = "train"
    state["stage_since"] = stamp()
    save_state(state)
    log("training confirmed: " + CONFIRM.read_text(encoding="utf-8", errors="replace").strip()[:200])


def stage_train(state):
    wait_for_confirmation(state)
    if PAUSE.exists():
        alert(state, "warn", f"{PAUSE} exists: training stays on hold until the file is removed")
        while PAUSE.exists():
            time.sleep(POLL_S)
    plan = load_plan()
    runs = plan["runs"]
    data = state.get("data") or usable_summary()
    for run in runs:
        info = state["runs"].setdefault(run["name"], {"status": "pending", "attempts": 0})
        info["gpu"] = run["gpu"]
        if run_finished(run["name"]):
            info["status"] = "done"
    pool = data["train_pool"]
    log("train plan: " + "; ".join(f"{r['name']}@gpu{r['gpu']} ep{r['epochs']} lr{r['lr_lora']} r{r['rank']} lim{r['train_limit']}" for r in runs))
    log(f"train pool {pool} songs, holdout {data['holdout']}")
    warned_stall, warned_skip, warned_base, warned_wait = set(), set(), set(), set()
    while True:
        for run in runs:
            name = run["name"]
            info = state["runs"][name]
            if info["status"] == "done":
                continue
            pid_file = LOGS / f"train_{name}.pid"
            alive = pid_alive(pid_file, "h200_llm_train.py")
            problem, line = run_health(name, info.get("log_offset", 0))
            info["line"] = line
            if run_finished(name):
                info["status"] = "done"
                alert(state, "warn", f"run {name} finished: {line}")
                continue
            if info["status"] == "running" and (problem or not alive):
                reason = problem or "process exited without train_summary.json"
                if info["attempts"] < 2:
                    alert(state, "warn", f"run {name} failed ({reason}); starting it once more")
                    info["log_offset"] = log_size(name)
                    info["pid"] = launch_run(plan, dict(run, gpu=info["gpu"]), info["attempts"])
                    info["attempts"] += 1
                else:
                    info["status"] = "failed"
                    alert(state, "warn", f"run {name} failed twice ({reason}); leaving it out of the table")
                continue
            if info["status"] == "pending":
                # the planned GPU first, then any other GPU that nobody (including our own runs) is using
                in_use = {state["runs"][other["name"]].get("gpu") for other in runs
                          if state["runs"][other["name"]]["status"] == "running"}
                planned = int(run["gpu"])
                target = next((gpu for gpu in [planned] + [g for g in GPUS if g != planned]
                               if gpu not in in_use and gpu_available(gpu)), None)
                if target is None:
                    if name not in warned_wait:
                        warned_wait.add(name)
                        log(f"run {name} waits: every GPU is in use")
                    continue
                info["gpu"] = target
                info["log_offset"] = log_size(name)
                info["pid"] = launch_run(plan, dict(run, gpu=target), info["attempts"])
                info["attempts"] += 1
                info["status"] = "running"
                log(f"run {name} started on gpu {target} (planned {planned}) pid {info['pid']}")
                continue
            if info["status"] == "running":
                if alive and time.time() - run_log(name).stat().st_mtime > 15 * 60 and name not in warned_stall:
                    warned_stall.add(name)
                    alert(state, "warn", f"run {name} log has not moved for 15 minutes")
                skipped = re.findall(r"skipped=(\d+)", tail_text(run_log(name), offset=info.get("log_offset", 0)))
                if skipped and int(skipped[-1]) > 30 and name not in warned_skip:
                    warned_skip.add(name)
                    alert(state, "warn", f"run {name} skipped {skipped[-1]} steps on fp16 overflow")
                base = re.search(r"^baseline holdout=([0-9.]+)", tail_text(run_log(name), 400000, info.get("log_offset", 0)), re.M)
                if base and name not in warned_base:
                    warned_base.add(name)
                    value = float(base.group(1))
                    log(f"run {name} baseline holdout {value:.4f} (reference {BASELINE})")
                    if abs(value - BASELINE) > 0.003:
                        alert(state, "warn", f"run {name} baseline {value:.4f} differs from the W-series {BASELINE}: holdout or base model changed")
        statuses = {state["runs"][run["name"]]["status"] for run in runs}
        save_state(state)
        lines = [f"{run['name']} {state['runs'][run['name']]['status']} {state['runs'][run['name']].get('line', '')}" for run in runs]
        patch_progress(stage="驗證訓練", train_note=f"{len(runs)} 組訓練並行：" + "；".join(
            f"{run['name'][-2:].upper()} {state['runs'][run['name']]['status']}" for run in runs),
            latency="訓練中。每組各占一張卡，進度看下方各組。")
        if statuses <= {"done", "failed"}:
            break
        time.sleep(POLL_S)
        if int(time.time()) % 600 < POLL_S:
            log("train: " + " | ".join(lines))
    build_result(state, runs)
    done = [run["name"] for run in runs if state["runs"][run["name"]]["status"] == "done"]
    stage_done(state, "train", finished=done, failed=[run["name"] for run in runs if run["name"] not in done])


def read_summary(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def epoch_curve(summary):
    """Holdout loss at the end of every epoch, from the eval history (the trainer evals at each epoch end)."""
    per = summary.get("config", {}).get("steps_per_epoch")
    if not per:
        return {}
    return {int(step_no) // per: loss for step_no, loss in summary.get("history", []) if step_no and int(step_no) % per == 0}


def build_result(state, runs):
    rows = []
    for label, folder in REFERENCES:
        summary = read_summary(CKPTS / folder / "train_summary.json")
        if summary:
            cfg = summary.get("config", {})
            rows.append({"name": label, "reference": True, "train_songs": cfg.get("train_songs"), "epochs": cfg.get("EPOCHS"),
                         "lr_lora": cfg.get("LR_LORA"), "rank": cfg.get("RANK"), "steps": summary["steps"],
                         "baseline": summary["baseline"]["all"], "best": summary["best"], "best_step": summary["best_step"],
                         "final": summary["final"]["all"], "minutes": round(summary["seconds"] / 60, 1)})
    for run in runs:
        summary = read_summary(ckpt_dir(run["name"]) / "train_summary.json")
        if not summary:
            continue
        cfg = summary.get("config", {})
        rows.append({"name": run["name"], "reference": False, "note": run.get("note", ""), "train_songs": cfg.get("train_songs"),
                     "epochs": cfg.get("EPOCHS"), "lr_lora": cfg.get("LR_LORA"), "rank": cfg.get("RANK"),
                     "steps": summary["steps"], "baseline": summary["baseline"]["all"], "best": summary["best"],
                     "best_step": summary["best_step"], "final": summary["final"]["all"],
                     "buckets": {key: value for key, value in summary["final"].items() if key != "all"},
                     "epoch_curve": epoch_curve(summary), "minutes": round(summary["seconds"] / 60, 1)})
    w2 = next((row["final"] for row in rows if row["name"] == "W2"), None)
    for row in rows:
        row["vs_w2"] = None if w2 is None else round(row["final"] - w2, 4)
    write_atomic(RESULT_JSON, json.dumps({"made": stamp(), "rows": rows}, ensure_ascii=False, indent=2))
    lines = ["# Training comparison (same 100 holdout songs, lower is better)", "",
             "| run | train songs | epochs | LoRA lr | rank | steps | baseline | best (step) | final | vs W2 | minutes |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        delta = "" if row["vs_w2"] is None else f"{row['vs_w2']:+.4f}"
        lines.append(f"| {row['name']} | {row['train_songs']} | {row['epochs']} | {row['lr_lora']} | {row['rank']} | {row['steps']} | "
                     f"{row['baseline']:.4f} | {row['best']:.4f} ({row['best_step']}) | {row['final']:.4f} | {delta} | {row['minutes']} |")
    curves = [row for row in rows if row.get("epoch_curve")]
    if curves:
        top = max(max(row["epoch_curve"]) for row in curves)
        lines += ["", "## Holdout loss at the end of each epoch (the cosine lr is not fully decayed before the last epoch)", "",
                  "| run | " + " | ".join(f"e{n}" for n in range(1, top + 1)) + " |", "|---" * (top + 1) + "|"]
        for row in curves:
            lines.append(f"| {row['name']} | " + " | ".join(
                f"{row['epoch_curve'][n]:.4f}" if n in row["epoch_curve"] else "" for n in range(1, top + 1)) + " |")
    write_atomic(RESULT_MD, "\n".join(lines) + "\n")
    trained = [row for row in rows if not row["reference"]]
    if trained:
        best = min(trained, key=lambda row: row["best"])
        patch_progress(stage="完成", train_seconds=round(best["minutes"] * 60, 1), baseline=best["baseline"], final=best["final"],
                       train_note=(f"整首訓練完成。最佳 {best['best']:.4f}（第 {best['best_step']} 步），{best['name']}，起點 {best['baseline']:.4f}，"
                                   f"訓練 {best['minutes']} 分。對比表在 {RESULT_MD}。"),
                       latency="全部訓練完成。")


# ----------------------------------------------------------------------------- driver

def run_all():
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / "pipeline.pid").write_text(str(os.getpid()), encoding="utf-8")
    state = load_state()
    state.setdefault("stages", {})
    log(f"pipeline start pid {os.getpid()} stages done: {sorted(state['stages'])}")
    for name, function in (("generate", stage_generate), ("extract", stage_extract), ("flag", stage_flag), ("train", stage_train)):
        if state["stages"].get(name, {}).get("status") == "done":
            continue
        state["stage"] = name
        state["stage_since"] = stamp()
        save_state(state)
        log(f"stage {name} begins")
        function(state)
    state["stage"] = "done"
    save_state(state)
    log("pipeline done")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "run":
        crashes = 0
        while True:
            try:
                run_all()
                break
            except SystemExit:
                raise
            except Exception as exc:  # noqa: BLE001  transient file-system or process errors resume the stage
                crashes += 1
                state = load_state()
                if crashes > 20:
                    alert(state, "fatal", f"pipeline crashed {crashes} times, last {type(exc).__name__}: {exc}")
                    raise
                log(f"pipeline error {type(exc).__name__}: {exc}; resuming in {POLL_S}s ({crashes}/20)")
                time.sleep(POLL_S)
    elif command == "flag":
        flag(dry_run="--dry-run" in sys.argv)
    elif command == "plan":
        print(json.dumps(load_plan(), ensure_ascii=False, indent=2))
    elif command == "status":
        print(json.dumps(load_state(), ensure_ascii=False, indent=2))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
