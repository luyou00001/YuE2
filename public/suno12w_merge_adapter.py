#!/usr/bin/env python3
"""Merge one Suno full-song adapter into a copy of the base checkpoint.

The base directory is not modified. LoRA is added as scale * B @ A, with
scale = alpha / rank, the same product the trainer applies. The 32768 codec-row
deltas are added to the embedding and, when the head is untied, to lm_head.
Arithmetic is fp32. Saved weights stay fp16. No GPU.

The Suno run was started from the merged L2 checkpoint, so --base must be that
directory, not the original YuE2-3B. The result goes to a new directory.

  python public/suno12w_merge_adapter.py \
    --base=/cache/yue2_ckpts/llm-v9code-l2-merged \
    --adapter=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/llm-full-v100/adapter_step005001.pt \
    --dest=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/merged-step005001
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

NAMES = ("q_proj", "k_proj", "v_proj", "o_proj")
COPY_NAMES = (
    "qwen.tiktoken", "generation_config.json", "yue2_generation_config.json",
    "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
)


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def load_adapter(path):
    try:
        return torch.load(path, map_location="cpu", weights_only=False)
    except TypeError:
        return torch.load(path, map_location="cpu")


def lora_delta(A, B, scale):
    """Weight increment. A is (rank, in), B is (out, rank), matching the trainer."""
    return scale * (B.float() @ A.float())


def apply_adapter(model, payload):
    """Add the adapter into model. Returns the largest absolute change."""
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE
    scale = float(payload["alpha"]) / float(payload["rank"])
    lora = payload["lora"]
    biggest = 0.0
    with torch.no_grad():
        for index, layer in enumerate(model.model.layers):
            for name in NAMES:
                key_a = f"layer{index}.{name}.A"
                key_b = f"layer{index}.{name}.B"
                if key_a not in lora or key_b not in lora:
                    raise SystemExit(f"adapter is missing {key_a}")
                linear = getattr(layer.self_attn, name)
                delta = lora_delta(lora[key_a], lora[key_b], scale)
                if delta.shape != linear.weight.shape:
                    raise SystemExit(f"{key_a} delta {tuple(delta.shape)} != weight {tuple(linear.weight.shape)}")
                biggest = max(biggest, float(delta.abs().max()))
                linear.weight.copy_((linear.weight.float() + delta).to(dtype=linear.weight.dtype))
        lo = CODEC_OFFSET
        hi = CODEC_OFFSET + CODEC_SIZE
        embed = model.model.embed_tokens.weight
        head = model.lm_head.weight
        if hi > embed.shape[0] or hi > head.shape[0]:
            raise SystemExit("codec rows do not fit the vocab")
        codec_embed = payload["codec_embed"]
        codec_head = payload.get("codec_head")
        if codec_embed.shape != embed[lo:hi].shape:
            raise SystemExit(f"codec_embed {tuple(codec_embed.shape)} != {tuple(embed[lo:hi].shape)}")
        rows = [(embed, codec_embed, "embed")]
        if codec_head is not None:
            if codec_head.shape != head[lo:hi].shape:
                raise SystemExit(f"codec_head {tuple(codec_head.shape)} != {tuple(head[lo:hi].shape)}")
            rows.append((head, codec_head, "head"))
        for weight, extra, label in rows:
            piece = (weight[lo:hi].float() + extra.float()).to(dtype=weight.dtype)
            biggest = max(biggest, float(extra.float().abs().max()))
            weight[lo:hi].copy_(piece)
            say(f"{label} rows {lo}:{hi} extra_max={float(extra.float().abs().max()):.6f}")
    return scale, biggest


def copy_sidecars(base, dest):
    for name in COPY_NAMES:
        source = base / name
        if source.is_file():
            shutil.copy2(source, dest / name)
    for folder in ("assets", "licenses", "examples"):
        source = base / folder
        if source.is_dir() and not (dest / folder).exists():
            shutil.copytree(source, dest / folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="checkpoint the adapter was trained on")
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--dest", required=True, help="new directory; the base is left unchanged")
    parser.add_argument("--expect-step", type=int, default=5001)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    base = Path(args.base).resolve()
    adapter = Path(args.adapter).resolve()
    dest = Path(args.dest).resolve()
    if not (base / "config.json").is_file():
        raise SystemExit(f"base has no config.json: {base}")
    if not adapter.is_file():
        raise SystemExit(f"adapter not found: {adapter}")
    if dest == base or base in dest.parents:
        raise SystemExit("dest must be a new directory, not inside the base checkpoint")
    if dest.exists() and any(dest.iterdir()) and not args.overwrite:
        raise SystemExit(f"{dest} is not empty; pass --overwrite to replace the saved weights")
    payload = load_adapter(adapter)
    step = int(payload.get("step") or 0)
    if args.expect_step and step != args.expect_step:
        raise SystemExit(f"adapter step is {step}, expected {args.expect_step}")
    from yue2.modeling_yue2 import YuE2ForCausalLM
    say(f"load {base}")
    model = YuE2ForCausalLM.from_pretrained(base, torch_dtype=torch.float16, low_cpu_mem_usage=True)
    say(f"step={step} rank={payload.get('rank')} alpha={payload.get('alpha')}")
    scale, biggest = apply_adapter(model, payload)
    say(f"scale={scale} largest_abs_delta={biggest:.6f}")
    dest.mkdir(parents=True, exist_ok=True)
    say(f"save {dest}")
    model.save_pretrained(dest, safe_serialization=True)
    copy_sidecars(base, dest)
    info = {
        "source_model": str(base), "adapter": str(adapter), "step": step,
        "rank": int(payload["rank"]), "alpha": int(payload["alpha"]), "scale": scale,
        "formula": "W += scale * B @ A; embed[lo:hi] += codec_embed; lm_head[lo:hi] += codec_head",
        "holdout": (payload.get("holdout") or {}).get("all"),
        "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    (dest / "merge_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    say("merge_done " + json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
