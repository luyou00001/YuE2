"""Generate the 50,000 YuE2 songs on six V100 servers, 8 GPU workers each (48 workers).

Every server computes the same plan: the 50,000 track-0 Suno prompts in a fixed order, minus the
songs listed in public/retrain_done_ids.txt (already finished), dealt out round-robin to the 48
workers. Worker g = machine * 8 + gpu gets plan/w<g>.jsonl. A restart keeps everything already
under /cache/yue2_retrain and only generates what has no .ok marker yet.

Each GPU keeps one resident pipeline and a 30 GiB budget. To stop host memory from creeping up,
a worker exits after YUE2_RECYCLE_SONGS songs (default 6), or earlier when its RSS or the
machine's free memory crosses a limit, and the launcher starts a fresh process for that GPU.

While generating, nothing touches OBS: finished songs only go to
/cache/yue2_retrain/<kind>/batch_XXXXX/batch_YYYYY/<file> (kind is audio, prompt, abc, token,
latent or meta; XXXXX is the song's position in the 50,000 list rounded down to 10,000, YYYYY
to 100). OBS uses the same relative path under yue2_retrain/, and so does the H200 tree.
When all of the machine's workers have finished, one upload pass copies the machine tree to OBS.
The pass is resumable (/cache/yue2_retrain/uploaded.txt). --fresh deletes every old output
under /cache/yue2_retrain first; the panel never passes it.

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
import signal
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
BLOCK = 10000
MACHINES = 6
WORKERS_PER_MACHINE = 8
PLAN = OUT / "plan"
DONE_FILE = ROOT / "public" / "retrain_done_ids.txt"
RECYCLE_CODE = 75
CRASH_CODE = 76
RECYCLE_SONGS = int(os.environ.get("YUE2_RECYCLE_SONGS", "6"))
RSS_LIMIT_GB = float(os.environ.get("YUE2_RSS_LIMIT_GB", "40"))
AVAIL_LIMIT_GB = float(os.environ.get("YUE2_AVAIL_LIMIT_GB", "60"))
MAX_CRASHES = 3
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


def song_id(row):
    return f"{row['song_id']}_0"


def batch_rel(global_index):
    top = (global_index // BLOCK) * BLOCK
    sub = (global_index // 100) * 100
    return Path(f"batch_{top:05d}") / f"batch_{sub:05d}"


def old_outputs():
    """Everything this tool ever wrote under /cache/yue2_retrain, including a top-level
    batch_* tree from the short-lived batch-first layout. jsonl.lock, logs and any other
    file are not in the list."""
    folders = [OUT / name for name in KINDS]
    folders += [OUT / "songs", OUT / "done", OUT / "work", WORKER_PROGRESS, PLAN]
    if OUT.is_dir():
        folders += sorted(path for path in OUT.glob("batch_*") if path.is_dir())
    files = [FAILURES, LEDGER, OUT / "shard.txt", OUT / "uploaded.tmp"]
    files += sorted(OUT.glob("prompts_*")) if OUT.is_dir() else []
    return folders, files


def clear_machine(machine):
    """A fresh run deletes all old output on this machine, not only its own batch."""
    import shutil
    folders, files = old_outputs()
    for folder in folders:
        if folder.exists():
            step(f"clear {folder}")
            shutil.rmtree(folder)
    for stale in files:
        if stale.exists():
            stale.unlink()
    step(f"cleared machine={machine}")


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


def song_files(ident):
    """(file name in the pipeline's work folder, kind, final file name) for one song.
    result.json is last so that meta/<id>.result.json on OBS means the song is complete."""
    return (
        ("audio.mp3", "audio", f"{ident}.mp3"),
        ("audio.flac", "audio", f"{ident}.flac"),
        ("request.json", "prompt", f"{ident}.json"),
        ("score.abc", "abc", f"{ident}.abc"),
        ("semantic.npy", "token", f"{ident}.semantic.npy"),
        ("abc_tokens.npy", "token", f"{ident}.abc_tokens.npy"),
        ("prefix.npy", "token", f"{ident}.prefix.npy"),
        ("latent.npy", "latent", f"{ident}.npy"),
        ("result.json", "meta", f"{ident}.result.json"),
    )


def local_file(rel, kind, name):
    return OUT / kind / rel / name


def obs_file(rel, kind, name):
    return f"{OBS_ROOT}/{kind}/{Path(rel).as_posix()}/{name}"


def placed_files(ident, rel):
    """Local path -> OBS uri. The two sides share the same relative path."""
    check_rel(rel)
    return {local_file(rel, kind, name): obs_file(rel, kind, name) for _work, kind, name in song_files(ident)}


def distribute(work, ident, rel):
    for work_name, kind, name in song_files(ident):
        source = work / work_name
        if source.is_file() and source.stat().st_size > 0:
            dest = local_file(rel, kind, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            source.replace(dest)


def machine_songs():
    """Songs this machine finished, whatever batch folder they sit in: (id, folder) from the .ok markers."""
    top = OUT / "audio"
    found = []
    if top.is_dir():
        for marker in sorted(top.rglob("*.ok")):
            found.append((marker.stem, marker.parent.relative_to(top)))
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
    songs = machine_songs()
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
        if not any(obs_exists(mox, obs_file(rel_of[ident], "audio", f"{ident}.{ext}")) for ext in ("mp3", "flac")):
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


def read_meminfo_gb(key):
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith(key + ":"):
                return int(line.split()[1]) / 1048576
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def mem_available_gb():
    return read_meminfo_gb("MemAvailable")


def rss_gb():
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1048576
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def trim_memory():
    """Give freed heap back to the OS. Python and glibc keep freed pages otherwise."""
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def recycle_reason(life, rss, rss_limit, avail):
    """Why this worker should hand its GPU to a fresh process, or "" to carry on."""
    if life >= RECYCLE_SONGS:
        return f"songs={life}"
    if rss > rss_limit:
        return f"rss={rss:.1f}GB>limit={rss_limit:.1f}GB"
    if avail < AVAIL_LIMIT_GB and rss > 15:
        return f"avail={avail:.0f}GB<{AVAIL_LIMIT_GB:.0f}GB rss={rss:.1f}GB"
    return ""


def write_worker_progress(worker, workers, done, failed, total, rss=None, lives=None):
    """One small file per GPU worker. The panel reads these for the per-GPU bars."""
    WORKER_PROGRESS.mkdir(parents=True, exist_ok=True)
    path = WORKER_PROGRESS / f"w{worker}.json"
    tmp = path.with_suffix(".tmp")
    payload = {"worker": worker, "workers": workers, "done": done, "failed": failed, "total": total, "time": time.time()}
    if rss is not None:
        payload["rss_gb"] = round(rss, 1)
    if lives is not None:
        payload["lives"] = lives
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)


def record_failure(ident, message):
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    text = " ".join(str(message).split())[:300]
    with FAILURES.open("a", encoding="utf-8") as handle:
        handle.write(f"{ident}\t{text}\n")


def failure_counts():
    counts = defaultdict(int)
    if FAILURES.is_file():
        for line in FAILURES.read_text(encoding="utf-8", errors="replace").splitlines():
            if "\t" in line:
                counts[line.split("\t", 1)[0]] += 1
    return counts


def frozen_done():
    """Song ids finished before the six-machine plan (public/retrain_done_ids.txt)."""
    ids = set()
    if DONE_FILE.is_file():
        for line in DONE_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                ids.add(line)
    return ids


def make_plan(rows, done, machines):
    """Deal the songs nobody has made to machines * 8 workers, round-robin in list order.
    Returns (buckets, remaining_ids); buckets[g] is a list of (list position, row)."""
    workers = machines * WORKERS_PER_MACHINE
    buckets = [[] for _ in range(workers)]
    remaining = []
    for index, row in enumerate(rows):
        ident = song_id(row)
        if ident in done:
            continue
        buckets[len(remaining) % workers].append((index, row))
        remaining.append(ident)
    return buckets, remaining


def write_plan(machine, machines):
    """Compute the plan, write this machine's worker files, and return a one-line summary."""
    rows = choose_rows()
    done = frozen_done()
    unknown = sorted(done - {song_id(row) for row in rows})
    if unknown:
        step(f"plan_warning done ids not in the 50,000 list: {len(unknown)} first={unknown[0]}")
    buckets, remaining = make_plan(rows, done, machines)
    digest = hashlib.sha256("\n".join(remaining).encode("utf-8")).hexdigest()[:16]
    PLAN.mkdir(parents=True, exist_ok=True)
    for stale in PLAN.glob("w*.jsonl"):
        stale.unlink()
    mine = range(machine * WORKERS_PER_MACHINE, (machine + 1) * WORKERS_PER_MACHINE)
    mine_total = 0
    for worker in mine:
        path = PLAN / f"w{worker}.jsonl"
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            for index, row in buckets[worker]:
                handle.write(json.dumps({"index": index, "song_id": row["song_id"], "style": row["style"],
                                         "sections": row["sections"]}, ensure_ascii=False) + "\n")
        tmp.replace(path)
        mine_total += len(buckets[worker])
    kept = sum(1 for ident, _rel in machine_songs() if ident in done)
    sizes = [len(bucket) for bucket in buckets]
    return (f"remaining={len(remaining)} mine={mine_total} kept={kept} per_worker={min(sizes)}-{max(sizes)} "
            f"workers={len(buckets)} sha256={digest}")


def plan_rows(global_worker):
    path = PLAN / f"w{global_worker}.jsonl"
    if not path.is_file():
        raise SystemExit(f"no plan file {path}; start the machine through the launcher")
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def song_marker(row):
    return local_file(batch_rel(row["index"]), "audio", f"{song_id(row)}.ok")


def generate_shard(worker, workers, machine, machines):
    """One GPU worker. Returns 0 when its list is done, RECYCLE_CODE to be restarted, CRASH_CODE on a bad GPU."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    global_worker = machine * workers + worker
    rows = plan_rows(global_worker)
    failed_before = failure_counts()
    todo = [row for row in rows if not song_marker(row).is_file()]
    skipped = [row for row in todo if failed_before.get(song_id(row), 0) >= 2]
    todo = [row for row in todo if failed_before.get(song_id(row), 0) < 2]
    done = len(rows) - len(todo) - len(skipped)
    failed = 0
    step(f"worker_start worker={worker} songs={len(rows)} todo={len(todo)} machine={machine}")
    if skipped:
        step(f"worker_skip worker={worker} failed_twice={len(skipped)} (clear failures.tsv to retry them)")
    write_worker_progress(worker, workers, done, failed, len(rows))
    if not todo:
        step(f"worker_done worker={worker} done={done} failed={failed}")
        return 0
    from yue2.pipeline import YuE2Pipeline

    pipe = YuE2Pipeline.from_pretrained(
        MODEL, vae=VAE, local_files_only=True, device="cuda",
        memory_budget_gib=30, backend="torch-eager", progress=False)
    rss_limit = RSS_LIMIT_GB
    step(f"worker_ready worker={worker} rss={rss_gb():.1f}GB avail={mem_available_gb():.0f}GB rss_limit={rss_limit:.1f}GB")
    life = 0
    in_a_row = 0
    import shutil
    for position, row in enumerate(todo):
        ident = song_id(row)
        rel = batch_rel(row["index"])
        marker = song_marker(row)
        write_worker_progress(worker, workers, done, failed, len(rows), rss_gb(), life)
        folder = OUT / "work" / ident
        try:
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
            if not any(local_file(rel, "audio", f"{ident}.{ext}").is_file() for ext in ("mp3", "flac")):
                raise RuntimeError("pipeline saved no audio")
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok\n", encoding="utf-8")
            done += 1
            in_a_row = 0
            life += 1
            trim_memory()
            rss = rss_gb()
            if life == 1:
                # The model sits in host memory too, so the first song sets the floor. Allow 15 GB of growth.
                rss_limit = max(RSS_LIMIT_GB, rss + 15)
            step(f"done={done} fail={failed} song={ident} dir={rel.as_posix()} "
                 f"seconds={result.timing.get('e2e_seconds')} rss={rss:.1f}GB avail={mem_available_gb():.0f}GB life={life}")
        except Exception as exc:
            failed += 1
            in_a_row += 1
            life += 1
            record_failure(ident, f"{type(exc).__name__}: {exc}")
            step(f"fail song={ident} error={type(exc).__name__}")
            trim_memory()
            rss = rss_gb()
            if in_a_row >= 3:
                step(f"worker_crash worker={worker} {in_a_row} failures in a row, restarting the process")
                write_worker_progress(worker, workers, done, failed, len(rows), rss, life)
                return CRASH_CODE
        write_worker_progress(worker, workers, done, failed, len(rows), rss, life)
        reason = recycle_reason(life, rss, rss_limit, mem_available_gb())
        if reason and position + 1 < len(todo):
            step(f"recycle worker={worker} reason={reason} done={done}")
            return RECYCLE_CODE
    step(f"worker_done worker={worker} done={done} failed={failed}")
    write_worker_progress(worker, workers, done, failed, len(rows))
    return 0


def start_worker(worker, workers, machine, machines):
    env = cuda_env(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["CUDA_VISIBLE_DEVICES"] = str(worker)
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env.setdefault("MALLOC_ARENA_MAX", "2")
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()),
         "--worker", str(worker), "--workers", str(workers),
         "--machine", str(machine), "--machines", str(machines)],
        cwd=ROOT, env=env)


def supervise(machine, machines, gpus):
    """Run one process per GPU. A worker that exits with RECYCLE_CODE is replaced by a fresh process
    (that is the point: its memory goes back to the system). A crash is retried MAX_CRASHES times in a row."""
    workers = WORKERS_PER_MACHINE
    running = {worker: start_worker(worker, workers, machine, machines) for worker in range(gpus)}
    waiting = {}
    crashes = defaultdict(int)
    restarts = defaultdict(int)
    final = {}
    stopping = []

    def stop(_signum, _frame):
        stopping.append(True)
        for child in running.values():
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    while (running or waiting) and not stopping:
        time.sleep(3)
        for worker, due in list(waiting.items()):
            if time.time() >= due:
                del waiting[worker]
                running[worker] = start_worker(worker, workers, machine, machines)
        for worker, child in list(running.items()):
            code = child.poll()
            if code is None:
                continue
            del running[worker]
            if code == 0:
                final[worker] = 0
                continue
            if code == RECYCLE_CODE:
                crashes[worker] = 0
                delay = 0
            else:
                crashes[worker] += 1
                step(f"worker_exit worker={worker} code={code} crashes_in_a_row={crashes[worker]}")
                if crashes[worker] > MAX_CRASHES:
                    final[worker] = code
                    step(f"worker_giveup worker={worker}")
                    continue
                delay = 20
            restarts[worker] += 1
            waiting[worker] = time.time() + delay
    if stopping:
        for child in running.values():
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
        raise SystemExit(1)
    step(f"workers_finished restarts={dict(restarts)} exits={dict(final)}")
    return [final[worker] for worker in sorted(final)]


def launch(machine, machines, gpus, fresh=False):
    if not 0 <= machine < machines:
        raise SystemExit(f"machine {machine} is outside 0..{machines - 1}")
    OUT.mkdir(parents=True, exist_ok=True)
    if fresh:
        clear_machine(machine)
    note = write_plan(machine, machines)
    (OUT / "shard.txt").write_text(f"{machine}/{machines} plan\n{note}\n", encoding="utf-8")
    step(f"plan machine={machine}/{machines} {note}")
    if gpus < WORKERS_PER_MACHINE:
        step(f"warning: only {gpus} GPUs, workers {gpus}..{WORKERS_PER_MACHINE - 1} of this machine stay idle")
    step(f"retrain_start gpus={gpus} machine={machine} machines={machines} recycle_songs={RECYCLE_SONGS} "
         f"rss_limit={RSS_LIMIT_GB}GB avail_limit={AVAIL_LIMIT_GB}GB")
    codes = supervise(machine, machines, gpus)
    if any(code != 0 for code in codes):
        step(f"retrain_failed exits={codes}")
    upload_failed = upload_machine(machine)
    if any(code != 0 for code in codes) or upload_failed:
        step(f"retrain_incomplete machine={machine} upload_failed={upload_failed}")
        raise SystemExit(1)
    step(f"retrain_done machine={machine}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--worker", type=int, default=-1)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--machine", type=int, default=0)
    parser.add_argument("--machines", type=int, default=MACHINES)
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
    gpus = args.gpus or min(WORKERS_PER_MACHINE, gpu_count())
    if args.worker >= 0:
        raise SystemExit(generate_shard(args.worker, args.workers or WORKERS_PER_MACHINE, args.machine, args.machines))
    launch(args.machine, args.machines, gpus, fresh=args.fresh)


if __name__ == "__main__":
    main()
