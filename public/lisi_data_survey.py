"""Survey the in-house song indexes on OBS without copying the audio.

Run this on hk-rl-develop-00, where moxing can see OBS and /cache exists:

    python public/lisi_data_survey.py

It writes /cache/lisi_data/SUMMARY.txt. Paste that file back for the training check.
Parquet indexes and pt_all.txt are copied, because the counts come from those tables.
Wav, mp3, flac, npy and pt blobs are not copied, except up to a few tiny text samples
per folder so the layout can be seen. A directory listing stops after --max-nodes names.
"""
from __future__ import annotations

import argparse
import sys
import traceback
from collections import Counter
from pathlib import Path

SOURCES = (
    ("pt_all", "s3://ttsingnorth/lisi/datasets/multitask/data-cfgs-1208/pt_all.txt", "path list"),
    ("cot_abc", "s3://ttsingnorth/wdn967856/embeddings/cot/abc/", "folder"),
    ("canonical_94w", "s3://ttsingnorth/s00959190/2026/song_process/canonical/data/94w_400s_structured.parquet", "parquet, lyrics and wav_path"),
    ("suno_10w", "s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/music_10w_duration_aq.parquet", "parquet"),
    ("suno_134w", "s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/version/suno_134w.parquet", "parquet"),
    ("wyy_tags", "s3://ttsingnorth/AI_Music_Data_vUltra/WYYSongs/feature_dev/tags_qwen_omini", "folder, lyrics and wav_path"),
    ("wyy_tags_append", "s3://ttsingnorth/AI_Music_Data_vUltra/WYYSongs/feature_dev/append_tags_qwen_omini", "folder, lyrics and wav_path"),
    ("tidal_tags", "s3://ttsingnorth/AI_Music_Data_vUltra/Tidal/features/tags_qwen_omini", "folder, lyrics and wav_path"),
    ("tidal_tags_append", "s3://ttsingnorth/AI_Music_Data_vUltra/Tidal/features/append_tags_qwen_omini", "folder, lyrics and wav_path"),
)

LYRIC_NAMES = ("lyrics", "lyric", "lyrics_text", "raw_lyrics", "raw_lyric", "lrc", "song_lyric")
WAV_NAMES = ("wav_path", "audio_path", "wav", "mp3_path", "audio", "path", "url", "obs_path")
STYLE_NAMES = ("style", "tags", "tag", "prompt", "caption", "description", "genre")
ABC_NAMES = ("abc", "abc_path", "abc_text", "sheet")
CODE_NAMES = ("sem", "semantic", "v9", "npy", "code_path", "codec", "token")
AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".pt", ".npy", ".bin"}
TEXT_SUFFIXES = {".txt", ".json", ".jsonl", ".parquet", ".csv", ".tsv", ".abc", ".md"}


def entry_parts(item):
    text = item.decode("utf-8", errors="replace") if isinstance(item, bytes) else str(item)
    text = text.strip()
    marked = text.endswith("/")
    name = text.rstrip("/").split("/")[-1]
    return name, marked


def join_uri(parent, name):
    return parent.rstrip("/") + "/" + name


def obs_exists(mox, uri):
    for method in ("exists", "file_exists"):
        probe = getattr(mox.file, method, None)
        if probe is None:
            continue
        try:
            return bool(probe(uri))
        except Exception:
            return False
    return None


def is_directory(mox, uri):
    probe = getattr(mox.file, "is_directory", None)
    if probe is None:
        return False
    try:
        return bool(probe(uri))
    except Exception:
        return False


def object_size(mox, uri):
    for method in ("get_size", "size"):
        probe = getattr(mox.file, method, None)
        if probe is None:
            continue
        try:
            return int(probe(uri))
        except Exception:
            return None
    return None


def copy_uri(mox, uri, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    mox.file.copy(uri, str(dest))
    if not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError(f"copy failed: {uri}")
    return dest


def role_names(columns, aliases):
    found = []
    for name in columns:
        key = name.lower().replace("-", "_")
        if key in aliases or any(key.endswith("_" + item) or key.startswith(item + "_") for item in aliases):
            found.append(name)
    return found


def nonempty_count(array):
    import pyarrow.compute as pc
    if array.null_count == len(array):
        return 0
    kind = str(array.type)
    if "string" in kind or kind in ("large_string", "utf8", "large_utf8"):
        mask = pc.and_(pc.invert(pc.is_null(array)), pc.not_equal(array, ""))
        return int(pc.sum(mask).as_py() or 0)
    return int(len(array) - array.null_count)


def scan_table(path):
    import pyarrow.parquet as pq
    opened = pq.ParquetFile(path)
    columns = list(opened.schema_arrow.names)
    roles = {
        "lyrics": role_names(columns, LYRIC_NAMES),
        "wav": role_names(columns, WAV_NAMES),
        "style": role_names(columns, STYLE_NAMES),
        "abc": role_names(columns, ABC_NAMES),
        "codes": role_names(columns, CODE_NAMES),
    }
    wanted = []
    for names in roles.values():
        wanted.extend(names)
    wanted = list(dict.fromkeys(wanted))
    filled = {name: 0 for name in wanted}
    example = {}
    rows = opened.metadata.num_rows if opened.metadata is not None else 0
    if wanted:
        for batch in opened.iter_batches(batch_size=65536, columns=wanted):
            for name in wanted:
                column = batch.column(name)
                filled[name] += nonempty_count(column)
                if name not in example:
                    values = column.to_pylist()
                    for value in values:
                        if value not in (None, ""):
                            example[name] = str(value)[:240]
                            break
    return {
        "rows": rows,
        "row_groups": opened.num_row_groups,
        "columns": columns,
        "roles": roles,
        "filled": filled,
        "example": example,
    }


def line_kind(line):
    text = line.strip()
    if not text:
        return "blank"
    if text.startswith("s3://"):
        return "s3"
    suffix = Path(text.split()[0]).suffix.lower()
    if suffix:
        return suffix
    return "other"


def survey_text(path, probe, limit_probe):
    counts = Counter()
    prefixes = Counter()
    samples = []
    total = 0
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            total += 1
            kind = line_kind(line)
            counts[kind] += 1
            stripped = line.strip()
            if stripped.startswith("s3://"):
                parts = stripped.split("/")
                prefixes["/".join(parts[:4])] += 1
            if len(samples) < 12 and stripped:
                samples.append(stripped[:300])
    probed = []
    for sample in samples[:limit_probe]:
        if sample.startswith("s3://"):
            probed.append(f"{sample[:180]} exists={probe(sample)}")
    return {"lines": total, "kinds": counts, "prefixes": prefixes, "samples": samples, "probed": probed}


def list_tree(mox, uri, max_nodes, max_depth):
    histogram = Counter()
    directories = 0
    files = 0
    samples = []
    truncated = False
    seen = 0
    stack = [(uri.rstrip("/"), 0)]
    while stack:
        current, depth = stack.pop()
        try:
            entries = list(mox.file.list_directory(current))
        except Exception as exc:
            return {
                "error": f"{type(exc).__name__}: {exc}",
                "files": files,
                "directories": directories,
                "histogram": histogram,
                "samples": samples,
                "truncated": truncated,
            }
        for item in entries:
            seen += 1
            if seen > max_nodes:
                truncated = True
                stack.clear()
                break
            name, marked = entry_parts(item)
            if not name or name in (".", ".."):
                continue
            child = join_uri(current, name)
            suffix = Path(name).suffix.lower()
            directory = marked or (not suffix and depth < 2 and is_directory(mox, child))
            if directory:
                directories += 1
                if depth + 1 <= max_depth:
                    stack.append((child, depth + 1))
                continue
            files += 1
            histogram[suffix or "(none)"] += 1
            if len(samples) < 8 and suffix in TEXT_SUFFIXES:
                samples.append(child)
    return {
        "files": files,
        "directories": directories,
        "histogram": histogram,
        "samples": samples,
        "truncated": truncated,
    }


def write_block(handle, title, lines):
    handle.write(f"\n## {title}\n")
    for line in lines:
        handle.write(line.rstrip() + "\n")


def format_counter(counter, limit=12):
    pairs = counter.most_common(limit)
    if not pairs:
        return "(none)"
    return ", ".join(f"{key}={value}" for key, value in pairs)


def survey_one(mox, key, uri, note, out_dir, max_copy, max_nodes, max_depth, probe_n):
    print(f"start {key} {uri}", flush=True)
    lines = [f"uri: {uri}", f"note: {note}"]
    local_root = out_dir / "indexes" / key
    sample_root = out_dir / "samples" / key
    try:
        directory = uri.endswith("/") or is_directory(mox, uri.rstrip("/"))
    except Exception as exc:
        directory = uri.endswith("/")
        lines.append(f"is_directory failed: {type(exc).__name__}: {exc}")
    if not directory:
        size = object_size(mox, uri)
        lines.append(f"kind: file size={size if size is not None else 'unknown'}")
        if size is not None and size > max_copy:
            lines.append(f"not copied: larger than {max_copy} bytes. Counts were not read.")
            return lines
        dest = local_root / Path(uri).name
        try:
            copy_uri(mox, uri, dest)
        except Exception as exc:
            lines.append(f"copy failed: {type(exc).__name__}: {exc}")
            return lines
        lines.append(f"copied: {dest} bytes={dest.stat().st_size}")
        suffix = dest.suffix.lower()
        if suffix == ".parquet":
            try:
                scanned = scan_table(dest)
            except Exception as exc:
                lines.append(f"parquet read failed: {type(exc).__name__}: {exc}")
                return lines
            lines.append(f"rows: {scanned['rows']} row_groups: {scanned['row_groups']}")
            lines.append("columns: " + ", ".join(scanned["columns"]))
            for role, names in scanned["roles"].items():
                if not names:
                    lines.append(f"{role}: column not found")
                    continue
                parts = [f"{name} nonempty={scanned['filled'].get(name, 0)}" for name in names]
                lines.append(f"{role}: " + "; ".join(parts))
            if scanned["example"]:
                lines.append("example values (truncated):")
                for name, value in scanned["example"].items():
                    lines.append(f"  {name}: {value}")
        else:
            surveyed = survey_text(dest, lambda item: obs_exists(mox, item), probe_n)
            lines.append(f"lines: {surveyed['lines']}")
            lines.append("line kinds: " + format_counter(surveyed["kinds"]))
            lines.append("s3 prefixes: " + format_counter(surveyed["prefixes"]))
            lines.append("sample lines:")
            lines.extend("  " + item for item in surveyed["samples"])
            if surveyed["probed"]:
                lines.append("exists probe (objects were not downloaded):")
                lines.extend("  " + item for item in surveyed["probed"])
        return lines

    listing = list_tree(mox, uri, max_nodes, max_depth)
    lines.append("kind: folder")
    if listing.get("error"):
        lines.append("list failed: " + listing["error"])
        return lines
    lines.append(
        f"listed_files: {listing['files']} listed_dirs: {listing['directories']} truncated: {listing['truncated']}"
    )
    lines.append("suffixes: " + format_counter(listing["histogram"], 20))
    copied = 0
    for sample in listing["samples"]:
        if copied >= 5:
            break
        suffix = Path(sample).suffix.lower()
        if suffix in AUDIO_SUFFIXES:
            continue
        dest = sample_root / Path(sample).name
        try:
            size = object_size(mox, sample)
            if size is not None and size > 20 * 1024 * 1024:
                lines.append(f"sample skipped (too big): {sample} size={size}")
                continue
            copy_uri(mox, sample, dest)
        except Exception as exc:
            lines.append(f"sample copy failed: {sample} {type(exc).__name__}: {exc}")
            continue
        copied += 1
        lines.append(f"sample copied: {dest} from {sample} bytes={dest.stat().st_size}")
        if dest.suffix.lower() == ".parquet":
            try:
                scanned = scan_table(dest)
                lines.append(f"  sample rows={scanned['rows']} columns={', '.join(scanned['columns'][:40])}")
            except Exception as exc:
                lines.append(f"  sample parquet failed: {type(exc).__name__}: {exc}")
        elif dest.stat().st_size <= 8000:
            text = dest.read_text(encoding="utf-8", errors="replace")[:500].replace("\n", "\\n")
            lines.append(f"  sample text: {text}")
    if not listing["samples"]:
        lines.append("no small text sample was listed")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="/cache/lisi_data")
    parser.add_argument("--max-copy-bytes", type=int, default=8 * 1024 * 1024 * 1024)
    parser.add_argument("--max-nodes", type=int, default=80000)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--probe", type=int, default=10)
    args = parser.parse_args()
    if not Path("/cache").is_dir():
        raise SystemExit("需要在有 /cache 的 V100 上跑，例如 hk-rl-develop-00")
    try:
        import moxing as mox
    except Exception as exc:
        raise SystemExit(f"moxing 匯入失敗：{exc}") from exc
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = out_dir / "SUMMARY.txt"
    blocks = []
    for key, uri, note in SOURCES:
        try:
            body = survey_one(mox, key, uri, note, out_dir, args.max_copy_bytes, args.max_nodes, args.max_depth, args.probe)
        except Exception:
            body = [f"uri: {uri}", "survey crashed:", traceback.format_exc()]
        blocks.append((key, body))
        print(f"done {key}", flush=True)
    with summary.open("w", encoding="utf-8") as handle:
        handle.write("lisi in-house data survey\n")
        handle.write("Copied indexes and a few small samples only. Audio and embedding blobs were not copied.\n")
        handle.write("Last-8 full-parameter training currently consumes style + lyrics + ABC + v9 semantic codes.\n")
        handle.write("A row that only has lyrics and wav_path still needs an encode step before that trainer can use it.\n")
        handle.write(f"output: {out_dir}\n")
        for key, body in blocks:
            write_block(handle, key, body)
    print(f"summary {summary}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
