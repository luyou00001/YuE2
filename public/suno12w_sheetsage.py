"""Transcribe the 12w mixes with one SheetSage2 process per GPU.

Copies one mp3 from OBS, writes the ABC beside the same batch folders, then
deletes the mp3. A song that fails is recorded and left without an ABC so a
later run can retry it. After every shard finishes, the ABC tree is uploaded
once.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "public"))

from suno12w_v9_one import INDEX_DIR, OBS, index_obs

OUT = Path("/cache/yue2_outputs/suno12w_abc")
TMP = Path("/cache/yue2_outputs/suno12w_tmp")
SHEET = "/cache/yue2_files/SheetSage2"
MERT = "/cache/yue2_files/MERT-v2-FullSong"
INDEX = INDEX_DIR / "paths.tsv"
FAILURES = OUT / "failures.tsv"
OBS_ABC = "s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_abc"


def gpu_count():
    try:
        text = subprocess.check_output(["nvidia-smi", "-L"], text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return 1
    count = len([line for line in text.splitlines() if line.strip()])
    return max(1, count)


def load_rows():
    if not INDEX.is_file():
        print("index_start", flush=True)
        index_obs(INDEX)
    rows = []
    with INDEX.open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 4 and parts[3].endswith(".mp3"):
                rows.append(parts[3])
    if not rows:
        raise SystemExit("path index is empty")
    return rows


def record_failure(rel, message):
    text = " ".join(str(message).split())
    line = f"{Path(rel).stem}\t{rel}\t{text}\n"
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    with (OUT / "failures.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with FAILURES.open("a", encoding="utf-8") as handle:
            handle.write(line)
        fcntl.flock(lock, fcntl.LOCK_UN)


def upload_abc():
    import moxing as mox
    abc_count = sum(1 for _ in OUT.rglob("*.abc"))
    fail_count = 0
    if FAILURES.is_file():
        fail_count = sum(1 for line in FAILURES.read_text(encoding="utf-8").splitlines() if line.strip())
    print(f"upload_start abc={abc_count} failures={fail_count}", flush=True)
    mox.file.copy_parallel(str(OUT), OBS_ABC)
    (OUT / "upload_done.txt").write_text(f"abc={abc_count}\nfailures={fail_count}\n", encoding="utf-8")
    print(f"upload_done abc={abc_count} failures={fail_count}", flush=True)


def destination(rel):
    return OUT / Path(rel).with_suffix(".abc")


def copy_audio(rel, dest):
    import moxing as mox
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    mox.file.copy(f"{OBS}/{rel}", str(dest))
    if not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError("copy produced an empty file")


def transcribe_shard(worker, gpus):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(worker)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    import torch
    from transformers import AutoModel
    if not torch.cuda.is_available():
        raise SystemExit(f"gpu {worker} has no CUDA device")
    torch.set_num_threads(2)
    rows = [rel for index, rel in enumerate(load_rows()) if index % gpus == worker]
    print(f"gpu={worker} assigned={len(rows)}", flush=True)
    model = AutoModel.from_pretrained(
        SHEET, trust_remote_code=True, local_files_only=True, base_model_path=MERT,
    ).eval().cuda()
    done = skip = fail = 0
    audio = TMP / f"gpu{worker}.mp3"
    scratch = TMP / f"gpu{worker}_score"
    for rel in rows:
        target = destination(rel)
        if target.is_file() and target.stat().st_size > 0:
            skip += 1
            continue
        try:
            copy_audio(rel, audio)
            if scratch.exists():
                shutil.rmtree(scratch)
            scratch.mkdir(parents=True, exist_ok=True)
            result = model.transcribe(str(audio), output_dir=str(scratch), dtype="fp32")
            score = scratch / "score.abc"
            if not score.is_file() or score.stat().st_size == 0:
                raise RuntimeError(f"abc_error={result.get('abc_error')}")
            target.parent.mkdir(parents=True, exist_ok=True)
            score.replace(target)
            done += 1
            print(
                f"gpu={worker} done={done} skip={skip} fail={fail} song={Path(rel).stem}",
                flush=True)
        except Exception as exc:
            fail += 1
            record_failure(rel, f"{type(exc).__name__}: {exc}")
            print(
                f"gpu={worker} done={done} skip={skip} fail={fail} song={Path(rel).stem} "
                f"error={type(exc).__name__}: {exc}",
                flush=True)
        finally:
            audio.unlink(missing_ok=True)
            if scratch.exists():
                shutil.rmtree(scratch, ignore_errors=True)
    print(f"gpu={worker} worker_done done={done} skip={skip} fail={fail}", flush=True)
    return fail


def launch(gpus):
    load_rows()
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    if FAILURES.exists():
        FAILURES.replace(OUT / "failures.prev.tsv")
    FAILURES.write_text("", encoding="utf-8")
    print(f"sheetsage_12w_start gpus={gpus} out={OUT}", flush=True)
    processes = []
    for worker in range(gpus):
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--worker", str(worker), "--gpus", str(gpus)],
            cwd=ROOT, env=env))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        print(f"sheetsage_12w_failed exits={codes}", flush=True)
        raise SystemExit(1)
    upload_abc()
    (OUT / "batch_done.txt").write_text(f"gpus={gpus}\n", encoding="utf-8")
    print(f"sheetsage_12w_done gpus={gpus}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=int, default=-1)
    parser.add_argument("--gpus", type=int, default=0)
    parser.add_argument("--upload-only", action="store_true")
    args = parser.parse_args()
    if args.upload_only:
        upload_abc()
        return
    gpus = args.gpus or min(8, gpu_count())
    if args.worker >= 0:
        transcribe_shard(args.worker, args.gpus or gpus)
        return
    launch(gpus)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
