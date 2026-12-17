"""Generate songs on H200 GPUs 0-7 from Suno lyrics and style.

Output layout matches the V100 retrain tree, rooted at /public/sunchoi/yue2_retrain.
The prompts are the first TOTAL rows of one fixed round-robin order, so a bigger TOTAL only
appends. This run covers indices START..TOTAL-1; the defaults are 2000..9999, the 8,000 songs
after the first 2,000 (batch_00000/batch_02000 onward). Each GPU owns (TOTAL-START)/8 songs
and runs 12 pipelines so the card's memory is used. Every worker loads the weights first.
The first song starts only after all of them have written weights_ready. A rerun of group
skips songs that already have an .ok marker.

  h200_retrain.py select | group GPU | generate GPU WORKER
  YUE2_TOTAL, YUE2_START override the defaults (10000, 2000).
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

from suno12w_v9_one import lyrics_from_sections, style_text

DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
JSONL = DATA / "suno_12w" / "suno_12w.jsonl"
OUT = DATA / "yue2_retrain"
PROGRESS = OUT / "progress.json"
FAILURES = OUT / "failures.tsv"
MODEL = str(DATA / "yue2_files" / "YuE2-3B")
VAE = str(DATA / "yue2_files" / "YuE2-Vae")
TOTAL = int(os.environ.get("YUE2_TOTAL", "10000"))
START = int(os.environ.get("YUE2_START", "2000"))
GPUS = (0, 1, 2, 3, 4, 5, 6, 7)
RUN_TOTAL = TOTAL - START
PER_GPU = RUN_TOTAL // len(GPUS)
WORKERS_PER_GPU = 12
SECONDS_PER_SONG = 13.0
if not 0 <= START < TOTAL or RUN_TOTAL % len(GPUS):
    raise SystemExit(f"YUE2_START={START} YUE2_TOTAL={TOTAL} must leave a multiple of {len(GPUS)} songs")
WEIGHT_TIMEOUT_S = 45 * 60


def step(text):
    print(text, flush=True)


def lyric_chars(sections):
    return sum(len(str(sec.get("text") or "").strip()) for sec in sections or [])


def batch_rel(index):
    top = (index // 10000) * 10000
    sub = (index // 100) * 100
    return Path(f"batch_{top:05d}") / f"batch_{sub:05d}"


def song_id(row):
    return f"{row['song_id']}_0"


def seed_for(ident):
    digest = hashlib.sha256(ident.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little") % (2**31)


def choose_rows():
    buckets = defaultdict(list)
    with JSONL.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if int(row.get("track_index", -1)) != 0:
                continue
            if lyric_chars(row.get("sections")) < 20 or not str(row.get("style") or "").strip():
                continue
            tag = str(row["style"]).split(",")[0].strip() or "other"
            buckets[tag].append(row)
    chosen = []
    tags = sorted(buckets)
    cursor = 0
    while len(chosen) < TOTAL:
        grew = False
        for tag in tags:
            rows = buckets[tag]
            if cursor >= len(rows):
                continue
            chosen.append(rows[cursor])
            grew = True
            if len(chosen) >= TOTAL:
                break
        if not grew:
            break
        cursor += 1
    if len(chosen) < TOTAL:
        raise SystemExit(f"only found {len(chosen)} prompts")
    if len({row["song_id"] for row in chosen}) != TOTAL:
        raise SystemExit("the chosen prompts repeat a song_id")
    return chosen


def archive_previous_run():
    """Keep the lists, worker logs and progress of the earlier run before this run replaces them."""
    lists = OUT / "lists"
    if lists.is_dir() and not (OUT / "lists_prev").exists():
        lists.rename(OUT / "lists_prev")
    old_logs = OUT / "logs" / "run_prev"
    if not old_logs.exists():
        old_logs.mkdir(parents=True, exist_ok=True)
        for path in sorted((OUT / "logs").glob("gpu*_w*.log")) + sorted((OUT / "logs").glob("gpu*_group.*")):
            path.rename(old_logs / path.name)
    if PROGRESS.is_file() and not (OUT / "progress_prev.json").exists():
        shutil.copy2(PROGRESS, OUT / "progress_prev.json")


def write_lists():
    rows = choose_rows()
    archive_previous_run()
    lists = OUT / "lists"
    lists.mkdir(parents=True, exist_ok=True)
    names = []
    for gpu in GPUS:
        first = START + gpu * PER_GPU
        chunk = rows[first:first + PER_GPU]
        buckets = [[] for _ in range(WORKERS_PER_GPU)]
        for local, row in enumerate(chunk):
            buckets[local % WORKERS_PER_GPU].append({
                "index": first + local,
                "song_id": row["song_id"],
                "style": row["style"],
                "sections": row["sections"],
            })
        for worker, items in enumerate(buckets):
            path = lists / f"gpu{gpu}_w{worker}.jsonl"
            with path.open("w", encoding="utf-8") as handle:
                for item in items:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")
            names.append(f"gpu{gpu}_w{worker}.log")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "workers.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    step(f"listed songs={RUN_TOTAL} first_index={START} last_index={TOTAL - 1} workers={len(names)}")


def run_gpus():
    """GPUs that really generate (the pipeline sets YUE2_RUN_GPUS); the weights barrier waits for these only."""
    chosen = tuple(int(item) for item in os.environ.get("YUE2_RUN_GPUS", "").split(",") if item.strip())
    return chosen or GPUS


def gpu_label():
    chosen = run_gpus()
    return "0-7" if chosen == GPUS else ",".join(str(item) for item in chosen)


def worker_slots():
    return [(gpu, worker) for gpu in run_gpus() for worker in range(WORKERS_PER_GPU)]


def clear_run_markers():
    for folder in (OUT / "logs" / "ready", OUT / "logs" / "pids"):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True, exist_ok=True)
    if FAILURES.exists():
        FAILURES.unlink()


def publish_pid(gpu, worker):
    folder = OUT / "logs" / "pids"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"gpu{gpu}_w{worker}").write_text(str(os.getpid()), encoding="utf-8")


def peer_dead(gpu, worker):
    ready_path = OUT / "logs" / "ready" / f"gpu{gpu}_w{worker}"
    pid_path = OUT / "logs" / "pids" / f"gpu{gpu}_w{worker}"
    if ready_path.is_file() or not pid_path.is_file():
        return False
    try:
        os.kill(int(pid_path.read_text(encoding="utf-8").strip()), 0)
    except (OSError, ValueError):
        return True
    return False


def arm_generation():
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    with PROGRESS.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        payload = json.loads(raw) if raw.strip() else {}
        if payload.get("stage") == "載入權重":
            payload["stage"] = "推理"
            payload["gen_started"] = time.time()
            payload["note"] = f"權重已全部載入，開始生成第 {START + 1} 到 {TOTAL} 首，共 {RUN_TOTAL} 首。"
            payload["latency"] = f"權重已到齊，生成剛開始。預計約 {RUN_TOTAL * SECONDS_PER_SONG / 3600:.0f} 小時，完成幾首後改用實測。"
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            handle.seek(0)
            handle.truncate()
            handle.write(text)
            handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def wait_until_weights_ready(gpu, worker):
    ready_dir = OUT / "logs" / "ready"
    ready_dir.mkdir(parents=True, exist_ok=True)
    (ready_dir / f"gpu{gpu}_w{worker}").write_text(str(time.time()), encoding="utf-8")
    step(f"weights_ready gpu={gpu} worker={worker}")
    slots = worker_slots()
    deadline = time.time() + WEIGHT_TIMEOUT_S
    last_log = 0.0
    while True:
        ready = sum((ready_dir / f"gpu{item_gpu}_w{item_worker}").is_file() for item_gpu, item_worker in slots)
        if ready >= len(slots):
            break
        now = time.time()
        if now - last_log >= 30:
            dead = [f"gpu{item_gpu}_w{item_worker}" for item_gpu, item_worker in slots if peer_dead(item_gpu, item_worker)]
            step(f"weights_wait ready={ready}/{len(slots)} dead_peers={len(dead)}")
            last_log = now
        if now >= deadline:
            step(f"weights_barrier_timeout ready={ready}/{len(slots)}, going on without the rest")
            break
        time.sleep(2)
    arm_generation()
    step(f"weights_go gpu={gpu} worker={worker}")


def record_failure(ident, message):
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    text = " ".join(str(message).split())[:180]
    with FAILURES.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.write(f"{ident}\t{text}\n")
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def update_progress(success):
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    with PROGRESS.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        payload = json.loads(raw) if raw.strip() else {}
        payload["done"] = int(payload.get("done") or 0) + (1 if success else 0)
        payload["failed"] = int(payload.get("failed") or 0) + (0 if success else 1)
        payload["total"] = RUN_TOTAL
        payload["stage"] = "推理"
        payload.setdefault("gen_started", time.time())
        elapsed = max(0.0, time.time() - float(payload["gen_started"]))
        done = payload["done"]
        per = elapsed / done if done else 0
        left = (RUN_TOTAL - done) * per if per else 0
        payload["note"] = f"GPU {gpu_label()} 推理 {done} / {RUN_TOTAL}（第 {START + 1} 到 {TOTAL} 首），失敗 {payload['failed']}，已跑 {elapsed / 60:.1f} 分"
        payload["latency"] = (
            f"生成已跑 {elapsed / 60:.1f} 分，約每首 {per:.1f} 秒，剩餘約 {left / 60:.0f} 分。"
            if done else "生成剛開始。"
        )
        payload.setdefault("train_note", "訓練還沒開始。生成全部完成後會自動開始。")
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        handle.seek(0)
        handle.truncate()
        handle.write(text)
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def generate(gpu, worker):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["PATH"] = str(DATA / "bin") + os.pathsep + os.environ.get("PATH", "")
    import torch
    torch.set_num_threads(1)
    from yue2.pipeline import YuE2Pipeline

    rows = []
    listing = OUT / "lists" / f"gpu{gpu}_w{worker}.jsonl"
    with listing.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    step(f"worker_start gpu={gpu} worker={worker} songs={len(rows)}")
    publish_pid(gpu, worker)
    pipe = YuE2Pipeline.from_pretrained(
        MODEL, vae=VAE, local_files_only=True, device="cuda",
        memory_budget_gib=46, backend="torch-eager", progress=False)
    wait_until_weights_ready(gpu, worker)
    done = 0
    failed = 0
    for row in rows:
        ident = song_id(row)
        rel = batch_rel(int(row["index"]))
        marker = OUT / "audio" / rel / f"{ident}.ok"
        if marker.is_file():
            done += 1
            continue
        folder = OUT / "work" / f"g{gpu}w{worker}" / ident
        try:
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir(parents=True, exist_ok=True)
            started = time.perf_counter()
            result = pipe(
                id=ident,
                style=style_text(row["song_id"], row["style"]),
                lyrics=lyrics_from_sections(row["sections"]),
                cot="full",
                seed=seed_for(ident),
            )
            result.save_artifacts(folder)
            mapping = {
                "audio.mp3": OUT / "audio" / rel / f"{ident}.mp3",
                "audio.flac": OUT / "audio" / rel / f"{ident}.flac",
                "request.json": OUT / "prompt" / rel / f"{ident}.json",
                "score.abc": OUT / "abc" / rel / f"{ident}.abc",
                "semantic.npy": OUT / "token" / rel / f"{ident}.semantic.npy",
                "abc_tokens.npy": OUT / "token" / rel / f"{ident}.abc_tokens.npy",
                "prefix.npy": OUT / "token" / rel / f"{ident}.prefix.npy",
                "latent.npy": OUT / "latent" / rel / f"{ident}.npy",
                "result.json": OUT / "meta" / rel / f"{ident}.result.json",
            }
            for name, dest in mapping.items():
                source = folder / name
                if source.is_file() and source.stat().st_size > 0:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    source.replace(dest)
            shutil.rmtree(folder, ignore_errors=True)
            if not (OUT / "audio" / rel / f"{ident}.flac").is_file() and not (OUT / "audio" / rel / f"{ident}.mp3").is_file():
                raise RuntimeError("no audio file")
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok\n", encoding="utf-8")
            done += 1
            update_progress(True)
            step(f"gpu={gpu} worker={worker} done={done} song={ident} song_s={time.perf_counter() - started:.1f}")
        except Exception as exc:
            failed += 1
            record_failure(ident, f"{type(exc).__name__}: {exc}")
            update_progress(False)
            step(f"gpu={gpu} worker={worker} fail song={ident} error={type(exc).__name__}")
    step(f"worker_done gpu={gpu} worker={worker} done={done} failed={failed}")


MAX_RESTARTS = int(os.environ.get("YUE2_MAX_RESTARTS", "20"))
START_GAP_S = float(os.environ.get("YUE2_START_GAP_S", "1.0"))


def group(gpu):
    """One parent per GPU. A worker that dies (for example killed from outside) is started
    again and skips the songs that already have an .ok marker."""
    logs = OUT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(CUDA_VISIBLE_DEVICES=str(gpu), OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
               OPENBLAS_NUM_THREADS="1", PYTHONUNBUFFERED="1")

    def spawn(worker, append):
        handle = (logs / f"gpu{gpu}_w{worker}.log").open("a" if append else "w", encoding="utf-8")
        return subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "generate", str(gpu), str(worker)],
            stdout=handle, stderr=subprocess.STDOUT, env=env)

    running = {}
    for worker in range(WORKERS_PER_GPU):
        running[worker] = spawn(worker, False)
        time.sleep(START_GAP_S)
    restarts = {worker: 0 for worker in running}
    gave_up = []
    due = {}
    while running or due:
        time.sleep(5)
        for worker, process in list(running.items()):
            code = process.poll()
            if code is None:
                continue
            del running[worker]
            if code == 0:
                continue
            step(f"group gpu={gpu} worker={worker} exit={code} restarts={restarts[worker]}")
            if restarts[worker] >= MAX_RESTARTS:
                gave_up.append(worker)
                continue
            restarts[worker] += 1
            due[worker] = time.time() + 30
        for worker, when in list(due.items()):
            if time.time() >= when:
                del due[worker]
                running[worker] = spawn(worker, True)
    if gave_up:
        raise SystemExit(f"group gpu={gpu} gave up on workers {gave_up}")
    step(f"group gpu={gpu} all workers finished")


def init_progress():
    OUT.mkdir(parents=True, exist_ok=True)
    clear_run_markers()
    PROGRESS.write_text(json.dumps({
        "stage": "載入權重",
        "done": 0,
        "total": RUN_TOTAL,
        "failed": 0,
        "note": f"GPU 0-7 正在載入權重。{len(GPUS) * WORKERS_PER_GPU} 個 worker 到齊後才開始生成第 {START + 1} 到 {TOTAL} 首，共 {RUN_TOTAL} 首，每卡 {PER_GPU} 首。",
        "train_note": "生成完成後依序做 v9 抽取、標記不可用的歌、再訓練對比。",
        "latency": f"正在載入權重。到齊後才開始，預計生成約 {RUN_TOTAL * SECONDS_PER_SONG / 3600:.0f} 小時。",
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "select":
        write_lists()
        init_progress()
        return
    if len(sys.argv) == 3 and sys.argv[1] == "group":
        group(int(sys.argv[2]))
        return
    if len(sys.argv) == 4 and sys.argv[1] == "generate":
        generate(int(sys.argv[2]), int(sys.argv[3]))
        return
    raise SystemExit("usage: h200_retrain.py select | group GPU | generate GPU WORKER")


if __name__ == "__main__":
    main()
