"""Generate 10,000 YuE2 songs on one V100 server.

Five servers cover 50,000 track-0 Suno prompts. 34456 is not one of them.
Each GPU keeps one resident pipeline and a 30 GiB budget so a 32GB card is
filled by that one process. Finished songs stay in /cache/yue2_retrain and are
copied to separate OBS folders.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

from suno12w_sheetsage import cuda_env, gpu_count
from suno12w_v9_one import lyrics_from_sections, style_text

OUT = Path("/cache/yue2_retrain")
FAILURES = OUT / "failures.tsv"
MODEL = "/cache/yue2_files/YuE2-3B"
VAE = "/cache/yue2_files/YuE2-Vae"
OBS_ROOT = "s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain"
TOTAL = 50000
PER_MACHINE = 10000
KINDS = ("audio", "prompt", "abc", "token", "latent", "meta")


def step(text):
    print(text, flush=True)


def lyric_chars(sections):
    return sum(len(str(sec.get("text") or "").strip()) for sec in sections or [])


def usable_jsonl():
    """One locked reader. A half-written copy starts with a binary byte and breaks UTF-8."""
    from suno12w_v9_one import INDEX_DIR, LOCAL_TREE, OBS, obs_copy
    OUT.mkdir(parents=True, exist_ok=True)
    candidates = [INDEX_DIR / "suno_12w.jsonl", LOCAL_TREE / "suno_12w.jsonl"]
    with (OUT / "jsonl.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        for path in candidates:
            if path.is_file() and path.stat().st_size > 0 and path.read_bytes()[:1] == b"{":
                return path
        target = candidates[0]
        if target.exists():
            target.unlink()
        step("jsonl_recopy")
        obs_copy(f"{OBS}/suno_12w.jsonl", target)
        if target.read_bytes()[:1] != b"{":
            raise SystemExit(f"jsonl is not text after copy: {target}")
        return target


def choose_rows():
    buckets = defaultdict(list)
    with usable_jsonl().open(encoding="utf-8") as handle:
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


def prompt_path(machine):
    return OUT / f"prompts_{machine}.jsonl"


def write_shard(machine, machines):
    path = prompt_path(machine)
    if path.is_file() and sum(1 for line in path.open(encoding="utf-8") if line.strip()) == PER_MACHINE:
        return path
    rows = choose_rows()
    start = machine * PER_MACHINE
    stop = start + PER_MACHINE
    if machines * PER_MACHINE != TOTAL or stop > len(rows):
        raise SystemExit(f"bad shard {machine}/{machines}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for row in rows[start:stop]:
            handle.write(json.dumps({
                "song_id": row["song_id"],
                "style": row["style"],
                "sections": row["sections"],
            }, ensure_ascii=False) + "\n")
    tmp.replace(path)
    return path


def shard_rows(machine, machines):
    path = prompt_path(machine)
    if not path.is_file():
        write_shard(machine, machines)
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    if len(rows) != PER_MACHINE:
        raise SystemExit(f"shard {path} has {len(rows)} rows")
    return rows


def song_id(row):
    return f"{row['song_id']}_0"


def batch_rel(global_index):
    top = (global_index // 10000) * 10000
    sub = (global_index // 100) * 100
    return Path(f"batch_{top:05d}") / f"batch_{sub:05d}"


def clear_machine(machine):
    import shutil
    batch_name = f"batch_{machine * PER_MACHINE:05d}"
    for kind in KINDS:
        folder = OUT / kind / batch_name
        if folder.exists():
            shutil.rmtree(folder)
    for legacy in (OUT / "songs", OUT / "done", OUT / "work"):
        if legacy.exists():
            shutil.rmtree(legacy)
    if FAILURES.exists():
        FAILURES.unlink()
    prompt = prompt_path(machine)
    if prompt.exists():
        prompt.unlink()
    step(f"cleared machine={machine} batch={batch_name}")


def seed_for(ident):
    digest = hashlib.sha256(ident.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little") % (2**31)


def obs_exists(mox, uri):
    for name in ("exists", "file_exists"):
        probe = getattr(mox.file, name, None)
        if probe is None:
            continue
        try:
            return bool(probe(uri))
        except Exception:
            return False
    return False


def placed_files(ident, rel):
    return {
        OUT / "audio" / rel / f"{ident}.mp3": f"{OBS_ROOT}/audio/{rel.as_posix()}/{ident}.mp3",
        OUT / "audio" / rel / f"{ident}.flac": f"{OBS_ROOT}/audio/{rel.as_posix()}/{ident}.flac",
        OUT / "prompt" / rel / f"{ident}.json": f"{OBS_ROOT}/prompt/{rel.as_posix()}/{ident}.json",
        OUT / "abc" / rel / f"{ident}.abc": f"{OBS_ROOT}/abc/{rel.as_posix()}/{ident}.abc",
        OUT / "token" / rel / f"{ident}.semantic.npy": f"{OBS_ROOT}/token/{rel.as_posix()}/{ident}.semantic.npy",
        OUT / "token" / rel / f"{ident}.abc_tokens.npy": f"{OBS_ROOT}/token/{rel.as_posix()}/{ident}.abc_tokens.npy",
        OUT / "token" / rel / f"{ident}.prefix.npy": f"{OBS_ROOT}/token/{rel.as_posix()}/{ident}.prefix.npy",
        OUT / "latent" / rel / f"{ident}.npy": f"{OBS_ROOT}/latent/{rel.as_posix()}/{ident}.npy",
        OUT / "meta" / rel / f"{ident}.result.json": f"{OBS_ROOT}/meta/{rel.as_posix()}/{ident}.result.json",
    }


def distribute(work, ident, rel):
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
        source = work / name
        if source.is_file() and source.stat().st_size > 0:
            dest.parent.mkdir(parents=True, exist_ok=True)
            source.replace(dest)


def upload_placed(ident, rel):
    import moxing as mox
    for path, uri in placed_files(ident, rel).items():
        if path.is_file() and path.stat().st_size > 0:
            mox.file.copy(str(path), uri)
    return obs_exists(mox, f"{OBS_ROOT}/audio/{rel.as_posix()}/{ident}.mp3") or obs_exists(
        mox, f"{OBS_ROOT}/audio/{rel.as_posix()}/{ident}.flac")


def record_failure(ident, message):
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    text = " ".join(str(message).split())[:300]
    with FAILURES.open("a", encoding="utf-8") as handle:
        handle.write(f"{ident}\t{text}\n")


def generate_shard(worker, workers, machine, machines):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from yue2.pipeline import YuE2Pipeline

    rows = shard_rows(machine, machines)
    assigned = [(index, row) for index, row in enumerate(rows) if index % workers == worker]
    step(f"worker_start worker={worker} songs={len(assigned)} machine={machine}")
    pipe = YuE2Pipeline.from_pretrained(
        MODEL, vae=VAE, local_files_only=True, device="cuda",
        memory_budget_gib=30, backend="torch-eager", progress=False)
    done = 0
    failed = 0
    for local_index, row in assigned:
        ident = song_id(row)
        rel = batch_rel(machine * PER_MACHINE + local_index)
        marker = OUT / "audio" / rel / f"{ident}.ok"
        if marker.is_file():
            done += 1
            continue
        folder = OUT / "work" / ident
        try:
            import shutil
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir(parents=True, exist_ok=True)
            result = pipe(
                id=ident,
                style=style_text(row["song_id"], row["style"]),
                lyrics=lyrics_from_sections(row["sections"]),
                cot="full",
                seed=seed_for(ident),
            )
            result.save_artifacts(folder)
            distribute(folder, ident, rel)
            shutil.rmtree(folder, ignore_errors=True)
            if not upload_placed(ident, rel):
                raise RuntimeError("upload did not leave an audio object")
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok\n", encoding="utf-8")
            done += 1
            step(f"done={done} fail={failed} song={ident} dir={rel.as_posix()} seconds={result.timing.get('e2e_seconds')}")
        except Exception as exc:
            failed += 1
            record_failure(ident, f"{type(exc).__name__}: {exc}")
            step(f"fail song={ident} error={type(exc).__name__}")
    step(f"worker_done worker={worker} done={done} failed={failed}")
    return failed


def launch(machine, machines, gpus, fresh=False):
    if not 0 <= machine < machines:
        raise SystemExit(f"machine {machine} is outside 0..{machines - 1}")
    OUT.mkdir(parents=True, exist_ok=True)
    batch_name = f"batch_{machine * PER_MACHINE:05d}"
    if fresh:
        clear_machine(machine)
    (OUT / "shard.txt").write_text(f"{machine}/{machines} {batch_name}\n", encoding="utf-8")
    write_shard(machine, machines)
    step(f"retrain_start gpus={gpus} machine={machine} machines={machines}")
    processes = []
    for worker in range(gpus):
        env = cuda_env(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["CUDA_VISIBLE_DEVICES"] = str(worker)
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()),
             "--worker", str(worker), "--workers", str(gpus),
             "--machine", str(machine), "--machines", str(machines)],
            cwd=ROOT, env=env))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        step(f"retrain_failed exits={codes}")
        raise SystemExit(1)
    step(f"retrain_done machine={machine}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=int, default=-1)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--machine", type=int, default=0)
    parser.add_argument("--machines", type=int, default=5)
    parser.add_argument("--gpus", type=int, default=0)
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    gpus = args.gpus or min(8, gpu_count())
    if args.worker >= 0:
        generate_shard(args.worker, args.workers or gpus, args.machine, args.machines)
        return
    launch(args.machine, args.machines, gpus, fresh=args.fresh)


if __name__ == "__main__":
    main()
