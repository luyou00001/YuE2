"""Check that every 12w Suno track on OBS has its audio, ABC and v9 code.

Run this on a V100 machine, where moxing can see OBS. It does not download the audio.
The song list is suno_12w.jsonl in this same OBS folder. A local copy is used when one
exists; otherwise the script copies that one file (about 259 MB) to /cache/suno_12w/.
The paths are the ones the V100 jobs wrote:

  audio  s3://.../suno_12w/suno_wav/batch_XXXXX/batch_YYYYY/<song>_<track>.mp3
  abc    s3://.../suno_12w/suno_abc/suno_wav/batch_XXXXX/batch_YYYYY/<song>_<track>.abc
  v9     s3://.../suno_12w/suno_sem/suno_wav/batch_XXXXX/batch_YYYYY/<song>_<track>.sem.npy

H200's current run writes suno_abc and suno_v9 without the extra suno_wav folder, and it has not
uploaded them. Those files are not counted here.

  python public/suno12w_obs_check.py --sample 500
  python public/suno12w_obs_check.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

OBS = "s3://bucket-1857/z60109380/sun_data_processing/suno_12w"
OBS_JSONL = f"{OBS}/suno_12w.jsonl"
JSONL_CANDIDATES = (
    Path("/cache/suno_12w/suno_12w.jsonl"),
    Path("/public/sunchoi/suno_12w/suno_12w.jsonl"),
)


def batch_of(index):
    top = (index // 10000) * 10000
    sub = (index // 100) * 100
    return f"batch_{top:05d}", f"batch_{sub:05d}"


def track_uris(index, song_id, track):
    top, sub = batch_of(index)
    stem = f"{song_id}_{track}"
    folder = f"{top}/{sub}"
    return {
        "audio": f"{OBS}/suno_wav/{folder}/{stem}.mp3",
        "abc": f"{OBS}/suno_abc/suno_wav/{folder}/{stem}.abc",
        "v9": f"{OBS}/suno_sem/suno_wav/{folder}/{stem}.sem.npy",
    }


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


def rows(path, sample):
    chosen = []
    with Path(path).open(encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            if sample and index % sample:
                continue
            row = json.loads(line)
            chosen.append((index, row["song_id"], int(row["track_index"])))
    return chosen


def find_jsonl(given):
    if given:
        path = Path(given)
        if not path.is_file():
            raise SystemExit(f"jsonl not found: {path}")
        return path
    for path in JSONL_CANDIDATES:
        if path.is_file() and path.stat().st_size > 0:
            return path
    return copy_jsonl(JSONL_CANDIDATES[0])


def copy_jsonl(local):
    """The index lives next to suno_wav on OBS. V100 machines do not keep a local copy."""
    import moxing as mox
    local.parent.mkdir(parents=True, exist_ok=True)
    print(f"jsonl_copy_start {OBS_JSONL}", flush=True)
    mox.file.copy(OBS_JSONL, str(local))
    if not local.is_file() or local.stat().st_size == 0:
        raise SystemExit(f"jsonl copy failed: {OBS_JSONL}")
    print(f"jsonl_bytes={local.stat().st_size}", flush=True)
    return local


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jsonl", default="")
    parser.add_argument("--sample", type=int, default=0, help="check every Nth row; 0 checks every row")
    parser.add_argument("--missing", default="suno12w_obs_missing.tsv")
    args = parser.parse_args()
    if args.sample < 0:
        raise SystemExit("--sample must be >= 0")
    jsonl = find_jsonl(args.jsonl)
    import moxing as mox
    counts = {"audio": 0, "abc": 0, "v9": 0}
    checked = 0
    missing_path = Path(args.missing)
    with missing_path.open("w", encoding="utf-8") as missing:
        missing.write("index\tsong\tmissing\n")
        for index, song_id, track in rows(jsonl, args.sample):
            uris = track_uris(index, song_id, track)
            absent = [kind for kind, uri in uris.items() if not obs_exists(mox, uri)]
            for kind in uris:
                if kind not in absent:
                    counts[kind] += 1
            checked += 1
            if absent:
                missing.write(f"{index}\t{song_id}_{track}\t{','.join(absent)}\n")
            if checked % 1000 == 0:
                print(f"checked={checked} audio={counts['audio']} abc={counts['abc']} v9={counts['v9']}", flush=True)
    print(f"jsonl={jsonl} sample={args.sample or 1} checked={checked} "
          f"audio={counts['audio']} abc={counts['abc']} v9={counts['v9']} missing_file={missing_path}", flush=True)


if __name__ == "__main__":
    main()
