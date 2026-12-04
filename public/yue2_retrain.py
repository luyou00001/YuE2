"""Generate 10,000 YuE2 songs on one V100 server.

Five servers cover 50,000 track-0 Suno prompts. 34456 is not one of them.
Each GPU keeps one resident pipeline and a 30 GiB budget so a 32GB card is
filled by that one process. While generating, nothing touches OBS: finished
songs only go to /cache/yue2_retrain (audio/prompt/abc/token/latent/meta, all
under batch_XXXXX/batch_YYYYY). When the machine's workers have exited, one
upload pass copies the whole machine tree to OBS. The pass is resumable
(/cache/yue2_retrain/uploaded.txt), so a retry only sends what is missing.

Other modes: --upload-only (upload what is in /cache, no generation) and
--clean-obs [--yes] (list or delete files that sit directly under
yue2_retrain/<kind>/ instead of inside a batch folder; dry run by default).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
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
LEDGER = OUT / "uploaded.txt"
WORKER_PROGRESS = OUT / "worker_progress"
UPLOAD_THREADS = int(os.environ.get("YUE2_UPLOAD_THREADS", "8"))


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
    if len({row["song_id"] for row in chosen}) != TOTAL:
        raise SystemExit("the chosen prompts repeat a song_id")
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
    for legacy in (OUT / "songs", OUT / "done", OUT / "work", WORKER_PROGRESS):
        if legacy.exists():
            shutil.rmtree(legacy)
    for stale in (FAILURES, LEDGER):
        if stale.exists():
            stale.unlink()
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


def check_rel(rel):
    parts = Path(rel).parts
    if len(parts) != 2 or not re.fullmatch(r"batch_\d{5}", parts[0]) or not re.fullmatch(r"batch_\d{5}", parts[1]):
        raise ValueError(f"song folder must be batch_XXXXX/batch_YYYYY, got {rel}")


def placed_files(ident, rel):
    check_rel(rel)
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


def machine_songs(machine):
    """Songs this machine finished: (id, folder) from the .ok markers."""
    top = OUT / "audio" / f"batch_{machine * PER_MACHINE:05d}"
    found = []
    if top.is_dir():
        for marker in sorted(top.rglob("*.ok")):
            found.append((marker.stem, marker.parent.relative_to(OUT / "audio")))
    return found


def read_ledger():
    if not LEDGER.is_file():
        return set()
    return {line.strip() for line in LEDGER.read_text(encoding="utf-8").splitlines() if line.strip()}


def write_ledger(done):
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text("".join(f"{ident}\n" for ident in sorted(done)), encoding="utf-8")
    tmp.replace(LEDGER)


def upload_song(mox, ident, rel):
    """One song, meta last: result.json on OBS means every other file is there."""
    files = [(path, uri) for path, uri in placed_files(ident, rel).items()
             if path.is_file() and path.stat().st_size > 0]
    if not any(path.suffix in (".mp3", ".flac") for path, _uri in files):
        raise RuntimeError("no local audio")
    for path, uri in files:
        for attempt in range(3):
            try:
                mox.file.copy(str(path), uri)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5 * 3 ** attempt)


def upload_machine(machine):
    """Send everything this machine generated to OBS in one pass. Returns the failure count."""
    import moxing as mox
    from concurrent.futures import ThreadPoolExecutor, as_completed
    songs = machine_songs(machine)
    rel_of = dict(songs)
    done = read_ledger()
    todo = [(ident, rel) for ident, rel in songs if ident not in done]
    step(f"upload_start machine={machine} songs={len(songs)} already={len(songs) - len(todo)} "
         f"todo={len(todo)} threads={UPLOAD_THREADS}")
    failed = 0
    sent = 0
    started = time.time()
    if todo:
        with LEDGER.open("a", encoding="utf-8") as ledger, ThreadPoolExecutor(UPLOAD_THREADS) as pool:
            futures = {pool.submit(upload_song, mox, ident, rel): ident for ident, rel in todo}
            for future in as_completed(futures):
                ident = futures[future]
                try:
                    future.result()
                except Exception as exc:
                    failed += 1
                    step(f"upload_fail song={ident} error={type(exc).__name__}: {' '.join(str(exc).split())[:200]}")
                    continue
                ledger.write(ident + "\n")
                ledger.flush()
                done.add(ident)
                sent += 1
                if sent % 100 == 0:
                    step(f"upload_progress sent={sent}/{len(todo)} fail={failed} seconds={int(time.time() - started)}")
    uploaded = [ident for ident, _rel in songs if ident in done]
    sample = uploaded[::max(1, len(uploaded) // 20)][:20]
    missing = []
    for ident in sample:
        uri = f"{OBS_ROOT}/audio/{rel_of[ident].as_posix()}/{ident}"
        if not (obs_exists(mox, uri + ".mp3") or obs_exists(mox, uri + ".flac")):
            missing.append(ident)
    if sample:
        step(f"upload_verify ok={len(sample) - len(missing)}/{len(sample)}")
    if missing:
        done.difference_update(missing)
        write_ledger(done)
        failed += len(missing)
        step("upload_verify_failed songs=" + ",".join(missing))
    step(f"upload_done machine={machine} sent={sent} fail={failed} seconds={int(time.time() - started)}")
    return failed


def clean_obs_legacy(delete):
    """Files directly under yue2_retrain/<kind>/ come from the first flat layout (12-03 before 18:02).
    Only those are deleted. Anything else directly under yue2_retrain/ is listed and kept."""
    import moxing as mox
    from suno12w_v9_one import entry_name
    stray, odd = [], []
    for item in mox.file.list_directory(OBS_ROOT):
        name = entry_name(item)
        uri = f"{OBS_ROOT}/{name}"
        if not mox.file.is_directory(uri):
            odd.append(uri)
            continue
        if name not in KINDS:
            odd.append(uri + "/")
            continue
        for child in mox.file.list_directory(uri):
            child_name = entry_name(child)
            child_uri = f"{uri}/{child_name}"
            if mox.file.is_directory(child_uri):
                if not re.fullmatch(r"batch_\d{5}", child_name):
                    odd.append(child_uri + "/")
            else:
                stray.append(child_uri)
    step(f"clean_obs stray_files={len(stray)} other_entries={len(odd)}")
    for uri in odd:
        step(f"clean_obs other_entry (kept, not touched) {uri}")
    for uri in stray:
        step(f"clean_obs {'delete' if delete else 'would_delete'} {uri}")
        if delete:
            mox.file.remove(uri)
    if not delete and stray:
        step("clean_obs dry run only. Add --yes to delete the files listed above.")
    return len(stray)


def write_worker_progress(worker, workers, done, failed, total):
    """One small file per GPU worker. The panel reads these for the per-GPU bars."""
    WORKER_PROGRESS.mkdir(parents=True, exist_ok=True)
    path = WORKER_PROGRESS / f"w{worker}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"worker": worker, "workers": workers, "done": done, "failed": failed,
                               "total": total, "time": time.time()}), encoding="utf-8")
    tmp.replace(path)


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
    write_worker_progress(worker, workers, 0, 0, len(assigned))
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
            if done % 25 == 0:
                write_worker_progress(worker, workers, done, failed, len(assigned))
            continue
        write_worker_progress(worker, workers, done, failed, len(assigned))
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
            if not any((OUT / "audio" / rel / f"{ident}.{ext}").is_file() for ext in ("mp3", "flac")):
                raise RuntimeError("pipeline saved no audio")
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok\n", encoding="utf-8")
            done += 1
            step(f"done={done} fail={failed} song={ident} dir={rel.as_posix()} seconds={result.timing.get('e2e_seconds')}")
            write_worker_progress(worker, workers, done, failed, len(assigned))
        except Exception as exc:
            failed += 1
            record_failure(ident, f"{type(exc).__name__}: {exc}")
            step(f"fail song={ident} error={type(exc).__name__}")
            write_worker_progress(worker, workers, done, failed, len(assigned))
    step(f"worker_done worker={worker} done={done} failed={failed}")
    write_worker_progress(worker, workers, done, failed, len(assigned))
    return failed


def shard_note(machine, machines):
    """First, last and a hash of this machine's 10,000 ids. Equal hashes on every
    machine's copy of the list prove the five shards were cut from the same ordering."""
    rows = shard_rows(machine, machines)
    ids = [song_id(row) for row in rows]
    digest = hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()[:16]
    return f"prompts={len(ids)} first={ids[0]} last={ids[-1]} sha256={digest}"


def launch(machine, machines, gpus, fresh=False):
    if not 0 <= machine < machines:
        raise SystemExit(f"machine {machine} is outside 0..{machines - 1}")
    OUT.mkdir(parents=True, exist_ok=True)
    batch_name = f"batch_{machine * PER_MACHINE:05d}"
    if fresh:
        clear_machine(machine)
    head = f"{machine}/{machines} {batch_name}\n"
    (OUT / "shard.txt").write_text(head, encoding="utf-8")
    write_shard(machine, machines)
    note = shard_note(machine, machines)
    (OUT / "shard.txt").write_text(head + note + "\n", encoding="utf-8")
    step(f"shard {note}")
    codes = []
    if len(machine_songs(machine)) >= PER_MACHINE:
        step(f"generation_already_complete machine={machine}")
    else:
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
    upload_failed = upload_machine(machine)
    if any(code != 0 for code in codes) or upload_failed:
        step(f"retrain_incomplete machine={machine} upload_failed={upload_failed}")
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
    parser.add_argument("--upload-only", action="store_true")
    parser.add_argument("--clean-obs", action="store_true")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    if args.clean_obs:
        clean_obs_legacy(args.yes)
        return
    if args.upload_only:
        raise SystemExit(1 if upload_machine(args.machine) else 0)
    gpus = args.gpus or min(8, gpu_count())
    if args.worker >= 0:
        generate_shard(args.worker, args.workers or gpus, args.machine, args.machines)
        return
    launch(args.machine, args.machines, gpus, fresh=args.fresh)


if __name__ == "__main__":
    main()
