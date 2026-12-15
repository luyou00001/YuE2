"""Extract ABC and v9 codes for the in-house indexes. One process per GPU.

Order is canonical_94w, then suno_134w, then suno_10w. suno_10w is last because
it may overlap the earlier Suno 12w extract. A song with both outputs already
on disk is skipped. The audio file is copied from the filepath column, then
deleted. This script uses fp16 for the v9 encoder so it can run on V100.

The web launcher is public/run_lisi_abc_v9_web.sh. It sets YUE2_WEIGHTS,
YUE2_OUTPUT, YUE2_TRAIN_DATA, YUE2_DIST_RANK and YUE2_WORLD.
"""
from __future__ import annotations

import fcntl
import os
import shutil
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


def owned(row, rank, world):
    return row % world == rank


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
    folder = batch_dir(row)
    stem = safe_stem(song_id, row)
    base = Path(root) / dataset
    return base / "abc" / folder / f"{stem}.abc", base / "v9" / folder / f"{stem}.sem.npy"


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
    abc_path, v9_path = output_paths(ctx["output"], dataset, row, song_id)
    rel_abc = abc_path.relative_to(ctx["output"]).as_posix()
    rel_v9 = v9_path.relative_to(ctx["output"]).as_posix()
    if ready(abc_path) and ready(v9_path):
        return "skip", rel_abc, rel_v9, 0.0, 0.0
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
        if not ready(v9_path):
            tick = time.perf_counter()
            encode_v9(ctx["processor"], ctx["mert"], ctx["head"], local_audio, v9_path)
            v9_s = time.perf_counter() - tick
    finally:
        if local_audio.exists():
            local_audio.unlink()
        shutil.rmtree(score_dir, ignore_errors=True)
    if not (ready(abc_path) and ready(v9_path)):
        raise RuntimeError("outputs missing after extract")
    return "done", rel_abc, rel_v9, abc_s, v9_s


def worker():
    rank = int(os.environ.get("YUE2_DIST_RANK", "0"))
    world = int(os.environ.get("YUE2_WORLD", "1"))
    if world < 1:
        raise SystemExit("YUE2_WORLD must be >= 1")
    weights = os.environ.get("YUE2_WEIGHTS", "").strip()
    output = os.environ.get("YUE2_OUTPUT", "").strip()
    train_data = os.environ.get("YUE2_TRAIN_DATA", "").strip()
    cache = os.environ.get("YUE2_INDEX_CACHE", "/tmp/yue2_lisi_indexes")
    if not weights or not output:
        raise SystemExit("need YUE2_WEIGHTS and YUE2_OUTPUT")
    say(f"worker rank={rank} world={world} output={output}")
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
            if not owned(row, rank, world):
                continue
            began = time.perf_counter()
            try:
                status, rel_abc, rel_v9, abc_s, v9_s = extract_one(ctx, dataset, row, song_id, audio_uri)
            except Exception as exc:
                fail += 1
                message = " ".join(f"{type(exc).__name__}: {exc}".split())[:240]
                append_line(progress, f"{dataset}\t{row}\t{song_id}\t{audio_uri}\t\t\tfail\t{message}\n")
                say(f"rank={rank} fail dataset={dataset} row={row} id={song_id} {message}")
                continue
            if status == "skip":
                skip += 1
            else:
                done += 1
            append_line(
                progress,
                f"{dataset}\t{row}\t{song_id}\t{audio_uri}\t{rel_abc}\t{rel_v9}\t{status}\n",
            )
            say(
                f"rank={rank} {status} dataset={dataset} done={done} skip={skip} fail={fail} "
                f"abc_s={abc_s:.1f} v9_s={v9_s:.1f} song_s={time.perf_counter() - began:.1f} "
                f"elapsed_s={time.perf_counter() - started:.0f} id={song_id}"
            )
    say(f"worker_done rank={rank} done={done} skip={skip} fail={fail}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "worker"
    if mode == "sources":
        for dataset, uri, filename in SOURCES:
            print(f"{dataset}\t{filename}\t{uri}")
        return
    if mode == "worker":
        worker()
        return
    raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
