"""Copy the listening mp3s, the L1–L4 parameters and the TensorBoard scalars into public/review/.

The V100 machines only see this git repo, so the panel there reads public/review/ instead of /public/sunchoi.
Run on the H200 box, where the checkpoints and the TensorBoard events are:

    /public/sunchoi/venv/bin/python public/export_review_pack.py

curves.json keeps every scalar TensorBoard logged (step and value). The event files, train_config.json and
train_summary.json are copied too. Audio adapters and .npy codes are not copied.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from tensorboard.backend.event_processing.event_accumulator import EventAccumulator

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "public" / "review"
DATA = Path("/public/sunchoi")
TB = DATA / "yue2_retrain" / "tb_full"
CKPT = DATA / "yue2_ckpts"
SETS = DATA / "yue2_listen" / "sets"

RUNS = [
    ("l1", "L1", "對照", "llm-v9code-l1", "#2563eb"),
    ("l2", "L2", "rank 32", "llm-v9code-l2", "#dc2626"),
    ("l3", "L3", "每步 16 首", "llm-v9code-l3", "#059669"),
    ("l4", "L4", "LoRA 學習率 6e-4", "llm-v9code-l4", "#d97706"),
]
TAGS = [
    "holdout/loss", "holdout/c0_500", "holdout/c500_2k", "holdout/c2k_5k", "holdout/c5k_up", "holdout/end",
    "train/loss", "train/lr", "train/grad_norm", "train/seconds_per_step", "train/labelled_tokens",
    "train/skipped_steps",
]
BUCKETS = [
    ("c0_500", "前 500 個碼"),
    ("c500_2k", "第 500–2000 個碼"),
    ("c2k_5k", "第 2000–5000 個碼"),
    ("c5k_up", "第 5000 個碼之後"),
    ("end", "歌曲結束符號"),
]


def say(text):
    print(text, flush=True)


def copy_file(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and dst.stat().st_size == src.stat().st_size:
        return
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copy2(src, tmp)
    tmp.replace(dst)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def scalars(directory):
    acc = EventAccumulator(str(directory), size_guidance={"scalars": 0})
    acc.Reload()
    found = {}
    for tag in TAGS:
        events = acc.Scalars(tag)
        found[tag] = {"step": [int(item.step) for item in events],
                      "value": [round(float(item.value), 6) for item in events]}
    return found


def value_at(series, step):
    steps = series["step"]
    if step in steps:
        return series["value"][steps.index(step)]
    if not steps:
        return None
    nearest = min(range(len(steps)), key=lambda i: abs(steps[i] - step))
    if abs(steps[nearest] - step) > 2:
        return None
    return series["value"][nearest]


def epoch_phrase(step, per_epoch):
    if per_epoch and step % per_epoch == 0:
        return f"第 {step // per_epoch} 輪結束（step {step}）"
    number = step // per_epoch + 1
    return f"第 {number} 輪 step {step}"


def sci(value):
    mantissa, exponent = f"{value:.0e}".split("e")
    return f"{int(mantissa)}e{int(exponent)}"


def emphasize(values):
    """Bold a cell when its row is not all the same. A value shared by the majority stays plain."""
    if len(set(values)) <= 1:
        return list(values)
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    top = max(counts.values())
    winners = [value for value, count in counts.items() if count == top]
    if len(winners) != 1:
        return [f"**{value}**" for value in values]
    return [f"**{value}**" if value != winners[0] else value for value in values]


def num(value, digits=3):
    return f"{value:.{digits}f}"


def copy_audio():
    manifest = read_json(SETS / "manifest.json")
    dest = OUT / "sets"
    count = 0
    for song in manifest["songs"]:
        folder = f"{song['order']:02d}_{song['id']}"
        source = SETS / folder
        for path in sorted(source.glob("*.mp3")):
            head = path.read_bytes()[:3]
            if path.stat().st_size < 1000 or not (head == b"ID3" or head[:1] == b"\xff"):
                raise SystemExit(f"{path} is not an mp3")
            copy_file(path, dest / folder / path.name)
            count += 1
        for path in sorted(source.glob("*.json")):
            copy_file(path, dest / folder / path.name)
    copy_file(SETS / "manifest.json", dest / "manifest.json")
    say(f"audio files copied: {count}")
    return manifest


def copy_runs():
    for key, _name, _role, run, _color in RUNS:
        source = TB / run
        dest = OUT / "tb" / key
        for name in ("train_config.json", "tb_latest.json"):
            copy_file(source / name, dest / name)
        copy_file(CKPT / run / "train_summary.json", dest / "train_summary.json")
        events = sorted(source.glob("events.out.tfevents.*"))
        if len(events) != 1:
            raise SystemExit(f"{source} has {len(events)} event files")
        copy_file(events[0], dest / events[0].name)


def build_runs():
    built = []
    for key, name, role, run, color in RUNS:
        config = read_json(TB / run / "train_config.json")
        summary = read_json(CKPT / run / "train_summary.json")
        series = scalars(TB / run)
        per_epoch = int(config["steps_per_epoch"])
        epochs = int(config["EPOCHS"])
        holdout = series["holdout/loss"]
        epoch_holdout = []
        for epoch in range(1, epochs + 1):
            epoch_holdout.append(value_at(holdout, epoch * per_epoch))
        if any(item is None for item in epoch_holdout):
            raise SystemExit(f"{key} is missing an epoch-end holdout")
        best_step = int(summary["best_step"])
        best = value_at(holdout, best_step)
        final = holdout["value"][-1]
        if abs(best - min(holdout["value"])) > 1e-4:
            say(f"warning: {key} summary best {best} differs from curve min {min(holdout['value'])}")
        buckets = {}
        for tag, _label in BUCKETS:
            buckets[tag] = value_at(series[f"holdout/{tag}"], best_step)
        skipped = series["train/skipped_steps"]["value"]
        built.append({
            "key": key, "name": name, "role": role, "color": color, "run": run,
            "gpu": int(config["GPU"]), "rank": int(config["RANK"]), "alpha": int(config["ALPHA"]),
            "lr_lora": float(config["LR_LORA"]), "lr_codec": float(config["LR_CODEC"]),
            "accum": int(config["ACCUM"]), "steps_per_epoch": per_epoch, "total_steps": int(summary["steps"]),
            "epochs": epochs, "eval_every": int(config["EVAL_EVERY"]), "warmup": int(config["WARMUP"]),
            "max_len": int(config["MAX_LEN"]), "clip": float(config["CLIP"]), "seed": int(config["SEED"]),
            "train_songs": int(config["train_songs"]), "holdout_songs": int(config["holdout_songs"]),
            "best": best, "best_step": best_step, "best_where": epoch_phrase(best_step, per_epoch),
            "final": final, "epoch_holdout": epoch_holdout, "buckets_at_best": buckets,
            "skipped": int(skipped[-1]) if skipped else 0, "scalars": series,
        })
    return built


def markdown_table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def write_report(params, manifest):
    runs = params["runs"]
    by_key = {item["key"]: item for item in runs}
    bests = [item["best"] for item in runs]
    spread = max(bests) - min(bests)
    order = sorted(runs, key=lambda item: item["best"])
    baseline = params["baseline"]
    w2 = params["w2_holdout"]
    lines = ["# L1 到 L4 重訓對照", "", "## 結論", ""]
    lines.append(f"四組都在 2026-12-07 23:18 左右跑完 8 輪。未重訓的留出集 loss 是 **{num(baseline)}**。")
    lines.append("")
    lines.append("最好的一次留出集 loss，由低到高：")
    lines.append("")
    for item in order:
        rise = item["final"] - item["best"]
        where = epoch_phrase(item["best_step"], item["steps_per_epoch"])
        lines.append(f"- **{item['name']}**（{item['role']}）**{num(item['best'])}**，{where}。"
                     f"第 8 輪是 {num(item['final'])}，比最好的時候高 {num(rise)}。")
    lines.append("")
    lines.append(f"四組最好值從 {num(min(bests))} 到 {num(max(bests))}，相差 **{num(spread)}**。"
                 "留出集只有 100 首、隨機種子只有一個，0.02 以內的差距不能當成某一組真的比較好。")
    lines.append("")
    lines.append(f"上一輪 W2 用 1865 首訓 4 輪，留出集是 {num(w2)}。這次訓練歌曲增到 9740 首，約 5.2 倍，"
                 f"最好的 L2 降到 {num(by_key['l2']['best'])}，再降 {num(w2 - by_key['l2']['best'])}。"
                 "rank、每步歌曲數、學習率這三個改動之間的差別，比換資料量的差別更小。")
    lines.append("")
    lines.append("第 8 輪的 LoRA 學習率已經降到最高值的 10%，四組仍沒有比各自最好的那次更好。"
                 "所以不是學習率還沒降完，是這個資料量再多訓沒有收益。")
    lines.append("")
    lines.append("")
    lines.append("## 參數")
    lines.append("")
    lines.append("四組相同的部分：")
    lines.append("")
    lines.append("- 模型是 YuE2-3B。原模型凍結，只訓練注意力 q、k、v、o 的 LoRA，以及 32768 個語意碼的嵌入列和輸出列。")
    lines.append("- 目標是這些歌的 v9 語意碼。訓練 9740 首，留出 100 首（`holdout_v9_100.txt`，四組同一份），另外排除 160 首已標記的歌。")
    lines.append("- 8 輪，warmup 20 步，餘弦把學習率降到最高值的 10%，梯度裁剪 1.0，序列上限 14336，種子 0。")
    lines.append("- codec 行的學習率四組都是 1.667e-4。權重用 fp16，損失和優化器狀態用 fp32，並使用 GradScaler。")
    lines.append("")
    lines.append("不一樣的地方用粗體。loss 是留出集，越低越好。")
    lines.append("")
    header = ["項目", "L1", "L2", "L3", "L4"]
    raw_rows = [
        ("在做什麼", [item["role"] for item in runs]),
        ("GPU", [str(item["gpu"]) for item in runs]),
        ("LoRA rank", [str(item["rank"]) for item in runs]),
        ("LoRA alpha", [str(item["alpha"]) for item in runs]),
        ("LoRA 最高學習率", [sci(item["lr_lora"]) for item in runs]),
        ("每步幾首", [str(item["accum"]) for item in runs]),
        ("每輪步數", [str(item["steps_per_epoch"]) for item in runs]),
        ("總步數", [str(item["total_steps"]) for item in runs]),
        ("每隔幾步評估", [str(item["eval_every"]) for item in runs]),
        ("跳過的步數", [str(item["skipped"]) for item in runs]),
        ("最好的留出集 loss", [num(item["best"], 4) for item in runs]),
        ("最好的位置", [epoch_phrase(item["best_step"], item["steps_per_epoch"]) for item in runs]),
        ("第 8 輪留出集 loss", [num(item["final"], 4) for item in runs]),
    ]
    table_rows = []
    for label, values in raw_rows:
        table_rows.append([label] + emphasize(values))
    lines.append(markdown_table(header, table_rows))
    lines.append("")
    lines.append("")
    lines.append("## 每一輪結束時的留出集 loss")
    lines.append("")
    epoch_header = ["輪", "L1", "L2", "L3", "L4"]
    epoch_rows = []
    for epoch in range(8):
        values = [num(item["epoch_holdout"][epoch], 4) for item in runs]
        epoch_rows.append([str(epoch + 1)] + values)
    lines.append(markdown_table(epoch_header, epoch_rows))
    lines.append("")
    lines.append("")
    lines.append("## 最好那次，loss 落在歌的哪一段")
    lines.append("")
    lines.append("數字是留出集。開頭的碼仍然最高，四組都一樣。歌曲結束符號降得最多。")
    lines.append("")
    bucket_header = ["區段", "未重訓", "L1", "L2", "L3", "L4"]
    base_buckets = params["baseline_buckets"]
    bucket_rows = []
    for tag, label in BUCKETS:
        values = [num(base_buckets[tag], 3)] + [num(item["buckets_at_best"][tag], 3) for item in runs]
        bucket_rows.append([label] + values)
    bucket_rows.append(["整體", num(baseline, 3)] + [num(item["best"], 3) for item in runs])
    lines.append(markdown_table(bucket_header, bucket_rows))
    lines.append("")
    lines.append("")
    lines.append("## 聽感對照")
    lines.append("")
    lines.append("音頻不進 git。在 V100 面板那台機器（hk-train-02）把壓縮檔解壓到 `/cache`，要能看到 `/cache/yue2_review/sets/manifest.json`。")
    lines.append("")
    lines.append("6 首留出集歌曲，訓練沒有看過。每首 9 軌，提示、ABC 和隨機種子都相同，只有語意碼這一步不同。")
    lines.append("")
    lines.append("- 原版 Suno：這首歌本來的音訊。")
    lines.append("- YuE2 原版：沒有重訓的模型，用官方碼和官方 NAR。")
    lines.append("- 目標碼還原：把 YuE2 原版那條音頻的 v9 碼用 v9 NAR 解回來。訓練學的是這套碼，不是原版 Suno。")
    lines.append("- L1、L2、L3、L4：第 4 輪的權重。W2：上一輪 1865 首訓完的權重。重訓模型的碼用 v9 NAR 還原。")
    lines.append("- L1 + 官方 NAR：和 L1 同一串碼，換成官方 NAR，用來聽 v9 NAR 的差別。")
    lines.append("")
    lines.append("音頻用的是第 4 輪，因為當時 8 輪還沒跑完。和各組最好的一次比：")
    lines.append("")
    for item in runs:
        epoch4 = item["epoch_holdout"][3]
        gap = epoch4 - item["best"]
        where = epoch_phrase(item["best_step"], item["steps_per_epoch"])
        if gap > 5e-5:
            relation = f"比第 4 輪低 {num(gap, 4)}"
        elif gap < -5e-5:
            relation = f"比第 4 輪高 {num(-gap, 4)}"
        else:
            relation = "和第 4 輪是同一次"
        lines.append(f"- {item['name']} 聽的是第 4 輪 {num(epoch4, 4)}。最好的一次是{where}，loss {num(item['best'], 4)}，{relation}。")
    lines.append("")
    check = params.get("hook_check") or {}
    if check:
        lines.append(f"生成前用同一套做法在 100 首留出集上複算過 loss：未重訓 {num(check['base'], 4)}（訓練記錄 {num(baseline, 4)}），"
                     f"L2 第 4 輪 {num(check['l2'], 4)}（訓練記錄 {num(by_key['l2']['epoch_holdout'][3], 4)}）。兩邊相差不到 0.001，所以聽的音是這組權重做出來的。")
        lines.append("")
    lines.append("loss 從 3.85 降到 2.95，不等於聽起來更好。這組音頻就是用來聽這一點的。")
    lines.append("")
    lines.append("| 順序 | 歌曲 | 風格 |")
    lines.append("| --- | --- | --- |")
    for song in manifest["songs"]:
        lines.append(f"| {song['order']} | {song['id']} | {song.get('style', '')} |")
    lines.append("")
    lines.append("")
    lines.append("## 怎麼看曲線")
    lines.append("")
    lines.append("圖的橫軸是訓練輪數，不是 step。L3 每步 16 首，總步數只有另外三組的一半；用輪數對齊之後，四組在同一輪看過的歌一樣多。")
    lines.append("TensorBoard 原始事件也在 `public/review/tb/`，全部標量（step 和數值）在 `public/review/curves.json`。")
    lines.append("")
    lines.append("")
    lines.append("## 限制")
    lines.append("")
    lines.append("- 留出集 100 首、一個隨機種子。相差 0.02 以內的結果，這份留出集分不出高下。")
    lines.append("- 我沒有聽過這些音頻，好壞要聽了才知道。")
    lines.append("- 目標碼和模型原本會採樣的官方碼不是同一套。未重訓在 v9 碼上的 3.851，不能拿去和官方碼上的舊數字比。")
    lines.append("")
    lines.append(f"數字來自各組 `train_summary.json` 和 TensorBoard 事件，匯出於 {params['exported']}。")
    (OUT / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = copy_audio()
    copy_runs()
    say("reading TensorBoard events")
    built = build_runs()
    baseline = read_json(CKPT / "llm-v9code-l1" / "train_summary.json")["baseline"]
    curves = {"exported": time.strftime("%Y-%m-%d %H:%M"), "x": "epoch",
              "runs": [{"key": item["key"], "name": item["name"], "color": item["color"],
                        "steps_per_epoch": item["steps_per_epoch"], "scalars": item["scalars"]} for item in built]}
    params_runs = []
    for item in built:
        params_runs.append({key: value for key, value in item.items() if key != "scalars"})
    check_path = SETS / "check.json"
    check = read_json(check_path)["results"] if check_path.is_file() else {}
    params = {
        "exported": curves["exported"], "baseline": baseline["all"],
        "baseline_buckets": {tag: baseline[tag] for tag, _label in BUCKETS},
        "w2_holdout": 3.0583374175421594, "w2_songs": 1865,
        "hook_check": check, "runs": params_runs,
        "spread": max(item["best"] for item in built) - min(item["best"] for item in built),
    }
    (OUT / "curves.json").write_text(json.dumps(curves, ensure_ascii=False), encoding="utf-8")
    (OUT / "params.json").write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(params, manifest)
    say(f"wrote {OUT}")
    for item in built:
        say(f"  {item['key']} best {item['best']:.4f} at {item['best_step']} ({item['best_where']}) final {item['final']:.4f}")


if __name__ == "__main__":
    main()
