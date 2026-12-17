"""Prepare 100 Suno tracks for the v9 language-model overfit.

Four workers on GPUs 2-5 each handle 25 songs. Logs never include lyric text.
"""
import fcntl
import json
import os
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
SUNO = DATA / "suno_12w"
JSONL = SUNO / "suno_12w.jsonl"
PILOT = Path(os.environ.get("YUE2_PILOT", str(DATA / "yue2_llm_pilot")))
FILES = DATA / "yue2_files"
PROGRESS = PILOT / "progress.json"
GPUS = (2, 3, 4, 5)


def step(text):
    print(text, flush=True)


def audio_path(idx, song_id, track):
    top = (idx // 10000) * 10000
    sub = (idx // 100) * 100
    return SUNO / "suno_wav" / f"batch_{top:05d}" / f"batch_{sub:05d}" / f"{song_id}_{track}.mp3"


def lyric_chars(sections):
    return sum(len(str(sec.get("text") or "").strip()) for sec in sections or [])


def duration_seconds(path):
    import soundfile as sf
    info = sf.info(str(path))
    return float(info.frames) / float(info.samplerate)


def write_progress(payload):
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PROGRESS)


def select():
    buckets = defaultdict(list)
    accepted = 0
    with JSONL.open(encoding="utf-8") as handle:
        for idx, line in enumerate(handle):
            row = json.loads(line)
            if int(row.get("track_index", -1)) != 0:
                continue
            if lyric_chars(row.get("sections")) < 20 or not str(row.get("style") or "").strip():
                continue
            path = audio_path(idx, row["song_id"], 0)
            if not path.is_file():
                continue
            try:
                seconds = duration_seconds(path)
            except Exception:
                continue
            if not 30 <= seconds <= 240:
                continue
            tag = str(row["style"]).split(",")[0].strip() or "other"
            buckets[tag].append({
                "id": f"{row['song_id']}_0",
                "song_id": row["song_id"],
                "track_index": 0,
                "style": row["style"],
                "sections": row["sections"],
                "audio": str(path),
                "seconds": round(seconds, 2),
            })
            accepted += 1
            if accepted >= 400:
                break
    chosen = []
    tags = sorted(buckets)
    cursor = 0
    while len(chosen) < 100:
        grew = False
        for tag in tags:
            rows = buckets[tag]
            if cursor >= len(rows):
                continue
            chosen.append(rows[cursor])
            grew = True
            if len(chosen) >= 100:
                break
        if not grew:
            break
        cursor += 1
    if len(chosen) < 100:
        raise SystemExit(f"only found {len(chosen)} songs")
    PILOT.mkdir(parents=True, exist_ok=True)
    manifest = PILOT / "manifest.jsonl"
    with manifest.open("w", encoding="utf-8") as handle:
        for row in chosen:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    for index, gpu in enumerate(GPUS):
        shard = [row["id"] for row in chosen[index * 25:(index + 1) * 25]]
        (PILOT / f"shard_gpu{gpu}.txt").write_text("\n".join(shard) + "\n", encoding="utf-8")
    for stale in PILOT.glob("shard_gpu*.txt"):
        if stale.name not in {f"shard_gpu{gpu}.txt" for gpu in GPUS}:
            stale.unlink()
    names = "、".join(str(gpu) for gpu in GPUS)
    write_progress({
        "stage": "已抽樣",
        "done": 0,
        "total": 100,
        "gpus": {str(gpu): {"done": 0, "total": 25, "seconds": 0} for gpu in GPUS},
        "note": f"100 首已分成 GPU {names}，每卡 25 首。",
    })
    step(f"selected={len(chosen)}")


def load_manifest():
    rows = {}
    with (PILOT / "manifest.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            rows[row["id"]] = row
    return rows


def count_ready():
    manifest = PILOT / "manifest.jsonl"
    if not manifest.is_file():
        return 0, 0
    ready = 0
    total = 0
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        total += 1
        row = json.loads(line)
        if (PILOT / row["id"] / "request.json").is_file():
            ready += 1
    return ready, total


def record_failure(song, message):
    path = PILOT / "failures.tsv"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = " ".join(str(message).split())[:180]
    with path.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.write(f"{song}\t{text}\n")
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def update_gpu(gpu, done, failed, seconds, song):
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    with PROGRESS.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        payload = json.loads(raw) if raw.strip() else {"gpus": {}}
        payload.setdefault("gpus", {})
        payload["gpus"][str(gpu)] = {
            "done": done, "total": 25, "seconds": round(seconds, 1), "song": song, "failed": failed,
        }
        ready, manifest_total = count_ready()
        rows = list(payload["gpus"].values())
        payload["done"] = ready or sum(int(item.get("done") or 0) for item in rows)
        fail_path = PILOT / "failures.tsv"
        file_failed = 0
        if fail_path.is_file():
            file_failed = sum(1 for line in fail_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
        payload["failed"] = file_failed or sum(int(item.get("failed") or 0) for item in rows)
        payload["total"] = manifest_total or 100
        payload["stage"] = "轉譜與 v9"
        payload.setdefault("gen_started", time.time())
        elapsed = max(0.0, time.time() - float(payload["gen_started"]))
        names = "、".join(sorted(payload["gpus"], key=lambda item: int(item)))
        per = elapsed / payload["done"] if payload["done"] else 0
        left = ((payload["total"] - payload["done"]) * per) if per else 0
        payload["note"] = (
            f"GPU {names} 正在準備數據 {payload['done']} / {payload['total']}，失敗 {payload['failed']}，"
            f"已跑 {elapsed / 60:.1f} 分"
        )
        payload["latency"] = (
            f"生成已跑 {elapsed / 60:.1f} 分。"
            + (f"完成 {payload['done']} 首，約每首 {per:.1f} 秒，剩餘約 {left / 60:.0f} 分。" if payload["done"] else "還沒有完成的歌。")
        )
        payload.setdefault("train_note", "訓練還沒開始。")
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        handle.seek(0)
        handle.truncate()
        handle.write(text)
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def prepare(gpu, list_path=None):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["PATH"] = str(DATA / "bin") + os.pathsep + os.environ.get("PATH", "")
    from suno12w_v9_one import lyrics_from_sections, style_text
    from transformers import AutoModel
    import numpy as np
    import soundfile as sf
    import torch
    torch.set_num_threads(1)
    import suno12w_semantic as sem
    import suno12w_v9_one as v9

    rows = load_manifest()
    ids = Path(list_path or (PILOT / f"shard_gpu{gpu}.txt")).read_text(encoding="utf-8").split()
    step(f"worker_start gpu={gpu} songs={len(ids)}")
    load_started = time.perf_counter()
    sheet = AutoModel.from_pretrained(
        str(FILES / "SheetSage2"), trust_remote_code=True, local_files_only=True,
        base_model_path=str(FILES / "MERT-v2-FullSong")).eval().cuda()
    mert = str(FILES / "MERT-v2-FullSong")
    head_path = FILES / "yue2-mothersuperior-realaudio-tokenizer-v4" / "tokenizer_head_joint_v9.safetensors"
    v9.MERT = mert
    v9.HEAD = head_path
    sem.MERT = mert
    sem.HEAD = head_path
    processor, mert_model = sem.load_mert()
    head = v9.SemanticHead()
    head.load(head_path)
    step(f"gpu={gpu} load_s={time.perf_counter() - load_started:.1f}")
    started = time.perf_counter()
    done = 0
    failed = 0
    for song_id in ids:
        row = rows[song_id]
        folder = PILOT / song_id
        folder.mkdir(parents=True, exist_ok=True)
        abc_path = folder / "score.abc"
        code_path = folder / "semantic_v9.npy"
        t0 = time.perf_counter()
        try:
            if not abc_path.is_file():
                scratch = folder / "score_tmp"
                if scratch.exists():
                    shutil.rmtree(scratch)
                scratch.mkdir(parents=True, exist_ok=True)
                result = sheet.transcribe(row["audio"], output_dir=str(scratch), dtype="fp32")
                score = scratch / "score.abc"
                if not score.is_file() or score.stat().st_size == 0:
                    raise RuntimeError(f"abc_error={result.get('abc_error')}")
                score.replace(abc_path)
                shutil.rmtree(scratch, ignore_errors=True)
            if not code_path.is_file():
                data, rate = sf.read(row["audio"], always_2d=True, dtype="float32")
                mono = torch.from_numpy(np.ascontiguousarray(data.T)).mean(dim=0)
                if rate != 24000:
                    new_len = max(1, int(round(mono.shape[-1] * 24000 / rate)))
                    mono = torch.nn.functional.interpolate(
                        mono.view(1, 1, -1), size=new_len, mode="linear", align_corners=False)[0, 0]
                codes = head.codes(sem.song_features(processor, mert_model, mono.cpu()))
                np.save(code_path, codes.astype("int32"))
            request = {
                "id": song_id,
                "style": style_text(row["song_id"], row["style"]),
                "lyrics": lyrics_from_sections(row["sections"]),
                "abc": abc_path.read_text(encoding="utf-8"),
                "seconds": row["seconds"],
            }
            (folder / "request.json").write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            done += 1
            update_gpu(gpu, done, failed, time.perf_counter() - started, song_id)
            step(f"gpu={gpu} done={done} failed={failed} song={song_id} song_s={time.perf_counter() - t0:.1f}")
        except Exception as exc:
            failed += 1
            shutil.rmtree(folder / "score_tmp", ignore_errors=True)
            record_failure(song_id, f"{type(exc).__name__}: {exc}")
            update_gpu(gpu, done, failed, time.perf_counter() - started, song_id)
            step(f"gpu={gpu} fail song={song_id} error={type(exc).__name__}")
    step(f"worker_done gpu={gpu} done={done} failed={failed} elapsed_s={time.perf_counter() - started:.1f}")


def select_valid():
    excluded = set()
    old = DATA / "yue2_llm_pilot" / "manifest.jsonl"
    if old.is_file():
        for line in old.read_text(encoding="utf-8").splitlines():
            if line.strip():
                excluded.add(json.loads(line)["id"])
    buckets = defaultdict(list)
    accepted = 0
    with JSONL.open(encoding="utf-8") as handle:
        for idx, line in enumerate(handle):
            row = json.loads(line)
            if int(row.get("track_index", -1)) != 0:
                continue
            ident = f"{row['song_id']}_0"
            if ident in excluded:
                continue
            if lyric_chars(row.get("sections")) < 20 or not str(row.get("style") or "").strip():
                continue
            path = audio_path(idx, row["song_id"], 0)
            if not path.is_file():
                continue
            try:
                seconds = duration_seconds(path)
            except Exception:
                continue
            if not 30 <= seconds <= 240:
                continue
            tag = str(row["style"]).split(",")[0].strip() or "other"
            buckets[tag].append({
                "id": ident,
                "song_id": row["song_id"],
                "track_index": 0,
                "style": row["style"],
                "sections": row["sections"],
                "audio": str(path),
                "seconds": round(seconds, 2),
            })
            accepted += 1
            if accepted >= 8000:
                break
    chosen = []
    tags = sorted(buckets)
    cursor = 0
    while len(chosen) < 2064:
        grew = False
        for tag in tags:
            rows = buckets[tag]
            if cursor >= len(rows):
                continue
            chosen.append(rows[cursor])
            grew = True
            if len(chosen) >= 2064:
                break
        if not grew:
            break
        cursor += 1
    if len(chosen) < 2064:
        raise SystemExit(f"only found {len(chosen)} validation songs")
    dest = DATA / "yue2_llm_valid"
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "manifest.jsonl").open("w", encoding="utf-8") as handle:
        for row in chosen:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    holdout = [row["id"] for row in chosen[::32][:64]]
    (dest / "holdout.txt").write_text("\n".join(holdout) + "\n", encoding="utf-8")
    (dest / "all.ids").write_text("\n".join(row["id"] for row in chosen) + "\n", encoding="utf-8")
    write_target = dest / "progress.json"
    write_target.write_text(json.dumps({
        "stage": "已抽樣",
        "done": 0,
        "total": 2064,
        "gpus": {},
        "note": "2000 首訓練加 64 首留出已抽好，準備把顯存疊滿。",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    step(f"valid_selected={len(chosen)} holdout={len(holdout)}")


def group(gpu, per):
    import subprocess
    processes = []
    logs = PILOT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    for index in range(per):
        listing = PILOT / "lists" / f"gpu{gpu}_w{index}.txt"
        handle = (logs / f"gpu{gpu}_w{index}.log").open("w", encoding="utf-8")
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "worker", str(gpu), str(listing)],
            stdout=handle, stderr=subprocess.STDOUT,
        ))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        raise SystemExit(f"group gpu={gpu} exits={codes}")


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "select":
        select()
        return
    if len(sys.argv) == 2 and sys.argv[1] == "select-valid":
        select_valid()
        return
    if len(sys.argv) == 4 and sys.argv[1] == "group":
        group(int(sys.argv[2]), int(sys.argv[3]))
        return
    if sys.argv[1] == "worker" and len(sys.argv) in (3, 4):
        prepare(int(sys.argv[2]), sys.argv[3] if len(sys.argv) == 4 else None)
        return
    raise SystemExit("usage: h200_llm_prep.py select | worker GPU")


if __name__ == "__main__":
    main()
