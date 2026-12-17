"""Make ABC and v9 codes for the local Suno tracks, one process group per GPU.

Outputs follow the wav batches:

  /public/sunchoi/suno_12w/suno_abc/batch_XXXXX/batch_YYYYY/<song>_<track>.abc
  /public/sunchoi/suno_12w/suno_v9/batch_XXXXX/batch_YYYYY/<song>_<track>.npy

The mp3s are not deleted and nothing is uploaded. A finished file is skipped.

  group GPU PER          start PER workers on this GPU; the caller sets CUDA_VISIBLE_DEVICES
  worker INDEX TOTAL     one worker, rows where line_index % TOTAL == INDEX
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

SUNO = Path("/public/sunchoi/suno_12w")
JSONL = SUNO / "suno_12w.jsonl"
FILES = Path("/public/sunchoi/yue2_files")
MERT = FILES / "MERT-v2-FullSong"
SHEET = FILES / "SheetSage2"
HEAD = FILES / "yue2-mothersuperior-realaudio-tokenizer-v4" / "tokenizer_head_joint_v9.safetensors"
ABC_ROOT = SUNO / "suno_abc"
V9_ROOT = SUNO / "suno_v9"
LOGS = SUNO / "logs_abc_v9"
GPUS = (4, 5, 6, 7)


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def batch_stem(index, song_id, track):
    top = (index // 10000) * 10000
    sub = (index // 100) * 100
    folder = Path(f"batch_{top:05d}") / f"batch_{sub:05d}"
    return folder, f"{song_id}_{track}"


def targets(index, song_id, track):
    folder, stem = batch_stem(index, song_id, track)
    return SUNO / "suno_wav" / folder / f"{stem}.mp3", ABC_ROOT / folder / f"{stem}.abc", V9_ROOT / folder / f"{stem}.npy"


def ready(path):
    return path.is_file() and path.stat().st_size > 0


def record_failure(gpu, worker, ident, stage, message):
    LOGS.mkdir(parents=True, exist_ok=True)
    line = f"{ident}\tgpu={gpu}\tworker={worker}\t{stage}\t{' '.join(str(message).split())[:240]}\n"
    path = LOGS / "failures.tsv"
    with (LOGS / "failures.lock").open("a", encoding="utf-8") as lock:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
        fcntl.flock(lock, fcntl.LOCK_UN)


def assigned(index, total):
    rows = []
    with JSONL.open(encoding="utf-8") as handle:
        for line_index, line in enumerate(handle):
            if line_index % total != index:
                continue
            row = json.loads(line)
            rows.append((line_index, row["song_id"], int(row["track_index"])))
    return rows


def worker(index, total, gpu):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    from transformers import AutoModel
    torch.set_num_threads(1)
    import suno12w_semantic as sem
    import suno12w_v9_one as v9
    sem.MERT = str(MERT)
    v9.MERT = str(MERT)
    v9.HEAD = HEAD
    rows = assigned(index, total)
    say(f"worker={index} gpu={gpu} assigned={len(rows)} total_workers={total}")
    sheet = AutoModel.from_pretrained(
        SHEET, trust_remote_code=True, local_files_only=True, base_model_path=str(MERT),
    ).eval().cuda()
    processor, mert = sem.load_mert()
    head = v9.SemanticHead()
    head.load(HEAD)
    scratch_root = SUNO / "tmp_abc_v9" / f"g{gpu}w{index}"
    done = skip = fail = 0
    started = time.perf_counter()
    for line_index, song_id, track in rows:
        audio, abc_path, v9_path = targets(line_index, song_id, track)
        ident = f"{song_id}_{track}"
        if ready(abc_path) and ready(v9_path):
            skip += 1
            continue
        if not audio.is_file():
            fail += 1
            record_failure(gpu, index, ident, "audio", "mp3 missing")
            continue
        abc_s = v9_s = 0.0
        began = time.perf_counter()
        if not ready(abc_path):
            tick = time.perf_counter()
            try:
                scratch = scratch_root / "score"
                if scratch.exists():
                    shutil.rmtree(scratch)
                scratch.mkdir(parents=True, exist_ok=True)
                result = sheet.transcribe(str(audio), output_dir=str(scratch), dtype="fp32")
                score = scratch / "score.abc"
                if not score.is_file() or score.stat().st_size == 0:
                    raise RuntimeError(f"abc_error={result.get('abc_error')}")
                abc_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = abc_path.with_suffix(".abc.tmp")
                shutil.copyfile(score, tmp)
                tmp.replace(abc_path)
                abc_s = time.perf_counter() - tick
            except Exception as exc:
                fail += 1
                record_failure(gpu, index, ident, "abc", f"{type(exc).__name__}: {exc}")
                say(f"gpu={gpu} worker={index} abc_fail song={ident} error={type(exc).__name__}: {exc}")
            finally:
                shutil.rmtree(scratch_root / "score", ignore_errors=True)
        if not ready(v9_path):
            tick = time.perf_counter()
            try:
                data, rate = sf.read(str(audio), always_2d=True, dtype="float32")
                mono = torch.from_numpy(np.ascontiguousarray(data.mean(axis=1)))
                if rate != 24000:
                    mono = torchaudio.functional.resample(mono.cuda(), rate, 24000).cpu()
                codes = head.codes(sem.song_features(processor, mert, mono))
                if int(codes.min()) < 0 or int(codes.max()) >= 32768:
                    raise RuntimeError("semantic codes are outside 0..32767")
                v9_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = v9_path.with_name(v9_path.stem + ".tmp.npy")
                np.save(tmp, codes.astype("int32"))
                tmp.replace(v9_path)
                v9_s = time.perf_counter() - tick
            except Exception as exc:
                fail += 1
                record_failure(gpu, index, ident, "v9", f"{type(exc).__name__}: {exc}")
                say(f"gpu={gpu} worker={index} v9_fail song={ident} error={type(exc).__name__}: {exc}")
                torch.cuda.empty_cache()
        if ready(abc_path) or ready(v9_path):
            done += 1
            elapsed = time.perf_counter() - started
            say(f"gpu={gpu} worker={index} done={done} skip={skip} fail={fail} "
                f"abc_s={abc_s:.1f} v9_s={v9_s:.1f} song_s={time.perf_counter() - began:.1f} "
                f"elapsed_s={elapsed:.0f} song={ident}")
    say(f"worker_done gpu={gpu} worker={index} done={done} skip={skip} fail={fail}")


def group(gpu, per):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    slot = GPUS.index(gpu)
    total = len(GPUS) * per
    base = slot * per
    say(f"group gpu={gpu} workers={base}..{base + per - 1} of {total}")
    procs = []
    for offset in range(per):
        procs.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "worker", str(base + offset), str(total), str(gpu)],
            cwd=str(ROOT),
        ))
    failed = 0
    for proc in procs:
        code = proc.wait()
        if code != 0:
            failed += 1
            say(f"worker_exit gpu={gpu} code={code}")
    say(f"group_done gpu={gpu} failed_workers={failed}")
    return failed


def self_check():
    audio, abc_path, v9_path = targets(0, "suno_cn_000001", 0)
    if not audio.is_file():
        raise SystemExit(f"path check failed, missing {audio}")
    say(f"path_ok {audio}")
    say(f"abc {abc_path}")
    say(f"v9 {v9_path}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode == "check":
        self_check()
        return
    if mode == "group":
        gpu = int(sys.argv[2])
        per = int(sys.argv[3]) if len(sys.argv) > 3 else 16
        raise SystemExit(group(gpu, per))
    if mode == "worker":
        worker(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
        return
    raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
