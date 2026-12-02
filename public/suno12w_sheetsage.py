"""Transcribe the 12w mixes with four SheetSage2 processes on each GPU.

Copies one mp3, writes the ABC, uploads that file, then deletes the mp3.
A failed song is recorded and left without an ABC so a later run can retry it.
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
PER_GPU = 4
DRIVER_LIBCUDA = (
    "/usr/lib/x86_64-linux-gnu/libcuda.so.1",
    "/usr/lib64/libcuda.so.1",
)


def driver_libcuda():
    for path in DRIVER_LIBCUDA:
        if Path(path).is_file():
            return path
    return ""


def cuda_env(base):
    env = dict(base)
    library = driver_libcuda()
    parts = []
    for item in env.get("LD_LIBRARY_PATH", "").split(":"):
        if item and "/compat" not in item:
            parts.append(item)
    if library:
        parts.insert(0, str(Path(library).parent))
        preload = env.get("LD_PRELOAD", "")
        env["LD_PRELOAD"] = library if not preload else library + " " + preload
    env["LD_LIBRARY_PATH"] = ":".join(parts)
    return env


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


def obs_file_exists(mox, uri):
    for name in ("exists", "file_exists"):
        probe = getattr(mox.file, name, None)
        if probe is None:
            continue
        try:
            return bool(probe(uri))
        except Exception:
            return False
    return False


def abc_on_obs(rel):
    try:
        import moxing as mox
    except Exception:
        return False
    key = Path(rel).with_suffix(".abc").as_posix()
    return obs_file_exists(mox, f"{OBS_ABC}/{key}")


def upload_file(path):
    import moxing as mox
    rel = path.relative_to(OUT).as_posix()
    mox.file.copy(str(path), f"{OBS_ABC}/{rel}")
    Path(str(path) + ".obs").write_text("ok\n", encoding="utf-8")


def upload_failures():
    if FAILURES.is_file():
        upload_file(FAILURES)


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


def transcribe_shard(worker, workers, gpu, machine=0, machines=1):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    import torch
    from transformers import AutoModel
    if not torch.cuda.is_available():
        raise SystemExit(f"worker {worker} has no CUDA device")
    torch.set_num_threads(1)
    rows = [rel for index, rel in enumerate(load_rows()) if index % machines == machine]
    rows = [rel for index, rel in enumerate(rows) if index % workers == worker]
    print(
        f"worker={worker} gpu={gpu} machine={machine}/{machines} assigned={len(rows)}",
        flush=True,
    )
    model = AutoModel.from_pretrained(
        SHEET, trust_remote_code=True, local_files_only=True, base_model_path=MERT,
    ).eval().cuda()
    done = skip = fail = 0
    audio = TMP / f"worker{worker}.mp3"
    scratch = TMP / f"worker{worker}_score"
    for rel in rows:
        target = destination(rel)
        mark = Path(str(target) + ".obs")
        try:
            if mark.is_file() or (target.is_file() and target.stat().st_size > 0):
                if target.is_file() and target.stat().st_size > 0 and not mark.is_file():
                    upload_file(target)
                    print(f"worker={worker} uploaded song={Path(rel).stem}", flush=True)
                skip += 1
                continue
            if abc_on_obs(rel):
                skip += 1
                continue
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
            upload_file(target)
            done += 1
            print(
                f"worker={worker} gpu={gpu} done={done} skip={skip} fail={fail} song={Path(rel).stem}",
                flush=True)
        except Exception as exc:
            fail += 1
            record_failure(rel, f"{type(exc).__name__}: {exc}")
            try:
                upload_failures()
            except Exception as upload_error:
                print(f"worker={worker} failure_upload_error={upload_error}", flush=True)
            print(
                f"worker={worker} gpu={gpu} done={done} skip={skip} fail={fail} song={Path(rel).stem} "
                f"error={type(exc).__name__}: {exc}",
                flush=True)
        finally:
            audio.unlink(missing_ok=True)
            if scratch.exists():
                shutil.rmtree(scratch, ignore_errors=True)
    print(f"worker={worker} worker_done done={done} skip={skip} fail={fail}", flush=True)
    return fail


def launch(gpus, machine=0, machines=1):
    if machine < 0 or machine >= machines:
        raise SystemExit(f"machine {machine} is outside 0..{machines - 1}")
    workers = gpus * PER_GPU
    load_rows()
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    if FAILURES.exists():
        FAILURES.replace(OUT / "failures.prev.tsv")
    FAILURES.write_text("", encoding="utf-8")
    print(
        f"sheetsage_12w_start gpus={gpus} workers={workers} per_gpu={PER_GPU} "
        f"machine={machine} machines={machines}",
        flush=True,
    )
    processes = []
    for worker in range(workers):
        gpu = worker // PER_GPU
        env = cuda_env(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()),
             "--worker", str(worker), "--workers", str(workers), "--gpu", str(gpu),
             "--machine", str(machine), "--machines", str(machines)],
            cwd=ROOT, env=env))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        print(f"sheetsage_12w_failed exits={codes}", flush=True)
        raise SystemExit(1)
    upload_failures()
    abc_count = sum(1 for _ in OUT.rglob("*.abc"))
    (OUT / "upload_done.txt").write_text(f"abc={abc_count}\nworkers={workers}\n", encoding="utf-8")
    (OUT / "batch_done.txt").write_text(f"gpus={gpus}\nworkers={workers}\n", encoding="utf-8")
    print(f"sheetsage_12w_done gpus={gpus} workers={workers} abc={abc_count}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=int, default=-1)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--gpu", type=int, default=-1)
    parser.add_argument("--gpus", type=int, default=0)
    parser.add_argument("--machine", type=int, default=0)
    parser.add_argument("--machines", type=int, default=1)
    args = parser.parse_args()
    gpus = args.gpus or min(8, gpu_count())
    if args.worker >= 0:
        gpu = args.gpu if args.gpu >= 0 else args.worker // PER_GPU
        transcribe_shard(args.worker, args.workers or gpus * PER_GPU, gpu, args.machine, args.machines)
        return
    launch(gpus, args.machine, args.machines)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
