"""Measure the best holdout loss any student can reach on the generated songs.

The songs were sampled with temperature 1.0, top_p 0.95, top_k 100, repetition
penalty 1.2 over the last 50 codes, and MUSIC_END blocked for the first 200 codes. A
student that matches that sampler exactly reaches the sampler's own entropy, so the
mean entropy of the sampler distribution on the holdout is the floor for the
teacher-forced holdout loss that h200_llm_train.py reports. The base model's loss
minus that floor is the average KL from the sampler to the base model, which is all a
perfect fit could remove.

The sampler is rebuilt in the 32768 codes + MUSIC_END space and, for a few positions,
compared with yue2.sampling.distribution so the two cannot drift apart.

The base model runs in fp16 here (the generation ran in bf16), so a few tokens that
sat on a top-k or top-p edge can fall outside the rebuilt support; their rate is
reported and they are left out of the entropy.
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("YUE2_HOLDOUT", "100")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import h200_llm_train as T  # noqa: E402

import torch  # noqa: E402

GPU = T.env_int("YUE2_FLOOR_GPU", 4)
OUT = Path(os.environ.get("YUE2_FLOOR_OUT", str(T.DATA / "yue2_ckpts" / "floor")))
POS_CHUNK = T.env_int("YUE2_FLOOR_CHUNK", 512)


def sampler_rows(raw, codes, first, sampling, penalty=True, truncate=True):
    """Sampler distribution for positions first..first+n-1; raw is [n, 32769] fp32.

    penalty=False or truncate=False switches that part off, to see how much of the gap
    each part of the sampler accounts for."""
    from yue2.protocol import CODEC_SIZE
    n, width = raw.shape
    scores = raw.clone()
    steps = torch.arange(first, first + n, device=raw.device)
    scores[steps < sampling.min_tokens, CODEC_SIZE] = -torch.inf
    if penalty:
        window = sampling.penalty_window
        index = steps[:, None] - window + torch.arange(window, device=raw.device)[None]
        valid = index >= 0
        tokens = codes[index.clamp(min=0)]
        freq = torch.zeros_like(scores)
        freq.scatter_add_(1, tokens, valid.to(scores.dtype))
        alpha = sampling.repetition_penalty ** freq
        scores = torch.where(scores < 0, scores * alpha, scores / alpha)
    if sampling.temperature != 1:
        scores = scores / sampling.temperature
    if not truncate:
        return scores
    threshold = scores.topk(min(sampling.top_k, width)).values[..., -1, None]
    scores = scores.masked_fill(scores < threshold, -torch.inf)
    values, indices = scores.sort(descending=True)
    probabilities = values.softmax(-1)
    removed = probabilities.cumsum(-1) - probabilities > sampling.top_p
    removed[..., :1] = False
    values = values.masked_fill(removed, -torch.inf)
    return values.scatter(-1, indices, values)


def entropy_of(scores):
    logq = scores.log_softmax(-1)
    q = logq.exp()
    return -torch.where(q > 0, q * logq, torch.zeros_like(q)).sum(-1)


def reference_check(raw, codes, first, sampling, count):
    """Largest probability gap against yue2.sampling.distribution at a few positions."""
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE, MUSIC_END, VOCAB_SIZE
    from yue2.sampling import distribution
    mine = sampler_rows(raw, codes, first, sampling).softmax(-1)
    worst = 0.0
    for row in range(0, raw.shape[0], max(1, raw.shape[0] // 6)):
        step = first + row
        history = [int(code) + CODEC_OFFSET for code in codes[:step].tolist()]
        full = torch.full((1, VOCAB_SIZE), -torch.inf, device=raw.device)
        full[0, CODEC_OFFSET:CODEC_OFFSET + CODEC_SIZE] = raw[row, :CODEC_SIZE]
        full[0, MUSIC_END] = raw[row, CODEC_SIZE]
        ref = distribution(full, sampling, history, step, "semantic").softmax(-1)[0]
        ref = torch.cat([ref[CODEC_OFFSET:CODEC_OFFSET + CODEC_SIZE], ref[MUSIC_END:MUSIC_END + 1]])
        worst = max(worst, float((ref - mine[row]).abs().max()))
    return worst


def main():
    os.environ["CUDA_VISIBLE_DEVICES"] = str(GPU)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from yue2.modeling_yue2 import YuE2ForCausalLM
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE, MUSIC_END, GenerationConfig
    sampling = GenerationConfig().semantic
    torch.set_num_threads(1)
    started = time.perf_counter()
    songs = T.list_songs()
    _, holdout = T.split_songs(songs)
    T.step(f"floor songs={len(songs)} holdout={len(holdout)} sampling={sampling}")
    model = YuE2ForCausalLM.from_pretrained(T.MODEL, torch_dtype=torch.float16, low_cpu_mem_usage=True).cuda().eval()
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    lo, hi = CODEC_OFFSET, CODEC_OFFSET + CODEC_SIZE
    weight = torch.cat([model.lm_head.weight[lo:hi], model.lm_head.weight[MUSIC_END:MUSIC_END + 1]]).detach().clone()
    sums = defaultdict(lambda: defaultdict(float))
    counts = defaultdict(lambda: defaultdict(int))
    gap = None
    with torch.no_grad():
        for number, song in enumerate(holdout):
            ids, target, pos, count, ended = T.build(song)
            hidden = T.run_backbone(model, ids)[0, pos:pos + target.shape[0]]
            codes = target[:count]
            for first in range(0, hidden.shape[0], POS_CHUNK):
                piece = hidden[first:first + POS_CHUNK]
                goal = target[first:first + POS_CHUNK]
                raw = (piece.to(weight.dtype) @ weight.T).float()
                raw_nll = torch.nn.functional.cross_entropy(raw, goal, reduction="none")
                scores = sampler_rows(raw, codes, first, sampling)
                logq = scores.log_softmax(-1)
                entropy = entropy_of(scores)
                entropy_penalty_only = entropy_of(sampler_rows(raw, codes, first, sampling, truncate=False))
                entropy_truncate_only = entropy_of(sampler_rows(raw, codes, first, sampling, penalty=False))
                sample_nll = -logq.gather(1, goal[:, None])[:, 0]
                inside = torch.isfinite(sample_nll)
                if gap is None:
                    gap = reference_check(raw, codes, first, sampling, count)
                    T.step(f"reference_check max_prob_gap={gap:.2e}")
                positions = torch.arange(first, first + piece.shape[0], device=raw.device)
                is_end = positions >= count
                labels = [("all", torch.ones_like(is_end))]
                for name, low, high in T.BUCKETS:
                    labels.append((name, (positions >= low) & (positions < high) & ~is_end))
                labels.append(("end", is_end))
                for name, mask in labels:
                    pick = mask & inside
                    counts[name]["n"] += int(mask.sum())
                    counts[name]["inside"] += int(pick.sum())
                    sums[name]["raw"] += float(raw_nll[mask].sum())
                    sums[name]["raw_inside"] += float(raw_nll[pick].sum())
                    sums[name]["entropy"] += float(entropy[pick].sum())
                    sums[name]["entropy_penalty_only"] += float(entropy_penalty_only[pick].sum())
                    sums[name]["entropy_truncate_only"] += float(entropy_truncate_only[pick].sum())
                    sums[name]["sample"] += float(sample_nll[pick].sum())
            del hidden
            if (number + 1) % 10 == 0:
                T.step(f"floor songs_done={number + 1}/{len(holdout)} elapsed_s={time.perf_counter() - started:.0f}")
    result = {"reference_check_max_prob_gap": gap, "holdout_songs": len(holdout),
              "sampling": {key: getattr(sampling, key) for key in sampling.__dataclass_fields__}}
    for name in counts:
        n, inside = counts[name]["n"], counts[name]["inside"]
        if not n or not inside:
            continue
        result[name] = {
            "tokens": n,
            "outside_support_rate": 1 - inside / n,
            "base_loss": sums[name]["raw"] / n,
            "base_loss_on_supported": sums[name]["raw_inside"] / inside,
            "floor_entropy": sums[name]["entropy"] / inside,
            "floor_on_samples": sums[name]["sample"] / inside,
            "removable_gap": sums[name]["raw_inside"] / inside - sums[name]["entropy"] / inside,
            "floor_penalty_only": sums[name]["entropy_penalty_only"] / inside,
            "floor_truncate_only": sums[name]["entropy_truncate_only"] / inside,
        }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "floor.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, row in result.items():
        if isinstance(row, dict) and "floor_entropy" in row:
            T.step(f"floor {name}: base={row['base_loss']:.4f} floor_entropy={row['floor_entropy']:.4f} "
                   f"floor_on_samples={row['floor_on_samples']:.4f} gap={row['removable_gap']:.4f} "
                   f"penalty_only={row['floor_penalty_only']:.4f} truncate_only={row['floor_truncate_only']:.4f} "
                   f"outside={row['outside_support_rate']:.4%} tokens={row['tokens']}")
    T.step(f"floor done seconds={time.perf_counter() - started:.0f} saved={OUT / 'floor.json'}")


if __name__ == "__main__":
    main()
