"""Extract semantic codes from the generated audio with the open-source v9 tokenizer.

The retrain tree (audio/, token/, meta/) holds YuE2-generated songs. Its
token/<id>.semantic.npy is what the sampler drew; this script instead encodes the
saved audio with MERT-v2-FullSong plus tokenizer_head_joint_v9, the same path the
120k Suno songs use (suno12w_semantic.song_features and SemanticHead.codes), and
writes token/<id>.v9.npy next to it. The trainer reads these with YUE2_CODES=v9.

  h200_v9_extract.py list [LIMIT]                  song ids in trainer order
  h200_v9_extract.py worker SHARD SHARDS [LIMIT]   the caller sets CUDA_VISIBLE_DEVICES
  h200_v9_extract.py group GPU POSITION GPUS PER   PER workers on one GPU; POSITION is the
                                                   card's index among the GPUS cards used
  h200_v9_extract.py check [LIMIT]                 v9 codes against the sampled codes

Songs are ordered by sha256 of the id, the order the trainer uses, so LIMIT 100
covers exactly the trainer's holdout. A finished song is skipped on a rerun. It reads the
H200 layout <kind>/batch_X/batch_Y/. The V100 tree changed on 2026-12-04 to
batch_X/batch_Y/<kind>/, which this script does not read yet.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

DATA = Path(os.environ.get("YUE2_DATA", "/public/sun"))
TREE = Path(os.environ.get("YUE2_TREE", str(DATA / "yue2_retrain")))
FILES = Path(os.environ.get("YUE2_FILES", str(DATA / "yue2_files")))
MERT = FILES / "MERT-v2-FullSong"
HEAD = FILES / "yue2-mothersuperior-realaudio-tokenizer-v4" / "tokenizer_head_joint_v9.safetensors"
FAILURES = TREE / "logs" / "v9_failures.tsv"


def step(text):
    print(text, flush=True)


def list_songs(limit=None):
    audio = TREE / "audio"
    songs = []
    for marker in audio.rglob("*.ok"):
        ident = marker.name[:-3]
        rel = marker.parent.relative_to(audio)
        source = next((marker.parent / f"{ident}{ext}" for ext in (".flac", ".mp3")
                       if (marker.parent / f"{ident}{ext}").is_file()), None)
        sampled = TREE / "token" / rel / f"{ident}.semantic.npy"
        if source is None or not sampled.is_file():
            continue
        songs.append({"id": ident, "audio": source, "sampled": sampled,
                      "v9": TREE / "token" / rel / f"{ident}.v9.npy"})
    songs.sort(key=lambda item: hashlib.sha256(item["id"].encode("utf-8")).hexdigest())
    return songs[:limit] if limit else songs


def record_failure(ident, message):
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    with FAILURES.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.write(f"{ident}\t{' '.join(str(message).split())[:180]}\n")
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def worker(shard, shards, limit):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    torch.set_num_threads(1)
    import suno12w_semantic as sem
    import suno12w_v9_one as v9
    for module in (sem, v9):
        module.MERT = str(MERT)
        module.HEAD = HEAD
    mine = [song for index, song in enumerate(list_songs(limit)) if index % shards == shard]
    step(f"worker_start shard={shard}/{shards} songs={len(mine)} tree={TREE}")
    started = time.perf_counter()
    processor, mert = sem.load_mert()
    head = v9.SemanticHead()
    head.load(HEAD)
    step(f"load_s={time.perf_counter() - started:.1f}")
    done = failed = 0
    for song in mine:
        if song["v9"].is_file():
            done += 1
            continue
        began = time.perf_counter()
        try:
            data, rate = sf.read(str(song["audio"]), always_2d=True, dtype="float32")
            mono = torch.from_numpy(np.ascontiguousarray(data.mean(axis=1)))
            if rate != 24000:
                mono = torchaudio.functional.resample(mono.cuda(), rate, 24000).cpu()
            codes = head.codes(sem.song_features(processor, mert, mono))
            if int(codes.min()) < 0 or int(codes.max()) >= 32768:
                raise RuntimeError("semantic codes are outside 0..32767")
            temp = song["v9"].with_name(song["v9"].name + ".tmp.npy")
            np.save(temp, codes.astype("int32"))
            os.replace(temp, song["v9"])
            done += 1
            step(f"done={done} failed={failed} song={song['id']} frames={len(codes)} "
                 f"song_s={time.perf_counter() - began:.1f}")
        except Exception as exc:
            failed += 1
            record_failure(song["id"], f"{type(exc).__name__}: {exc}")
            step(f"fail song={song['id']} error={type(exc).__name__}: {exc}")
        finally:
            torch.cuda.empty_cache()
    step(f"worker_done shard={shard} done={done} failed={failed} elapsed_s={time.perf_counter() - started:.1f}")


def group(gpu, position, gpus, per):
    """One parent per GPU (gpu_guard wants one setsid parent per card) with PER workers inside."""
    import subprocess
    logs = TREE / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    shards = gpus * per
    processes = []
    for index in range(per):
        handle = (logs / f"v9_gpu{gpu}_w{index}.log").open("w", encoding="utf-8")
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(gpu), PYTHONUNBUFFERED="1")
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "worker", str(position * per + index), str(shards)],
            stdout=handle, stderr=subprocess.STDOUT, env=env))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        raise SystemExit(f"group gpu={gpu} exits={codes}")


def check(limit):
    import numpy as np
    rows = []
    for song in list_songs(limit):
        if not song["v9"].is_file():
            continue
        sampled = np.load(song["sampled"])
        v9 = np.load(song["v9"])
        common = min(len(sampled), len(v9))
        same = float((sampled[:common] == v9[:common]).mean())
        overlap = len(set(sampled.tolist()) & set(v9.tolist())) / max(1, len(set(sampled.tolist())))
        rows.append({"id": song["id"], "sampled": len(sampled), "v9": len(v9),
                     "frame_equal": same, "sampled_codes_seen_in_v9": overlap,
                     "distinct_sampled": len(set(sampled.tolist())), "distinct_v9": len(set(v9.tolist()))})
    if not rows:
        raise SystemExit("no v9 files yet")
    summary = {key: float(np.mean([row[key] for row in rows])) for key in rows[0] if key != "id"}
    report = {"songs": len(rows), "mean": summary, "rows": rows}
    (TREE / "v9_check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    step(f"checked={len(rows)} " + " ".join(f"{key}={value:.4f}" for key, value in summary.items()))
    for row in rows:
        step(f"{row['id']} sampled={row['sampled']} v9={row['v9']} frame_equal={row['frame_equal']:.4f}")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        for song in list_songs(int(sys.argv[2]) if len(sys.argv) > 2 else None):
            print(song["id"])
        return
    if len(sys.argv) >= 4 and sys.argv[1] == "worker":
        worker(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else None)
        return
    if len(sys.argv) == 6 and sys.argv[1] == "group":
        group(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]))
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "check":
        check(int(sys.argv[2]) if len(sys.argv) > 2 else None)
        return
    raise SystemExit("usage: h200_v9_extract.py list [LIMIT] | worker SHARD SHARDS [LIMIT] | "
                     "group GPU POSITION GPUS PER | check [LIMIT]")


if __name__ == "__main__":
    main()
