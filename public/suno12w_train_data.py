"""One Suno 12w song at a time, from OBS, for the whole-song LM trainer.

The index is the local jsonl. Audio stays on OBS. Each step copies that song's
ABC text and .sem.npy, the same objects suno12w_obs_check.py looks up. A song
with no ABC is skipped, the same way the old online loader moved to the next
file when a read failed. Nothing here re-encodes audio.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from suno12w_obs_check import track_uris
from suno12w_v9_one import lyrics_from_sections, style_text
from yue2.protocol import CODEC_SIZE, make_request, token_prefixes


class SkipSong(Exception):
    pass


def cache_dir():
    import os
    chosen = os.environ.get("YUE2_SUNO_CACHE", "").strip()
    if chosen:
        return Path(chosen)
    if Path("/cache").is_dir():
        return Path("/cache/yue2_outputs/suno12w_train")
    return Path("/public/sunchoi/yue2_outputs/suno12w_train")


def missing_abc_ids(path):
    """Ids whose OBS check line says the ABC is absent."""
    found = set()
    file = Path(path) if path else None
    if file is None or not file.is_file():
        return found
    for line in file.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or parts[0] == "index":
            continue
        if "abc" in parts[2].split(","):
            found.add(parts[1].strip())
    return found


def local_song_paths(data_root, index, song_id, track):
    """Files already on disk beside the jsonl. The extra suno_wav layer is how the upload stored them."""
    from suno12w_obs_check import batch_of
    top, sub = batch_of(index)
    stem = f"{song_id}_{track}"
    nested = Path("suno_wav") / top / sub / stem
    root = Path(data_root)
    return root / "suno_abc" / f"{nested}.abc", root / "suno_sem" / f"{nested}.sem.npy"


def data_source():
    """Where each song's ABC and v9 codes are read.

    mox: this process copies that song from S3 during the step. Use this on one machine.
    local: the files are already on disk. Use this when several machines train together.
    YUE2_DATA_SOURCE=mox or local overrides the default. The default is local for a web
    multi-node launch, and mox otherwise.
    """
    import os
    chosen = os.environ.get("YUE2_DATA_SOURCE", "").strip().lower()
    if chosen in ("mox", "s3", "obs"):
        return "mox"
    if chosen == "local":
        return "local"
    if os.environ.get("YUE2_LAUNCH_MODE", "").strip() == "web":
        return "local"
    return "mox"


def list_suno_songs(jsonl_path, drop_ids=None, local_root=None):
    """Jsonl rows that have style and lyrics. OBS is not touched here.
    local_root set: paths under that directory. local_root empty: S3 URIs for the V100 mox fetch."""
    path = Path(jsonl_path)
    if not path.is_file() or path.stat().st_size == 0:
        if local_root:
            raise SystemExit(f"suno jsonl is not in the mounted train_data: {path}")
        from suno12w_obs_check import copy_jsonl
        path = copy_jsonl(path)
    dropped = drop_ids or set()
    songs = []
    no_abc = 0
    with path.open(encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            song_id = str(row.get("song_id") or "")
            try:
                track = int(row.get("track_index"))
                lyrics = lyrics_from_sections(row.get("sections") or [])
                style = style_text(song_id, row.get("style"))
            except (SystemExit, KeyError, TypeError, ValueError):
                continue
            ident = f"{song_id}_{track}"
            if ident in dropped:
                no_abc += 1
                continue
            record = {
                "id": ident,
                "style": style,
                "lyrics": lyrics,
                "truncated": False,
                "plen": 0,
                "clen": 0,
            }
            if local_root:
                abc_path, sem_path = local_song_paths(local_root, index, song_id, track)
                record.update(source="suno_local", abc_path=str(abc_path), sem_path=str(sem_path))
            else:
                uris = track_uris(index, song_id, track)
                record.update(source="suno_obs", abc_uri=uris["abc"], sem_uri=uris["v9"])
            songs.append(record)
    songs.sort(key=lambda item: hashlib.sha256(item["id"].encode("utf-8")).hexdigest())
    return songs, no_abc


def copy_or_skip(dest, exists_result, copy):
    """exists() on this image can say False for an object that copy can read.
    A missing object still comes back as None, with the reason for the log."""
    error = ""
    try:
        copy()
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if dest.is_file():
            dest.unlink()
    if dest.is_file() and dest.stat().st_size > 0:
        return dest, ""
    return None, f"exists={exists_result} {error}".strip()


def obs_fetch(uri, dest):
    """Copy one small object. A missing object is a skip; the reason is kept for the log."""
    import logging
    import moxing as mox
    from suno12w_obs_check import obs_exists
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    logging.disable(logging.ERROR)
    try:
        found = obs_exists(mox, uri)
        got, reason = copy_or_skip(dest, found, lambda: mox.file.copy(uri, str(dest)))
    finally:
        logging.disable(logging.NOTSET)
    if got is None:
        obs_fetch.last = f"{uri} {reason}"
    return got


obs_fetch.last = ""


def load_local_arrays(song, tokenizer):
    """Read the mounted abc and sem.npy. Does not copy and does not call mox."""
    abc_path = Path(song["abc_path"])
    sem_path = Path(song["sem_path"])
    if not abc_path.is_file() or abc_path.stat().st_size == 0:
        song["skip"] = f"abc missing {abc_path}"
        return None
    if not sem_path.is_file() or sem_path.stat().st_size == 0:
        song["skip"] = f"sem missing {sem_path}"
        return None
    abc = abc_path.read_text(encoding="utf-8")
    if not abc.strip():
        song["skip"] = f"empty abc {abc_path}"
        return None
    request = make_request(
        style=song["style"], lyrics=song["lyrics"], cot="full", abc=abc, id=song["id"])
    prefix = np.asarray(token_prefixes(request, tokenizer), dtype=np.int64)
    codes = np.load(sem_path, allow_pickle=False).astype(np.int64).reshape(-1)
    if codes.size < 32 or int(codes.min()) < 0 or int(codes.max()) >= CODEC_SIZE:
        song["skip"] = f"bad codes n={codes.size} {sem_path}"
        return None
    return prefix, codes


def load_suno_arrays(song, tokenizer, fetch=obs_fetch, cache=None):
    """Prefix tokens and v9 codes, or None when the ABC or the codes are absent."""
    folder = Path(cache) if cache is not None else cache_dir()
    stem = song["id"]
    abc_path = fetch(song["abc_uri"], folder / f"{stem}.abc")
    if abc_path is None:
        song["skip"] = getattr(fetch, "last", "") or f"abc missing {song['abc_uri']}"
        return None
    sem_path = fetch(song["sem_uri"], folder / f"{stem}.sem.npy")
    if sem_path is None:
        song["skip"] = getattr(fetch, "last", "") or f"sem missing {song['sem_uri']}"
        return None
    abc = Path(abc_path).read_text(encoding="utf-8")
    if not abc.strip():
        song["skip"] = f"empty abc {song['abc_uri']}"
        return None
    request = make_request(
        style=song["style"], lyrics=song["lyrics"], cot="full", abc=abc, id=song["id"])
    prefix = np.asarray(token_prefixes(request, tokenizer), dtype=np.int64)
    codes = np.load(sem_path, allow_pickle=False).astype(np.int64).reshape(-1)
    if codes.size < 32 or int(codes.min()) < 0 or int(codes.max()) >= CODEC_SIZE:
        song["skip"] = f"bad codes n={codes.size} {song['sem_uri']}"
        return None
    return prefix, codes
