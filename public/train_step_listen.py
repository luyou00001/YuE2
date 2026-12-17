"""Generate a few songs with saved training steps so the panel can play them side by side.

The base track is the merged checkpoint alone. Each adapter_step file is the same songs
with that step's LoRA and codec-row deltas on the semantic step only.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

import h200_listen_pairs as pairs  # noqa: E402


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def chosen_files(folder):
    which = os.environ.get("YUE2_STEPS", "all")
    if which == "all":
        files = sorted(folder.glob("adapter_step*.pt"))
    elif not which.strip():
        return []
    else:
        files = [folder / name for name in which.split(",") if name.strip()]
    missing = [str(path) for path in files if not path.is_file()]
    if missing or (which == "all" and not files):
        raise SystemExit("找不到權重: " + (", ".join(missing) or which))
    return files


def holdout_number(adapter):
    value = adapter.holdout
    if isinstance(value, dict):
        value = value.get("all")
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def write_manifest(out, songs, models):
    import fcntl
    path = out / "manifest.json"
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        current = json.loads(raw) if raw.strip() else {}
        by_key = {item["key"]: item for item in current.get("models") or []}
        for item in models:
            by_key[item["key"]] = item
        by_id = {item["id"]: item for item in current.get("songs") or []}
        for item in songs:
            by_id[item["id"]] = item
        def track_key(item):
            key = item["key"]
            if key == "base":
                return (0, 0)
            if str(key).startswith("s") and str(key)[1:].isdigit():
                return (1, int(str(key)[1:]))
            return (2, str(key))
        ordered = sorted(by_key.values(), key=track_key)
        payload = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "epoch": 0,
                   "models": ordered, "tracks": [item["key"] for item in ordered],
                   "songs": sorted(by_id.values(), key=lambda item: item.get("order") or 0)}
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2))
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def one_track(pipe, model, adapter, plan, folder, key, decoder="v9", nar=None):
    import numpy as np
    import soundfile as sf
    target = folder / f"{key}.mp3"
    if target.is_file():
        say(f"skip {folder.name} {key}")
        return
    if adapter is not None:
        adapter.on()
    try:
        semantic = pipe.generate_semantic(plan)
    finally:
        if adapter is not None:
            adapter.off()
    if nar is not None:
        nar.use("official" if decoder == "official" else "v9")
    audio = pipe.decode(pipe.synthesize(semantic))
    flac = folder / f"{key}.flac"
    sf.write(flac, audio, 48000, subtype="PCM_24")
    if not pairs.to_mp3(flac, target):
        raise RuntimeError("ffmpeg could not write the mp3")
    flac.unlink(missing_ok=True)
    tokens = np.asarray(semantic.tokens, dtype=np.int32)
    np.save(folder / f"{key}.semantic.npy", tokens)
    repeat = float((tokens[1:] == tokens[:-1]).mean()) if len(tokens) > 1 else 0.0
    (folder / f"{key}.json").write_text(json.dumps({
        "seconds": round(len(audio) / 48000, 1), "truncated": bool(semantic.truncated),
        "tokens": int(len(tokens)), "unique": int(len(set(tokens.tolist()))),
        "adjacent_repeat": round(repeat, 4), "seed": int(plan.request.seed)}, ensure_ascii=False), encoding="utf-8")
    say(f"wrote {target}")


def report_progress(out, done, total, label):
    import fcntl
    gpu = str(os.environ.get("YUE2_PAIR_GPU", "0"))
    path = out / "progress.json"
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        current = json.loads(raw) if raw.strip() else {}
        gpus = current.get("gpus") or {}
        gpus[gpu] = {"done": int(done), "total": int(total), "label": label}
        current["gpus"] = gpus
        current["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps(current, ensure_ascii=False))
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def assigned_work(jobs, files):
    """Pairs this process should generate. Empty YUE2_WORK means every song and every loaded step."""
    raw = os.environ.get("YUE2_WORK", "").strip()
    include_base = os.environ.get("YUE2_BASE", "1") != "0"
    if not raw:
        pairs_out = []
        for index in range(len(jobs)):
            if include_base:
                pairs_out.append((index, "base"))
            pairs_out.extend((index, path.name) for path in files)
        return pairs_out
    found = []
    for part in raw.split(","):
        if ":" not in part:
            continue
        index, track = part.split(":", 1)
        if index.isdigit() and int(index) < len(jobs):
            found.append((int(index), track))
    return found


def plan_for_seed(plan, seed):
    """Same score and prefix, with this weight's own sampling seed."""
    import dataclasses
    if seed in (None, ""):
        return plan
    return dataclasses.replace(plan, request=dataclasses.replace(plan.request, seed=int(seed)))


def song_request(item):
    from yue2.protocol import SongRequest
    abc = item.get("abc")
    if not isinstance(abc, str) or not abc.strip():
        abc = None
    return SongRequest(style=item["tags"], lyrics=item["lyrics"], cot="full",
                       seed=int(item["seed"]), id=item["id"], abc=abc)


def main_spec():
    """One score per song, then each selected weight samples semantic codes from that score."""
    spec = json.loads(Path(os.environ["YUE2_SPEC"]).read_text(encoding="utf-8"))
    out = Path(os.environ.get("YUE2_LISTEN_OUT", str(pairs.DATA / "yue2_listen" / "train_steps")))
    out.mkdir(parents=True, exist_ok=True)
    targets = spec.get("targets") or []
    by_key = {item["key"]: item for item in targets}
    custom = spec.get("songs") or []
    idents = spec.get("ids") or []
    if custom:
        jobs = [{"order": index + 1, "id": item["id"], "style": item.get("tags") or "", "custom": item}
                for index, item in enumerate(custom)]
    else:
        jobs = [{"order": index + 1, "id": ident, "style": "", "custom": None}
                for index, ident in enumerate(idents)]
    files = [Path(item["file"]) for item in targets if item.get("file")]
    work = assigned_work(jobs, files)
    if not work:
        raise SystemExit("這張卡沒有分配到歌曲")
    songs = [{"order": job["order"], "id": job["id"], "style": job.get("style") or "",
              "lyrics": str((job.get("custom") or {}).get("lyrics") or "")} for job in jobs]
    models = [{"key": item["key"], "name": item["name"], "note": item.get("note") or ""} for item in targets]
    write_manifest(out, songs, models)
    plans = {}
    pipe = model = nar = None
    current = None

    def ensure(path):
        nonlocal pipe, model, current, nar
        if current == path and pipe is not None:
            return
        pipe = pairs.make_pipe(path)
        model = pipe._load_model()
        current = path
        nar = None

    def decoder_for(which):
        nonlocal nar
        which = "official" if which == "official" else "v9"
        if which == "official" and nar is None:
            return
        if nar is None:
            try:
                import h200_listen_sets as sets
                nar = sets.Nar(model)
            except Exception as exc:
                say(f"v9 decoder unavailable, staying on the loaded NAR: {exc}")
                nar = False
        if nar:
            nar.use(which)

    report_progress(out, 0, len(work), "準備載入")
    planner = spec.get("planner") or (targets[0]["model"] if targets else "")
    owned = {index for index, _key in work}
    if custom and planner:
        ensure(planner)
        for index in sorted(owned):
            item = jobs[index]["custom"]
            plans[item["id"]] = pipe.plan(request=song_request(item))
            say(f"planned {item['id']} with {planner}")
    for done, (index, track) in enumerate(work):
        job = jobs[index]
        target = by_key.get(track)
        if target is None:
            raise SystemExit(f"找不到要比的權重 {track}")
        label = f"{job['id']} {target['name']}"
        report_progress(out, done, len(work), label)
        say(f"generate {label}")
        ensure(target["model"])
        if job["id"] not in plans:
            if job["custom"]:
                plans[job["id"]] = pipe.plan(request=song_request(job["custom"]))
            else:
                _rel, _request, plans[job["id"]] = pairs.load_plan(pipe, job["id"])
        weight = None
        if target["kind"] == "lora":
            weight = pairs.Adapter(model, target["file"],
                                   lora_scale=float(target.get("lora_scale", 1) or 1),
                                   codec_scale=float(target.get("codec_scale", 1) or 1))
        elif target["kind"] == "top":
            weight = pairs.LayerPatch(model, target["file"])
        song_dir = out / f"{job['order']:02d}_{job['id']}"
        song_dir.mkdir(parents=True, exist_ok=True)
        plan = plans[job["id"]]
        score = song_dir / "score.abc"
        if getattr(plan, "abc", None) and not score.is_file():
            score.write_text(plan.abc, encoding="utf-8")
        seeds = ((job.get("custom") or {}).get("seeds") or {})
        plan = plan_for_seed(plan, seeds.get(target["key"]))
        decoder_for(target.get("decoder") or "v9")
        one_track(pipe, model, weight, plan, song_dir, target["key"],
                  target.get("decoder") or "v9", nar if nar else None)
        write_manifest(out, songs, models)
    report_progress(out, len(work), len(work), "完成")
    say(f"listen page files are in {out}")


def main():
    if os.environ.get("YUE2_SPEC"):
        main_spec()
        return
    folder = Path(os.environ["YUE2_CKPT"])
    files = chosen_files(folder)
    out = Path(os.environ.get("YUE2_LISTEN_OUT", str(pairs.DATA / "yue2_listen" / "train_steps")))
    out.mkdir(parents=True, exist_ok=True)
    limit = max(1, int(os.environ.get("YUE2_LISTEN_N", "2")))
    raw_prompts = [part.strip() for part in os.environ.get("YUE2_PROMPTS", "").replace("\n", ",").split(",") if part.strip()]
    if raw_prompts:
        jobs = [{"order": index + 1, "id": ident} for index, ident in enumerate(raw_prompts[:limit])]
    else:
        jobs = pairs.select(limit)
    if not jobs:
        raise SystemExit("沒有可聽的歌。請填 prompt id，或準備 /cache/yue2_retrain 的 prompt、abc 和 prefix。")
    songs = [{"order": job["order"], "id": job["id"], "style": ""} for job in jobs]
    work = assigned_work(jobs, files)
    if not work:
        raise SystemExit("這張卡沒有分配到歌曲")
    by_file = {path.name: path for path in files}
    needed = []
    for _index, track in work:
        if track != "base" and track not in needed:
            needed.append(track)
    missing = [name for name in needed if name not in by_file]
    if missing:
        raise SystemExit("找不到權重: " + ", ".join(missing))
    pipe = pairs.make_pipe()
    model = pipe._load_model()
    adapters = {}
    models = []
    if any(track == "base" for _index, track in work):
        adapters["base"] = None
        models.append({"key": "base", "name": "合併 L2 基模", "note": "沒有這次的 LoRA"})
    best_hold, best_key = None, None
    loaded = []
    for name in needed:
        adapter = pairs.Adapter(model, by_file[name])
        key = f"s{int(adapter.step or 0)}"
        number = holdout_number(adapter)
        loaded.append((name, key, adapter, number))
        if number is not None and (best_hold is None or number < best_hold):
            best_hold, best_key = number, key
    owns_all = len(needed) == len(files)
    for _name, key, adapter, number in loaded:
        note = "留出最低，目前最佳" if owns_all and key == best_key else "這次訓練存下的權重"
        item = {"key": key, "name": f"step {adapter.step}", "note": note}
        if number is not None:
            item["holdout"] = number
        models.append(item)
        adapters[key] = adapter
        adapters[_name] = adapter
    write_manifest(out, songs, models)
    plans = {}
    report_progress(out, 0, len(work), "準備載入")
    for done, (index, track) in enumerate(work):
        job = jobs[index]
        label = f"{job['id']} {'基模' if track == 'base' else track}"
        report_progress(out, done, len(work), label)
        say(f"generate {label}")
        song_dir = out / f"{job['order']:02d}_{job['id']}"
        song_dir.mkdir(parents=True, exist_ok=True)
        if job["id"] not in plans:
            _rel, _request, plans[job["id"]] = pairs.load_plan(pipe, job["id"])
        key = "base" if track == "base" else track
        adapter = adapters[key]
        if key != "base":
            key = f"s{int(adapter.step or 0)}"
            adapter = adapters[key]
        one_track(pipe, model, adapter, plans[job["id"]], song_dir, key)
        write_manifest(out, songs, models)
    report_progress(out, len(work), len(work), "完成")
    say(f"listen page files are in {out}")


if __name__ == "__main__":
    main()
