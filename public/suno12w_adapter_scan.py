#!/usr/bin/env python3
"""Read-only scan of Suno adapter .pt files. No GPU.

Prints the LoRA increment after alpha/rank, and per-row codec norms so a few
blown code rows are not hidden by the full-matrix norm. Also reads curve.jsonl
and skip_not_finite lines when those files sit next to the checkpoints.

  python public/suno12w_adapter_scan.py /cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import torch


def load_payload(path):
    try:
        return torch.load(path, map_location="cpu", weights_only=False)
    except TypeError:
        return torch.load(path, map_location="cpu")


def holdout_of(payload):
    value = payload.get("holdout_baseline")
    if isinstance(value, dict):
        value = value.get("all")
    if value is None and isinstance(payload.get("holdout"), dict):
        value = payload["holdout"].get("all")
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def lora_stats(payload):
    """Actual weight increment scale * (B @ A), scale = alpha / rank."""
    scale = float(payload["alpha"]) / float(payload["rank"])
    lora = payload.get("lora") or {}
    fro2 = 0.0
    worst = 0.0
    worst_name = ""
    layers = 0
    bad = 0
    names = sorted({key[:-2] for key in lora if key.endswith(".A")})
    for name in names:
        left = lora.get(name + ".A")
        right = lora.get(name + ".B")
        if left is None or right is None:
            continue
        delta = scale * (right.float() @ left.float())
        if not torch.isfinite(delta).all():
            bad += int((~torch.isfinite(delta)).sum())
        fro2 += float(delta.float().pow(2).sum())
        peak = float(delta.abs().max()) if delta.numel() else 0.0
        layers += 1
        if peak >= worst:
            worst = peak
            worst_name = name
    return {"scale": scale, "layers": layers, "frobenius": math.sqrt(fro2),
            "max_abs": worst, "worst": worst_name, "nonfinite": bad}


def codec_stats(tensor):
    if tensor is None:
        return None
    values = tensor.detach().float()
    finite = torch.isfinite(values)
    row = values.norm(dim=1)
    row_finite = row[torch.isfinite(row)]
    p99 = float(torch.quantile(row_finite, 0.99)) if row_finite.numel() else None
    return {
        "rows": int(values.shape[0]),
        "l2": float(values[finite].norm()) if finite.any() else None,
        "max_abs": float(values[finite].abs().max()) if finite.any() else None,
        "row_p99": p99,
        "row_max": float(row_finite.max()) if row_finite.numel() else None,
        "nan": int(torch.isnan(values).sum()),
        "inf": int(torch.isinf(values).sum()),
    }


def find_adapters(root):
    root = Path(root)
    found = list(root.glob("adapter_step*.pt"))
    if not found:
        found = list(root.glob("*/adapter_step*.pt"))
    return sorted(found)


def curve_rows(path, start, end):
    rows = []
    if path is None or not Path(path).is_file():
        return rows
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        step = int(item.get("step") or 0)
        if start <= step <= end:
            rows.append(item)
    return rows


def skip_rows(path, start, end):
    found = []
    if path is None or not Path(path).is_file():
        return found
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if "skip_not_finite" not in line and "stop_not_finite" not in line:
            continue
        step = None
        for part in line.replace("=", " ").split():
            if part.isdigit() and start <= int(part) <= end:
                step = int(part)
                break
        if step is None and "step=" in line:
            raw = line.split("step=", 1)[1].split()[0]
            if raw.isdigit() and start <= int(raw) <= end:
                step = int(raw)
        if step is not None:
            found.append(line.strip())
    return found


def _num(text, key):
    value = text.get(key)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return f"{float(value):.4g}"
    return "-"


def main(argv):
    if len(argv) < 2:
        raise SystemExit("usage: suno12w_adapter_scan.py <run dir> [curve.jsonl] [train.log]")
    root = Path(argv[1])
    files = find_adapters(root)
    if not files:
        raise SystemExit(f"no adapter_step*.pt under {root}")
    curve = Path(argv[2]) if len(argv) > 2 else None
    if curve is None:
        for candidate in (root / "tb" / "curve.jsonl", root / "llm-full-v100" / "tb" / "curve.jsonl"):
            if candidate.is_file():
                curve = candidate
                break
    log = Path(argv[3]) if len(argv) > 3 else None
    print(f"dir {root} files {len(files)}")
    print("step  holdout  scale  lora_fro  lora_max  worst  embed_l2  embed_max  embed_row_p99  embed_row_max  head_row_p99  head_row_max  nan")
    for path in files:
        payload = load_payload(path)
        lora = lora_stats(payload)
        embed = codec_stats(payload.get("codec_embed"))
        head = codec_stats(payload.get("codec_head"))
        step = int(payload.get("step") or 0)
        held = holdout_of(payload)
        nan = (embed or {}).get("nan", 0) + (embed or {}).get("inf", 0) + (head or {}).get("nan", 0) + (head or {}).get("inf", 0) + lora["nonfinite"]

        def cell(stats, key):
            if not stats or stats.get(key) is None:
                return "-"
            return f"{stats[key]:.4g}"

        print(f"{step:5d}  {held if held is not None else '-'}  {lora['scale']:.4g}  {lora['frobenius']:.4g}  "
              f"{lora['max_abs']:.4g}  {lora['worst']}  {cell(embed, 'l2')}  {cell(embed, 'max_abs')}  "
              f"{cell(embed, 'row_p99')}  {cell(embed, 'row_max')}  {cell(head, 'row_p99')}  {cell(head, 'row_max')}  {nan}")
    rows = curve_rows(curve, 4000, 5515)
    print(f"curve {curve or 'missing'} points {len(rows)}")
    if rows:
        norms = [float(item["train/grad_norm"]) for item in rows if isinstance(item.get("train/grad_norm"), (int, float))]
        if norms:
            print(f"gnorm_4000_5515 min {min(norms):.4g} max {max(norms):.4g}")
        for item in rows:
            step = int(item.get("step") or 0)
            if step % 500 == 1 or step >= 5400 or step % 500 == 0:
                print(f"curve step={step} loss={_num(item, 'train/loss')} gnorm={_num(item, 'train/grad_norm')} lr={_num(item, 'train/lr')}")
    skips = skip_rows(log, 4000, 5515)
    print(f"log {log or 'missing'} skip_lines {len(skips)}")
    for line in skips:
        print(line)
    return 0


if __name__ == "__main__":
    main(sys.argv)
