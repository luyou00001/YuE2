"""Generate 2,000 songs on H200 GPUs 0-7 from Suno lyrics and style.

Output layout is <kind>/batch_X/batch_Y/<file> under /public/sun/yue2_retrain. The V100 tree
changed on 2026-12-04 to batch_X/batch_Y/<kind>/<file>; this H200 tree keeps the old layout.
Each GPU owns 250 songs and runs 12 pipelines so the card's memory is used.
Every worker loads the weights first. The first song starts only after all of
them have written weights_ready.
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

DATA = Path(os.environ.get("YUE2_DATA", "/public/sun"))
JSONL = DATA / "suno_12w" / "suno_12w.jsonl"
OUT = DATA / "yue2_retrain"
PROGRESS = OUT / "progress.json"
FAILURES = OUT / "failures.tsv"
MODEL = str(DATA / "yue2_files" / "YuE2-3B")
VAE = str(DATA / "yue2_files" / "YuE2-Vae")
TOTAL = 2000
PER_GPU = 250
WORKERS_PER_GPU = 12
GPUS = (0, 1, 2, 3, 4, 5, 6, 7)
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
    return chosen


def write_lists():
    rows = choose_rows()
    lists = OUT / "lists"
    lists.mkdir(parents=True, exist_ok=True)
    holdout = []
    names = []
    for gpu in GPUS:
        chunk = rows[gpu * PER_GPU:(gpu + 1) * PER_GPU]
        buckets = [[] for _ in range(WORKERS_PER_GPU)]
        for local, row in enumerate(chunk):
            item = {
                "index": gpu * PER_GPU + local,
                "song_id": row["song_id"],
                "style": row["style"],
                "sections": row["sections"],
            }
            buckets[local % WORKERS_PER_GPU].append(item)
            if item["index"] % 156 == 0:
                holdout.append(song_id(row))
        for worker, items in enumerate(buckets):
            path = lists / f"gpu{gpu}_w{worker}.jsonl"
            with path.open("w", encoding="utf-8") as handle:
                for item in items:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")
            names.append(f"gpu{gpu}_w{worker}.log")
    (OUT / "holdout.txt").write_text("\n".join(holdout) + "\n", encoding="utf-8")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "workers.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    step(f"listed songs={TOTAL} holdout={len(holdout)} workers={len(names)}")


def worker_slots():
    return [(gpu, worker) for gpu in GPUS for worker in range(WORKERS_PER_GPU)]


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
            payload["note"] = "權重已全部載入，開始生成 2000 首。"
            payload["latency"] = "權重已到齊，生成剛開始。預計約 9.6 小時，完成幾首後改用實測。"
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
        dead = [f"gpu{item_gpu}_w{item_worker}" for item_gpu, item_worker in slots if peer_dead(item_gpu, item_worker)]
        if dead:
            raise SystemExit("weights barrier peer died: " + ",".join(dead[:8]))
        ready = sum((ready_dir / f"gpu{item_gpu}_w{item_worker}").is_file() for item_gpu, item_worker in slots)
        if ready >= len(slots):
            break
        now = time.time()
        if now - last_log >= 30:
            step(f"weights_wait ready={ready}/{len(slots)}")
            last_log = now
        if now >= deadline:
            raise SystemExit(f"weights barrier timeout ready={ready}/{len(slots)}")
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
        payload["total"] = TOTAL
        payload["stage"] = "推理"
        payload.setdefault("gen_started", time.time())
        elapsed = max(0.0, time.time() - float(payload["gen_started"]))
        done = payload["done"]
        per = elapsed / done if done else 0
        left = (TOTAL - done) * per if per else 0
        payload["note"] = f"GPU 0-7 推理 {done} / {TOTAL}，失敗 {payload['failed']}，已跑 {elapsed / 60:.1f} 分"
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


def group(gpu):
    logs = OUT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    processes = []
    for worker in range(WORKERS_PER_GPU):
        handle = (logs / f"gpu{gpu}_w{worker}.log").open("w", encoding="utf-8")
        env = os.environ.copy()
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
        env["OMP_NUM_THREADS"] = "1"
        env["MKL_NUM_THREADS"] = "1"
        env["OPENBLAS_NUM_THREADS"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "generate", str(gpu), str(worker)],
            stdout=handle, stderr=subprocess.STDOUT, env=env,
        ))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        raise SystemExit(f"group gpu={gpu} exits={codes}")


def init_progress():
    OUT.mkdir(parents=True, exist_ok=True)
    clear_run_markers()
    PROGRESS.write_text(json.dumps({
        "stage": "載入權重",
        "done": 0,
        "total": TOTAL,
        "failed": 0,
        "note": "GPU 0-7 正在載入權重。96 個 worker 到齊後才開始生成 2000 首，每卡 250 首。",
        "train_note": "訓練還沒開始。生成全部完成後會自動開始。整首訓練預計約 40 分。",
        "latency": "正在載入權重。到齊後才開始，預計生成約 9.6 小時。",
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
