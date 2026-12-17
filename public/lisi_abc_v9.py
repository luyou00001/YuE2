"""Extract ABC and v9 codes for the in-house indexes. One process per GPU.

Order is canonical_94w, then suno_134w, then suno_10w. suno_10w is last because
it may overlap the earlier Suno 12w extract. A song with both outputs already
on disk is skipped. The audio file is copied from the filepath column, then
deleted. This script uses fp16 for the v9 encoder so it can run on V100.

The web launcher is public/run_lisi_abc_v9_web.sh. It sets YUE2_WEIGHTS,
YUE2_OUTPUT, YUE2_TRAIN_DATA, YUE2_DIST_RANK and YUE2_WORLD.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

SOURCES = (
    (
        "canonical_94w",
        "s3://ttsingnorth/s00959190/2026/song_process/canonical/data/94w_400s_structured.parquet",
        "94w_400s_structured.parquet",
    ),
    (
        "suno_134w",
        "s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/version/suno_134w.parquet",
        "suno_134w.parquet",
    ),
    (
        "suno_10w",
        "s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/music_10w_duration_aq.parquet",
        "music_10w_duration_aq.parquet",
    ),
)


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


WORKERS_PER_MACHINE = 8
SONG_TOTAL = 938761 + 1345137 + 104363
RECYCLE_EVERY = 50
RECYCLE_CODE = 75


def owned(row, rank, world):
    return row % world == rank


def owned_count(machine, machines, gpu, gpus, total=SONG_TOTAL):
    """How many rows this GPU owns. Row numbers start again inside each dataset, and the three datasets are concatenated."""
    if machines < 1 or gpus < 1 or total < 1:
        return 0
    count = 0
    step = gpu
    while step * machines + machine < total:
        count += 1
        step += gpus
    return count


def owned_local(row, machine, machines, gpu, gpus):
    """One owner. The machine is row % machines, then that machine's GPUs split the rest."""
    if machines < 1 or gpus < 1:
        return False
    if row % machines != machine:
        return False
    return (row // machines) % gpus == gpu


def default_weights():
    if Path("/cache/yue2_files").is_dir():
        return Path("/cache/yue2_files")
    return Path("/public/sunchoi/yue2_files")


def default_output():
    if Path("/cache").is_dir():
        return Path("/cache/yue2_lisi_240w_abc_v9")
    return Path("/public/sunchoi/yue2_lisi_240w_abc_v9")


def gpu_count():
    try:
        text = subprocess.check_output(["nvidia-smi", "-L"], text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return 1
    count = len([line for line in text.splitlines() if line.strip()])
    return max(1, count)


def cuda_env(base):
    env = dict(base)
    library = ""
    for path in ("/usr/lib/x86_64-linux-gnu/libcuda.so.1", "/usr/lib64/libcuda.so.1"):
        if Path(path).is_file():
            library = path
            break
    parts = [item for item in env.get("LD_LIBRARY_PATH", "").split(":") if item and "/compat" not in item]
    if library:
        parts.insert(0, str(Path(library).parent))
        preload = env.get("LD_PRELOAD", "")
        env["LD_PRELOAD"] = library if not preload else library + " " + preload
    env["LD_LIBRARY_PATH"] = ":".join(parts)
    return env


def safe_stem(song_id, row):
    raw = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(song_id).strip())
    raw = raw.strip("_")[:80]
    if not raw:
        raw = "row"
    return f"{row:07d}_{raw}"


def batch_dir(row):
    top = (row // 10000) * 10000
    sub = (row // 100) * 100
    return Path(f"batch_{top:05d}") / f"batch_{sub:05d}"


def output_paths(root, dataset, row, song_id):
    """abc and token follow the retrain tree. audio and prompt stay in the source index, so they are not written."""
    folder = batch_dir(row)
    stem = safe_stem(song_id, row)
    base = Path(root) / dataset
    return base / "abc" / folder / f"{stem}.abc", base / "token" / folder / f"{stem}.semantic.npy"


def machine_jsonl(root, dataset, machine):
    return Path(root) / dataset / f"machine_{machine}.jsonl"


def merged_jsonl(root, dataset):
    return Path(root) / dataset / f"{dataset}.jsonl"


def append_song(root, dataset, machine, record):
    path = machine_jsonl(root, dataset, machine)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(".lock")
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with lock_path.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def merge_jsonls(root):
    """One jsonl per dataset, from every machine_*.jsonl in that folder. Later rows replace earlier ones."""
    root = Path(root)
    written = []
    for dataset, _uri, _filename in SOURCES:
        folder = root / dataset
        by_row = {}
        for part in sorted(folder.glob("machine_*.jsonl")):
            try:
                text = part.read_text(encoding="utf-8")
            except OSError:
                continue
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    by_row[int(item["row"])] = item
                except (KeyError, TypeError, ValueError):
                    continue
        dest = merged_jsonl(root, dataset)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("w", encoding="utf-8") as handle:
            for row in sorted(by_row):
                handle.write(json.dumps(by_row[row], ensure_ascii=False) + "\n")
        written.append((dataset, len(by_row), dest))
        say(f"merged {dataset} rows={len(by_row)} {dest}")
    return written


def ready(path):
    return path.is_file() and path.stat().st_size > 0


def mounted_index(train_data, filename):
    if not train_data:
        return None
    direct = Path(train_data) / filename
    if ready(direct):
        return direct
    return None


def copy_index(uri, dest):
    """One copy per node. Other ranks on this machine wait on the lock."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if ready(dest):
        return dest
    lock_path = dest.with_name(dest.name + ".lock")
    with lock_path.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if ready(dest):
                return dest
            import moxing as mox
            partial = dest.with_name(f"{dest.name}.partial-{os.getpid()}")
            if partial.exists():
                partial.unlink()
            mox.file.copy(uri, str(partial))
            if not ready(partial):
                raise RuntimeError(f"empty index copy {uri}")
            partial.replace(dest)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return dest


def resolve_index(dataset, uri, filename, train_data, cache):
    mounted = mounted_index(train_data, filename)
    if mounted is not None:
        return mounted
    return copy_index(uri, Path(cache) / dataset / filename)


def iter_rows(path):
    import pyarrow.parquet as pq
    opened = pq.ParquetFile(path)
    row = 0
    for batch in opened.iter_batches(batch_size=4096, columns=["id", "filepath"]):
        ids = batch.column("id").to_pylist()
        paths = batch.column("filepath").to_pylist()
        for song_id, audio in zip(ids, paths):
            yield row, "" if song_id is None else str(song_id), "" if audio is None else str(audio).strip()
            row += 1


def append_line(path, line):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def copy_audio(uri, dest):
    import moxing as mox
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    mox.file.copy(uri, str(dest))
    if not ready(dest):
        raise RuntimeError(f"empty audio {uri}")
    return dest


def transcribe(sheet, audio, scratch, abc_path):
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


def encode_v9(processor, mert, head, audio, v9_path):
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    import suno12w_semantic as sem
    data, rate = sf.read(str(audio), always_2d=True, dtype="float32")
    mono = torch.from_numpy(np.ascontiguousarray(data.mean(axis=1)))
    if rate != 24000:
        mono = torchaudio.functional.resample(mono.cuda(), rate, 24000).cpu()
    features = sem.song_features(processor, mert, mono, dtype=torch.float16)
    codes = head.codes(features, dtype=torch.float16)
    if int(codes.min()) < 0 or int(codes.max()) >= 32768:
        raise RuntimeError("semantic codes are outside 0..32767")
    v9_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = v9_path.with_name(v9_path.stem + ".tmp.npy")
    np.save(tmp, codes.astype("int32"))
    tmp.replace(v9_path)


def load_models(weights):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    import torch
    from transformers import AutoModel
    import suno12w_semantic as sem
    import suno12w_v9_one as v9
    torch.set_num_threads(1)
    mert_dir = Path(weights) / "MERT-v2-FullSong"
    sheet_dir = Path(weights) / "SheetSage2"
    head_path = Path(weights) / "yue2-mothersuperior-realaudio-tokenizer-v4" / "tokenizer_head_joint_v9.safetensors"
    for path in (mert_dir, sheet_dir, head_path):
        if not path.exists():
            raise SystemExit(f"missing {path}")
    sem.MERT = str(mert_dir)
    sheet = AutoModel.from_pretrained(
        sheet_dir, trust_remote_code=True, local_files_only=True, base_model_path=str(mert_dir),
    ).eval().cuda()
    processor, mert = sem.load_mert()
    head = v9.SemanticHead()
    head.load(head_path)
    return sheet, processor, mert, head


def extract_one(ctx, dataset, row, song_id, audio_uri):
    abc_path, token_path = output_paths(ctx["output"], dataset, row, song_id)
    rel_abc = abc_path.relative_to(ctx["output"]).as_posix()
    rel_token = token_path.relative_to(ctx["output"]).as_posix()
    if ready(abc_path) and ready(token_path):
        return "skip", rel_abc, rel_token, 0.0, 0.0
    if not audio_uri.startswith("s3://"):
        raise RuntimeError(f"filepath is not s3: {audio_uri[:180]}")
    suffix = Path(audio_uri.split("?", 1)[0]).suffix.lower() or ".audio"
    local_audio = ctx["scratch"] / f"audio{suffix}"
    score_dir = ctx["scratch"] / "score"
    try:
        copy_audio(audio_uri, local_audio)
        abc_s = v9_s = 0.0
        if not ready(abc_path):
            tick = time.perf_counter()
            transcribe(ctx["sheet"], local_audio, score_dir, abc_path)
            abc_s = time.perf_counter() - tick
        if not ready(token_path):
            tick = time.perf_counter()
            encode_v9(ctx["processor"], ctx["mert"], ctx["head"], local_audio, token_path)
            v9_s = time.perf_counter() - tick
    finally:
        if local_audio.exists():
            local_audio.unlink()
        shutil.rmtree(score_dir, ignore_errors=True)
    if not (ready(abc_path) and ready(token_path)):
        raise RuntimeError("outputs missing after extract")
    return "done", rel_abc, rel_token, abc_s, v9_s


def takes_row(row, rank, world, machine, machines, gpu, gpus):
    if os.environ.get("YUE2_SPLIT") == "machine":
        return owned_local(row, machine, machines, gpu, gpus)
    return owned(row, rank, world)


def write_gpu_progress(output, gpu, done, skip, fail, started, total):
    folder = Path(output) / "worker_progress"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {
        "gpu": gpu,
        "done": done,
        "skip": skip,
        "fail": fail,
        "total": total,
        "seconds": round(time.perf_counter() - started, 1),
    }
    path = folder / f"gpu{gpu}-{os.getpid()}.json"
    started = time.time()
    if path.is_file():
        try:
            started = float(json.loads(path.read_text(encoding="utf-8")).get("started") or started)
        except (OSError, TypeError, ValueError):
            pass
    payload["started"] = started
    path.write_text(json.dumps(payload), encoding="utf-8")


def worker():
    rank = int(os.environ.get("YUE2_DIST_RANK", "0"))
    world = int(os.environ.get("YUE2_WORLD", "1"))
    machine = int(os.environ.get("YUE2_MACHINE", "0"))
    machines = int(os.environ.get("YUE2_MACHINES", "1"))
    gpu = int(os.environ.get("YUE2_LOCAL_GPU", "0"))
    gpus = int(os.environ.get("YUE2_LOCAL_GPUS", "1"))
    if world < 1:
        raise SystemExit("YUE2_WORLD must be >= 1")
    weights = os.environ.get("YUE2_WEIGHTS", "").strip() or str(default_weights())
    output = os.environ.get("YUE2_OUTPUT", "").strip() or str(default_output())
    train_data = os.environ.get("YUE2_TRAIN_DATA", "").strip()
    cache = os.environ.get("YUE2_INDEX_CACHE", "/tmp/yue2_lisi_indexes")
    share = owned_count(machine, machines, gpu, gpus)
    say(f"worker rank={rank} world={world} machine={machine}/{machines} gpu={gpu}/{gpus} share={share} output={output}")
    write_gpu_progress(output, gpu, 0, 0, 0, time.perf_counter(), share)
    sheet, processor, mert, head = load_models(weights)
    ctx = {
        "output": Path(output),
        "scratch": Path(f"/tmp/yue2_lisi_audio/rank{rank:04d}"),
        "sheet": sheet,
        "processor": processor,
        "mert": mert,
        "head": head,
    }
    ctx["scratch"].mkdir(parents=True, exist_ok=True)
    progress = Path(output) / "progress" / f"rank{rank:04d}.tsv"
    done = skip = fail = 0
    started = time.perf_counter()
    for dataset, uri, filename in SOURCES:
        index = resolve_index(dataset, uri, filename, train_data, cache)
        say(f"index {dataset} {index}")
        for row, song_id, audio_uri in iter_rows(index):
            if not takes_row(row, rank, world, machine, machines, gpu, gpus):
                continue
            began = time.perf_counter()
            try:
                status, rel_abc, rel_token, abc_s, v9_s = extract_one(ctx, dataset, row, song_id, audio_uri)
            except Exception as exc:
                fail += 1
                message = " ".join(f"{type(exc).__name__}: {exc}".split())[:240]
                append_line(progress, f"{dataset}\t{row}\t{song_id}\t{audio_uri}\t\t\tfail\t{message}\n")
                write_gpu_progress(output, gpu, done, skip, fail, started, share)
                say(f"rank={rank} fail dataset={dataset} row={row} id={song_id} {message}")
                continue
            if status == "skip":
                skip += 1
            else:
                done += 1
            append_line(
                progress,
                f"{dataset}\t{row}\t{song_id}\t{audio_uri}\t{rel_abc}\t{rel_token}\t{status}\n",
            )
            append_song(output, dataset, machine, {
                "row": row,
                "id": song_id,
                "filepath": audio_uri,
                "abc": rel_abc,
                "token": rel_token,
            })
            write_gpu_progress(output, gpu, done, skip, fail, started, share)
            say(
                f"rank={rank} {status} dataset={dataset} done={done} skip={skip} fail={fail} "
                f"abc_s={abc_s:.1f} v9_s={v9_s:.1f} song_s={time.perf_counter() - began:.1f} "
                f"elapsed_s={time.perf_counter() - started:.0f} id={song_id}"
            )
            if os.environ.get("YUE2_RECYCLE") == "1" and done > 0 and done % RECYCLE_EVERY == 0:
                say(f"recycle rank={rank} done={done}")
                raise SystemExit(RECYCLE_CODE)
    say(f"worker_done rank={rank} done={done} skip={skip} fail={fail}")


def start_worker(gpu, gpus, machine, machines, weights, output):
    env = cuda_env(os.environ)
    env["CUDA_VISIBLE_DEVICES"] = str(gpu)
    env["PYTHONUNBUFFERED"] = "1"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["YUE2_SPLIT"] = "machine"
    env["YUE2_RECYCLE"] = "1"
    env["YUE2_MACHINE"] = str(machine)
    env["YUE2_MACHINES"] = str(machines)
    env["YUE2_LOCAL_GPU"] = str(gpu)
    env["YUE2_LOCAL_GPUS"] = str(gpus)
    env["YUE2_DIST_RANK"] = str(machine * gpus + gpu)
    env["YUE2_WORLD"] = str(machines * gpus)
    env["YUE2_WEIGHTS"] = str(weights)
    env["YUE2_OUTPUT"] = str(output)
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "worker"],
        cwd=str(ROOT), env=env,
    )


def supervise(machine, machines, gpus, weights, output):
    running = {gpu: start_worker(gpu, gpus, machine, machines, weights, output) for gpu in range(gpus)}
    crashes = {gpu: 0 for gpu in range(gpus)}
    stopping = []
    gave_up = []

    def stop(_signum, _frame):
        stopping.append(True)
        for child in running.values():
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    while running and not stopping:
        time.sleep(3)
        for gpu, child in list(running.items()):
            code = child.poll()
            if code is None:
                continue
            if code in (0, RECYCLE_CODE):
                crashes[gpu] = 0
                if code == 0:
                    say(f"gpu_done gpu={gpu}")
                    del running[gpu]
                    continue
                say(f"recycle_restart gpu={gpu}")
                running[gpu] = start_worker(gpu, gpus, machine, machines, weights, output)
                continue
            crashes[gpu] += 1
            say(f"worker_exit gpu={gpu} code={code} crashes={crashes[gpu]}")
            if crashes[gpu] > 5:
                gave_up.append(gpu)
                del running[gpu]
                continue
            time.sleep(5)
            running[gpu] = start_worker(gpu, gpus, machine, machines, weights, output)
    if stopping:
        for child in running.values():
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
        raise SystemExit(1)
    merge_jsonls(output)
    if gave_up:
        say(f"machine_incomplete machine={machine} gpus={gave_up}")
        raise SystemExit(1)
    say(f"machine_done machine={machine}/{machines} gpus={gpus}")


def launch(machine, machines, gpus):
    if not 0 <= machine < machines:
        raise SystemExit(f"machine {machine} is outside 0..{machines - 1}")
    weights = os.environ.get("YUE2_WEIGHTS", "").strip() or str(default_weights())
    output = os.environ.get("YUE2_OUTPUT", "").strip() or str(default_output())
    Path(output).mkdir(parents=True, exist_ok=True)
    detected = gpu_count()
    use = gpus or min(WORKERS_PER_MACHINE, detected)
    say(f"extract_start machine={machine}/{machines} gpus={use} detected={detected} weights={weights} output={output}")
    say("order canonical_94w suno_134w suno_10w")
    supervise(machine, machines, use, weights, output)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "sources":
        for dataset, uri, filename in SOURCES:
            print(f"{dataset}\t{filename}\t{uri}")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "worker":
        worker()
        return
    if len(sys.argv) > 1 and sys.argv[1] == "merge":
        root = os.environ.get("YUE2_OUTPUT", "").strip() or str(default_output())
        merge_jsonls(root)
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", type=int, default=0)
    parser.add_argument("--machines", type=int, default=6)
    parser.add_argument("--gpus", type=int, default=0)
    args = parser.parse_args()
    launch(args.machine, args.machines, args.gpus)


if __name__ == "__main__":
    main()
