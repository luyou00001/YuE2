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
    else:
        files = [folder / name for name in which.split(",") if name.strip()]
    missing = [str(path) for path in files if not path.is_file()]
    if missing or not files:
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
    payload = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "epoch": 0,
               "models": models, "tracks": [item["key"] for item in models], "songs": songs}
    (out / "manifest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def one_track(pipe, model, adapter, plan, folder, key):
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
    audio = pipe.decode(pipe.synthesize(semantic))
    flac = folder / f"{key}.flac"
    sf.write(flac, audio, 48000, subtype="PCM_24")
    if not pairs.to_mp3(flac, target):
        raise RuntimeError("ffmpeg could not write the mp3")
    flac.unlink(missing_ok=True)
    np.save(folder / f"{key}.semantic.npy", np.asarray(semantic.tokens, dtype=np.int32))
    (folder / f"{key}.json").write_text(json.dumps({
        "seconds": round(len(audio) / 48000, 1), "truncated": bool(semantic.truncated),
        "tokens": len(semantic.tokens)}, ensure_ascii=False), encoding="utf-8")
    say(f"wrote {target}")


def main():
    folder = Path(os.environ["YUE2_CKPT"])
    files = chosen_files(folder)
    out = Path(os.environ.get("YUE2_LISTEN_OUT", str(pairs.DATA / "yue2_listen" / "train_steps")))
    out.mkdir(parents=True, exist_ok=True)
    jobs = pairs.select()
    limit = int(os.environ.get("YUE2_LISTEN_N", "2"))
    jobs = jobs[:max(1, limit)]
    if not jobs:
        raise SystemExit("重訓資料裡沒有可聽的歌。需要 /cache/yue2_retrain 的 prompt、abc 和 prefix。")
    songs = [{"order": job["order"], "id": job["id"], "style": ""} for job in jobs]
    pipe = pairs.make_pipe()
    model = pipe._load_model()
    adapters = [("base", None)]
    models = [{"key": "base", "name": "合併 L2", "note": "沒有這次的 LoRA"}]
    best_hold, best_key = None, None
    loaded = []
    for path in files:
        adapter = pairs.Adapter(model, path)
        key = f"s{int(adapter.step or 0)}"
        number = holdout_number(adapter)
        loaded.append((key, adapter, number))
        if number is not None and (best_hold is None or number < best_hold):
            best_hold, best_key = number, key
    for key, adapter, number in loaded:
        note = "這次訓練存下的權重"
        if key == best_key:
            note = "留出最低，目前最佳"
        item = {"key": key, "name": f"step {adapter.step}", "note": note}
        if number is not None:
            item["holdout"] = number
        models.append(item)
        adapters.append((key, adapter))
    write_manifest(out, songs, models)
    for job in jobs:
        song_dir = out / f"{job['order']:02d}_{job['id']}"
        song_dir.mkdir(parents=True, exist_ok=True)
        _rel, _request, plan = pairs.load_plan(pipe, job["id"])
        for key, adapter in adapters:
            one_track(pipe, model, adapter, plan, song_dir, key)
        write_manifest(out, songs, models)
    say(f"listen page files are in {out}")


if __name__ == "__main__":
    main()
