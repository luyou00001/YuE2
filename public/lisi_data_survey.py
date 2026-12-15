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
    ("v210_canonical", "s3://ttsingnorth/wdn967856/datasets/v210/canonical/", "text indexes"),
)

LYRIC_NAMES = ("lyrics", "lyric", "lyrics_text", "raw_lyrics", "raw_lyric", "lrc", "song_lyric")
WAV_NAMES = ("wav_path", "audio_path", "filepath", "file_path", "wav", "mp3_path", "audio", "path", "url", "obs_path")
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
    """Non-null values. Strings must be non-blank. Lists must contain an element."""
    import pyarrow.compute as pc
    if len(array) == 0 or array.null_count == len(array):
        return 0
    kind = str(array.type)
    if kind.startswith("list") or kind.startswith("large_list"):
        lengths = pc.list_value_length(array)
        mask = pc.and_(pc.invert(pc.is_null(lengths)), pc.greater(lengths, 0))
        return int(pc.sum(mask).as_py() or 0)
    if "string" in kind or kind in ("large_string", "utf8", "large_utf8"):
        mask = pc.and_(pc.invert(pc.is_null(array)), pc.not_equal(array, ""))
        return int(pc.sum(mask).as_py() or 0)
    return int(len(array) - array.null_count)


def example_value(value):
    if value in (None, ""):
        return ""
    if isinstance(value, list):
        if not value:
            return ""
        first = value[0]
        if isinstance(first, dict) and "text" in first:
            return str(first.get("text") or "")[:240]
        return str(first)[:240]
    return str(value)[:240]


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
    types = [f"{field.name}:{field.type}" for field in opened.schema_arrow]
    if wanted:
        for batch in opened.iter_batches(batch_size=65536, columns=wanted):
            for name in wanted:
                column = batch.column(name)
                filled[name] += nonempty_count(column)
                if name not in example:
                    for value in column.to_pylist():
                        shown = example_value(value)
                        if shown:
                            example[name] = shown
                            break
    return {
        "rows": rows,
        "row_groups": opened.num_row_groups,
        "columns": columns,
        "types": types,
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
            elif "/" in stripped:
                prefixes[stripped.split("/")[0]] += 1
            if len(samples) < 12 and stripped:
                samples.append(stripped[:300])
    probed = []
    for sample in samples[:limit_probe]:
        if sample.startswith("s3://"):
            probed.append(f"{sample[:180]} exists={probe(sample)}")
    return {"lines": total, "kinds": counts, "prefixes": prefixes, "samples": samples, "probed": probed}


def classify_entry(mox, name, marked, child, assume_dirs):
    if marked:
        return True
    suffix = Path(name).suffix.lower()
    if suffix:
        return False
    if assume_dirs is not None:
        return assume_dirs
    return is_directory(mox, child)


def list_level(mox, uri):
    entries = list(mox.file.list_directory(uri.rstrip("/")))
    names = []
    marked_dirs = 0
    dotted = 0
    for item in entries[:30]:
        name, marked = entry_parts(item)
        if not name:
            continue
        names.append(name)
        if marked or not Path(name).suffix:
            marked_dirs += 1
        else:
            dotted += 1
    assume_dirs = True if marked_dirs >= 20 and dotted == 0 else None
    return entries, assume_dirs


def list_tree(mox, uri, max_nodes, max_depth):
    """Count a folder. A single listing is counted in full. Only deeper branches are capped."""
    histogram = Counter()
    directories = 0
    files = 0
    samples = []
    truncated = False
    notes = []
    stack = [(uri.rstrip("/"), 0)]
    visited = 0
    while stack:
        current, depth = stack.pop()
        try:
            entries, assume_dirs = list_level(mox, current)
        except Exception as exc:
            return {
                "error": f"{type(exc).__name__}: {exc}",
                "files": files,
                "directories": directories,
                "histogram": histogram,
                "samples": samples,
                "truncated": truncated,
                "notes": notes,
            }
        notes.append(f"{current} entries={len(entries)} depth={depth}")
        children = []
        for item in entries:
            name, marked = entry_parts(item)
            if not name or name in (".", ".."):
                continue
            child = join_uri(current, name)
            if classify_entry(mox, name, marked, child, assume_dirs):
                directories += 1
                children.append(child)
                continue
            files += 1
            suffix = Path(name).suffix.lower()
            histogram[suffix or "(none)"] += 1
            if len(samples) < 8 and suffix in TEXT_SUFFIXES:
                samples.append(child)
        if depth < max_depth and children:
            if len(children) > 5:
                truncated = True
                notes.append(f"descend only the first 5 of {len(children)} directories under {current}")
                children = children[:5]
            if visited > max_nodes:
                truncated = True
                children = []
            visited += len(children)
            for child in reversed(children):
                stack.append((child, depth + 1))
    return {
        "files": files,
        "directories": directories,
        "histogram": histogram,
        "samples": samples,
        "truncated": truncated,
        "notes": notes,
    }


def probe_relative_jsons(mox, index_uri, samples, dest_dir):
    """pt_all lines are relative. Try the index directory and its parent."""
    parent = index_uri.rsplit("/", 1)[0]
    bases = [parent]
    if parent.count("/") > 3:
        bases.append(parent.rsplit("/", 1)[0])
    lines = []
    seen = set()
    for sample in samples:
        prefix = sample.split("/")[0]
        if prefix in seen:
            continue
        seen.add(prefix)
        for base in bases:
            candidate = join_uri(base, sample)
            exists = obs_exists(mox, candidate)
            lines.append(f"probe {candidate} exists={exists}")
            if not exists:
                continue
            dest = dest_dir / (prefix + "_" + Path(sample).name)
            try:
                copy_uri(mox, candidate, dest)
                text = dest.read_text(encoding="utf-8", errors="replace")[:800].replace("\n", "\\n")
                lines.append(f"opened keys sample: {text}")
            except Exception as exc:
                lines.append(f"open failed: {type(exc).__name__}: {exc}")
            break
    return lines


def text_index_names(names):
    """Split a flat index folder into text lists and everything else."""
    chosen = []
    other = []
    for name in names:
        if Path(name).suffix.lower() in TEXT_SUFFIXES:
            chosen.append(name)
        else:
            other.append(name)
    return chosen, other


def probe_exists_only(mox, index_uri, samples):
    """Check a few non-text paths. Do not download them."""
    parent = index_uri.rsplit("/", 1)[0]
    bases = [parent]
    if parent.count("/") > 3:
        bases.append(parent.rsplit("/", 1)[0])
    lines = []
    seen = set()
    for sample in samples:
        target = sample.split()[0]
        suffix = Path(target).suffix.lower() or "(none)"
        if suffix in seen:
            continue
        seen.add(suffix)
        for base in bases:
            candidate = target if target.startswith("s3://") else join_uri(base, target)
            exists = obs_exists(mox, candidate)
            lines.append(f"exists only {candidate} exists={exists}")
            if exists:
                break
    return lines


def survey_text_indexes(mox, uri, dest_dir, max_copy, probe_n):
    """Copy each text index in a flat folder and count its lines. Do not fetch the targets."""
    lines = ["kind: text indexes"]
    try:
        entries, _assume = list_level(mox, uri)
    except Exception as exc:
        lines.append(f"list failed: {type(exc).__name__}: {exc}")
        return lines
    names = []
    directories = []
    for item in entries:
        name, marked = entry_parts(item)
        if not name or name in (".", ".."):
            continue
        if marked:
            directories.append(name)
            continue
        names.append(name)
    names.sort()
    chosen, other = text_index_names(names)
    lines.append(f"listed: {len(names)} text: {len(chosen)} other: {len(other)} dirs: {len(directories)}")
    if directories:
        lines.append("subdirectories not walked: " + ", ".join(directories[:20]))
    if other:
        lines.append("other names: " + ", ".join(other[:40]))
    for name in chosen:
        child = join_uri(uri.rstrip("/"), name)
        size = object_size(mox, child)
        lines.append(f"file: {name} size={size if size is not None else 'unknown'}")
        if size is not None and size > max_copy:
            lines.append(f"not copied: larger than {max_copy} bytes")
            continue
        dest = dest_dir / name
        try:
            copy_uri(mox, child, dest)
        except Exception as exc:
            lines.append(f"copy failed: {type(exc).__name__}: {exc}")
            continue
        lines.append(f"copied: {dest} bytes={dest.stat().st_size}")
        try:
            surveyed = survey_text(dest, lambda item: obs_exists(mox, item), probe_n)
        except Exception as exc:
            lines.append(f"read failed: {type(exc).__name__}: {exc}")
            continue
        lines.append(f"lines: {surveyed['lines']}")
        lines.append("line kinds: " + format_counter(surveyed["kinds"]))
        lines.append("prefixes: " + format_counter(surveyed["prefixes"]))
        lines.append("sample lines:")
        lines.extend("  " + item for item in surveyed["samples"])
        if surveyed["probed"]:
            lines.append("exists probe (objects were not downloaded):")
            lines.extend("  " + item for item in surveyed["probed"])
        relative = [item for item in surveyed["samples"] if item and not item.startswith("s3://") and "/" in item]
        text_rel = [item for item in relative if Path(item.split()[0]).suffix.lower() in TEXT_SUFFIXES]
        blob_rel = [item for item in relative if item not in text_rel]
        if text_rel:
            lines.extend(probe_relative_jsons(mox, child, text_rel, dest_dir / "probes"))
        if blob_rel:
            lines.append("blob paths were not downloaded:")
            lines.extend(probe_exists_only(mox, child, blob_rel))
    return lines


def list_parent_names(mox, uri):
    parent = uri.rsplit("/", 1)[0]
    try:
        entries = list(mox.file.list_directory(parent))
    except Exception as exc:
        return [f"parent list failed: {parent} {type(exc).__name__}: {exc}"]
    names = [entry_parts(item)[0] for item in entries[:40]]
    more = f" total={len(entries)}" if len(entries) > 40 else ""
    return [f"parent {parent}{more}: " + ", ".join(names)]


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
            lines.extend(list_parent_names(mox, uri))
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
            lines.append("types: " + " | ".join(scanned["types"]))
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
            lines.append("prefixes: " + format_counter(surveyed["prefixes"]))
            lines.append("sample lines:")
            lines.extend("  " + item for item in surveyed["samples"])
            if surveyed["probed"]:
                lines.append("exists probe (objects were not downloaded):")
                lines.extend("  " + item for item in surveyed["probed"])
            relative = [item for item in surveyed["samples"] if item and not item.startswith("s3://")]
            if relative:
                lines.extend(probe_relative_jsons(mox, uri, relative, sample_root))
        return lines

    if note == "text indexes":
        lines.extend(survey_text_indexes(mox, uri, local_root, max_copy, probe_n))
        return lines

    listing = list_tree(mox, uri, max_nodes, max_depth)
    lines.append("kind: folder")
    if listing.get("error"):
        lines.append("list failed: " + listing["error"])
        return lines
    lines.append(
        f"listed_files: {listing['files']} listed_dirs: {listing['directories']} truncated: {listing['truncated']}"
    )
    lines.extend(listing.get("notes") or [])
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
