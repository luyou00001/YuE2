"""Check the 50,000-song yue2_retrain tree on OBS, then write a suno12w-style jsonl.

Run on any server that has moxing:

    cd /home/ma-user/work/YuE2
    python public/yue2_retrain_audit.py

It lists s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain and compares
every song with the same 50,000-row plan as yue2_retrain.py. A song is complete
only when all nine files sit in <kind>/batch_XXXXX/batch_YYYYY/.

There is no jsonl in that tree by design. This script rebuilds one from
suno_12w.jsonl (copied from OBS if /cache no longer has it) plus the listing.
The prompt/*.json files are the generation request (one style string and one
lyrics string), not the original section list, so they are not used as the source.

    python public/yue2_retrain_audit.py --no-upload

writes the jsonl locally and does not copy it back to OBS.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

OBS_ROOT = "s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain"
SUNO_JSONL = "s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_12w.jsonl"
TOTAL = 50000
KINDS = ("audio", "prompt", "abc", "token", "latent", "meta")
FILES = (
    ("audio", ".mp3"),
    ("audio", ".flac"),
    ("prompt", ".json"),
    ("abc", ".abc"),
    ("token", ".semantic.npy"),
    ("token", ".abc_tokens.npy"),
    ("token", ".prefix.npy"),
    ("latent", ".npy"),
    ("meta", ".result.json"),
)
SUFFIXES = (
    ".semantic.npy", ".abc_tokens.npy", ".prefix.npy", ".result.json",
    ".mp3", ".flac", ".json", ".abc", ".npy",
)


def step(text):
    print(text, flush=True)


def entry_name(item):
    if isinstance(item, (tuple, list)) and item:
        item = item[0]
    text = item.decode("utf-8") if isinstance(item, bytes) else str(item)
    return text.strip().rstrip("/").split("/")[-1]


def lyric_chars(sections):
    return sum(len(str(sec.get("text") or "").strip()) for sec in sections or [])


def choose_rows(path):
    """Same 50,000 track-0 songs, in the same order, as yue2_retrain.choose_rows."""
    buckets = defaultdict(list)
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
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
        raise SystemExit(f"only found {len(chosen)} prompts in {path}")
    if len({row["song_id"] for row in chosen}) != TOTAL:
        raise SystemExit("the chosen prompts repeat a song_id")
    return chosen


def batch_rel(index):
    top = (index // 10000) * 10000
    sub = (index // 100) * 100
    return f"batch_{top:05d}/batch_{sub:05d}"


def split_name(name):
    for suffix in SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)], suffix
    return name, ""


def ensure_suno_jsonl():
    candidates = (
        Path("/cache/yue2_outputs/suno12w_index/suno_12w.jsonl"),
        Path("/cache/suno_12w/suno_12w.jsonl"),
        Path("/cache/yue2_retrain/suno_12w.jsonl"),
    )
    for path in candidates:
        if path.is_file() and path.stat().st_size > 0 and path.read_bytes()[:1] == b"{":
            step(f"jsonl_local {path}")
            return path
    import moxing as mox
    target = Path("/cache/yue2_retrain/suno_12w.jsonl") if Path("/cache").is_dir() else Path("suno_12w.jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    step("jsonl_copy_start")
    mox.file.copy(SUNO_JSONL, str(target))
    if not target.is_file() or target.read_bytes()[:1] != b"{":
        raise SystemExit(f"could not copy {SUNO_JSONL}")
    step(f"jsonl_bytes={target.stat().st_size}")
    return target


def list_kind(mox, kind):
    found = defaultdict(list)
    top = f"{OBS_ROOT}/{kind}"
    try:
        batches = list(mox.file.list_directory(top))
    except Exception as exc:
        step(f"list_fail kind={kind} error={type(exc).__name__}: {exc}")
        return found, False
    folders = 0
    files = 0
    for batch in sorted(entry_name(item) for item in batches):
        if not batch.startswith("batch_"):
            continue
        batch_uri = f"{top}/{batch}"
        try:
            subs = list(mox.file.list_directory(batch_uri))
        except Exception as exc:
            step(f"list_fail {kind}/{batch} error={type(exc).__name__}: {exc}")
            continue
        for sub in sorted(entry_name(item) for item in subs):
            if not sub.startswith("batch_"):
                continue
            sub_uri = f"{batch_uri}/{sub}"
            try:
                names = list(mox.file.list_directory(sub_uri))
            except Exception as exc:
                step(f"list_fail {kind}/{batch}/{sub} error={type(exc).__name__}: {exc}")
                continue
            folders += 1
            rel = f"{batch}/{sub}"
            for name in (entry_name(item) for item in names):
                if not name or name.endswith("/"):
                    continue
                ident, suffix = split_name(name)
                if not ident or not suffix:
                    continue
                found[ident].append((kind, rel, suffix, f"{kind}/{rel}/{name}"))
                files += 1
            if folders % 50 == 0:
                step(f"listed {kind} folders={folders} files={files}")
    step(f"listed {kind} folders={folders} files={files}")
    return found, True


def audit(chosen, by_kind):
    present = {}
    for kind, found in by_kind.items():
        for ident, rows in found.items():
            for item_kind, rel, suffix, path in rows:
                present.setdefault(ident, {}).setdefault(suffix, []).append((item_kind, rel, path))
    complete = []
    missing_songs = []
    missing_by_file = defaultdict(int)
    misplaced = []
    kind_of = {suffix: kind for kind, suffix in FILES}
    for index, row in enumerate(chosen):
        ident = f"{row['song_id']}_0"
        rel = batch_rel(index)
        have = present.get(ident, {})
        missing = []
        for kind, suffix in FILES:
            here = [item for item in have.get(suffix, []) if item[0] == kind and item[1] == rel]
            if not here:
                missing.append(f"{kind}/{rel}/{ident}{suffix}")
                missing_by_file[f"{kind}{suffix}"] += 1
        wrong = []
        for suffix, spots in have.items():
            for item_kind, found_rel, path in spots:
                if item_kind != kind_of.get(suffix) or found_rel != rel:
                    wrong.append(path)
        if wrong:
            misplaced.append((ident, rel, wrong[:4]))
        record = {
            "index": index,
            "song_id": row["song_id"],
            "track_index": 0,
            "style": row.get("style") or "",
            "sections": row.get("sections") or [],
            "batch": rel,
            "files": {f"{kind}{suffix}": f"{kind}/{rel}/{ident}{suffix}" for kind, suffix in FILES},
            "complete": not missing,
        }
        if missing:
            record["missing"] = missing
            missing_songs.append(ident)
        else:
            complete.append(ident)
        yield record, missing_songs, complete, missing_by_file, misplaced


def write_report(chosen, by_kind, readable, out_path, upload):
    missing_songs = []
    complete = []
    missing_by_file = defaultdict(int)
    misplaced = []
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for record, missing_songs, complete, missing_by_file, misplaced in audit(chosen, by_kind):
            handle.write(json.dumps(
                {key: record[key] for key in ("index", "song_id", "track_index", "style", "sections", "batch", "files", "complete")
                 if key in record} | ({"missing": record["missing"]} if "missing" in record else {}),
                ensure_ascii=False) + "\n")
    tmp.replace(out_path)
    expected_ids = {f"{row['song_id']}_0" for row in chosen}
    extra = []
    for kind, found in by_kind.items():
        for ident, rows in found.items():
            if ident not in expected_ids:
                extra.append(rows[0][3])
    step("")
    step("===== yue2_retrain OBS =====")
    step(f"位置 {OBS_ROOT}")
    step("OBS 上的資料夾是 audio、prompt、abc、token、latent、meta。沒有 jsonl 是原本的上傳方式，不是漏傳。")
    step(f"計畫 50000 首。檔案齊全 {len(complete)} 首。缺檔 {len(missing_songs)} 首。")
    if not all(readable.values()):
        failed = [kind for kind, ok in readable.items() if not ok]
        step("這些資料夾列不出來，缺檔數字可能偏高：" + "、".join(failed))
    step("每首應有 9 個檔：mp3、flac、prompt json、abc、semantic.npy、abc_tokens.npy、prefix.npy、latent npy、result.json。")
    if missing_by_file:
        step("缺檔按種類：")
        for name, count in sorted(missing_by_file.items(), key=lambda item: -item[1]):
            step(f"  {name}  缺 {count}")
    step(f"放錯 batch 資料夾的歌：{len(misplaced)}")
    for ident, rel, paths in misplaced[:8]:
        step(f"  {ident} 應在 {rel}，看到 {paths[0]}")
    step(f"不在這 50000 首名單裡的檔：{len(extra)}")
    for path in extra[:8]:
        step(f"  {path}")
    if missing_songs:
        step("缺檔的前 20 首：" + "、".join(missing_songs[:20]))
    step(f"jsonl 已寫到 {out_path}  （{out_path.stat().st_size} bytes，{TOTAL} 行）")
    step("每一行是 suno_12w 的 song_id、track_index、style、sections，加上 batch 和 9 個相對路徑。")
    if upload:
        import moxing as mox
        remote = f"{OBS_ROOT}/yue2_retrain.jsonl"
        step(f"jsonl_upload {remote}")
        mox.file.copy(str(out_path), remote)
        step("jsonl_upload_done")
    else:
        step("沒有上傳 jsonl（--no-upload）。")
    step("===== end =====")


def main():
    parser = argparse.ArgumentParser(description="Audit yue2_retrain on OBS and write yue2_retrain.jsonl")
    parser.add_argument("--no-upload", action="store_true", help="do not copy the jsonl back to OBS")
    parser.add_argument("--output", default="", help="local jsonl path")
    args = parser.parse_args()
    import moxing as mox
    source = ensure_suno_jsonl()
    chosen = choose_rows(source)
    step(f"plan_rows={len(chosen)} first={chosen[0]['song_id']}_0 last={chosen[-1]['song_id']}_0")
    by_kind = {}
    readable = {}
    for kind in KINDS:
        found, ok = list_kind(mox, kind)
        by_kind[kind] = found
        readable[kind] = ok
    if args.output:
        out_path = Path(args.output)
    elif Path("/cache").is_dir():
        out_path = Path("/cache/yue2_retrain/yue2_retrain.jsonl")
    else:
        out_path = Path("yue2_retrain.jsonl")
    write_report(chosen, by_kind, readable, out_path, upload=not args.no_upload)


if __name__ == "__main__":
    main()
