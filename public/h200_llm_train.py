"""Fine-tune the YuE2-3B semantic LM on whole generated songs.

Each song is trained the way the sampler sees it: the exact saved prefix (prompt,
ABC, ABC_END, MUSIC_START) followed by every semantic code. The loss covers the
codes only, as a softmax over the 32768 codes plus MUSIC_END, which is the set the
sampler allows. MUSIC_END is a target only when the song really ended there.

Weights stay fp16. LoRA, the code-row deltas, the loss and the optimizer state stay
fp32 with a GradScaler. Each GPU packs YUE2_MICRO songs into one forward, with
per-layer checkpointing and a chunked loss, so two songs still fit a 32GB V100.
The same script runs on H200.

The target codes are the open-source v9 tokenizer's codes of the generated audio
(token/<id>.v9.npy, written by h200_v9_extract.py) when YUE2_CODES=v9, the default;
YUE2_CODES=sampled uses the codes the sampler drew (token/<id>.semantic.npy).

Data is read straight from the generation tree (audio/*.ok, token/, meta/), so the
V100 tree at /cache/yue2_retrain works with YUE2_DATA=/cache YUE2_TREE=/cache/yue2_retrain.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
TREE = Path(os.environ.get("YUE2_TREE", str(DATA / "yue2_retrain")))
MODEL = Path(os.environ.get("YUE2_MODEL", str(DATA / "yue2_files" / "YuE2-3B")))
CKPT = Path(os.environ.get("YUE2_CKPT", str(DATA / "yue2_ckpts" / "llm-full-r1")))
TB_DIR = Path(os.environ.get("YUE2_TB", str(TREE / "tb_full" / CKPT.name)))
PROGRESS = Path(os.environ.get("YUE2_PROGRESS", str(TREE / "progress.json")))


def env_int(name, default):
    return int(os.environ.get(name, default))


def env_float(name, default):
    return float(os.environ.get(name, default))


GPU = env_int("YUE2_TRAIN_GPU", 0)
MAX_LEN = env_int("YUE2_MAX_LEN", 14336)
HOLDOUT_N = env_int("YUE2_HOLDOUT", 500)
# Optional fixed holdout (one id per line) and an optional cap on the training songs, taken in sha256 order.
HOLDOUT_FILE = os.environ.get("YUE2_HOLDOUT_FILE", "")
TRAIN_LIMIT = int(os.environ.get("YUE2_TRAIN_LIMIT", "0"))
ACCUM = env_int("YUE2_ACCUM", 64)
MICRO = env_int("YUE2_MICRO", 4)
WORLD = env_int("YUE2_WORLD", 1)
DIST_RANK = env_int("YUE2_DIST_RANK", 0)
EPOCHS = env_int("YUE2_EPOCHS", 10)
# 0 keeps the original behaviour (init seed 0, epoch shuffle seed = epoch). Another value changes
# the LoRA init and the song order but never the holdout split, so runs stay comparable.
SEED = env_int("YUE2_SEED", 0)
EVAL_EVERY = env_int("YUE2_EVAL_EVERY", 500)
SAVE_EVERY = env_int("YUE2_SAVE_EVERY", 500)
SAVE_BEST = os.environ.get("YUE2_SAVE_BEST", "1") == "1"
# 1: at the end of every epoch also run the holdout eval and keep CKPT/adapter_epochNN.pt (about 550 MB each).
SAVE_EPOCHS = env_int("YUE2_SAVE_EPOCHS", 0)
PATIENCE = env_int("YUE2_PATIENCE", 5)
WARMUP = env_int("YUE2_WARMUP", 500)
RANK = env_int("YUE2_LORA_RANK", os.environ.get("YUE2_RANK") or 8)
ALPHA = env_int("YUE2_ALPHA", 16)
LR_LORA = env_float("YUE2_LR_LORA", 1e-4)
LR_CODEC = env_float("YUE2_LR_CODEC", 8e-5)
# 0 keeps the rank-8 attention LoRA. 8 trains the last 8 layers in full (attention and MLP).
TOP_LAYERS = env_int("YUE2_TOP_LAYERS", 0)
LR_LAYERS = env_float("YUE2_LR_LAYERS", 2e-5)
LR_FLOOR = env_float("YUE2_LR_FLOOR", 0.1)
CLIP = env_float("YUE2_CLIP", 1.0)
# One overflow skips that step and lowers the fp16 scale. This many in a row means the run is stuck.
NONFINITE_LIMIT = 8
CHUNK = env_int("YUE2_LOSS_CHUNK", 1024)
MEM_CAP_GIB = env_float("YUE2_MEM_CAP_GIB", 0)
SMOKE = os.environ.get("YUE2_SMOKE", "") == "1"
EVAL_ONLY = os.environ.get("YUE2_EVAL_ONLY", "") == "1"
OVERWRITE = os.environ.get("YUE2_OVERWRITE", "") == "1"
CODES = os.environ.get("YUE2_CODES", "v9")
if CODES not in ("v9", "sampled"):
    raise SystemExit("YUE2_CODES must be v9 or sampled")
# Songs listed here (one JSON object per line with an "id") are kept on disk but never trained or evaluated.
EXCLUDE = os.environ.get("YUE2_EXCLUDE", str(TREE / "v9_exclude.jsonl") if CODES == "v9" else "")
BUCKETS = (("c0_500", 0, 500), ("c500_2k", 500, 2000), ("c2k_5k", 2000, 5000), ("c5k_up", 5000, 10**9))

USE_CKPT = True


def step(text):
    if DIST_RANK != 0:
        return
    print(text, flush=True)


def trim_curve(path, keep_step):
    """Drop curve points after the resume checkpoint. The kept step stays."""
    file = Path(path)
    if not file.is_file():
        return 0
    kept, dropped = [], 0
    for line in file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if int(item.get("step") or 0) <= int(keep_step):
            kept.append(json.dumps(item, ensure_ascii=False))
        else:
            dropped += 1
    file.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
    return dropped


def best_holdout(path, keep_step, fallback):
    """Lowest holdout at or before keep_step. fallback is used when the curve has none."""
    best, at = float(fallback), 0
    file = Path(path)
    if not file.is_file():
        return best, at
    for line in file.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "holdout/loss" not in item or int(item.get("step") or 0) > int(keep_step):
            continue
        value = float(item["holdout/loss"])
        if at == 0 or value < best:
            best, at = value, int(item.get("step") or 0)
    return best, at


def write_tb(step_no, scalars, latest):
    TB_DIR.mkdir(parents=True, exist_ok=True)
    (TB_DIR / "tb_latest.json").write_text(
        json.dumps({"step": step_no, **latest}, ensure_ascii=False, indent=2), encoding="utf-8")
    point = {"step": step_no}
    for key, value in scalars.items():
        if isinstance(value, (int, float)) and math.isfinite(value):
            point[key] = round(float(value), 5)
    if len(point) > 1:
        with (TB_DIR / "curve.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(point) + "\n")
    try:
        from torch.utils.tensorboard import SummaryWriter
        writer = getattr(write_tb, "writer", None)
        if writer is None:
            writer = SummaryWriter(log_dir=str(TB_DIR))
            write_tb.writer = writer
        for key, value in scalars.items():
            if isinstance(value, (int, float)) and math.isfinite(value):
                writer.add_scalar(key, value, step_no)
        writer.flush()
    except Exception as exc:
        step(f"tb_skip {type(exc).__name__}")


def patch_progress(**fields):
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    with PROGRESS.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read()
        payload = json.loads(raw) if raw.strip() else {}
        payload.update(fields)
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2))
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


METRICS = {"epoch_holdout": {}}
RECENT_LOSS = []


def report_metrics(**fields):
    """Numbers for the panel, written into the progress file under "metrics". Never stops training."""
    try:
        METRICS.update(fields)
        METRICS["updated"] = round(time.time(), 1)
        patch_progress(metrics=METRICS)
    except Exception as exc:
        step(f"metrics_skip {type(exc).__name__}")


def excluded_ids():
    if not EXCLUDE or not Path(EXCLUDE).is_file():
        return set()
    return {json.loads(line)["id"] for line in Path(EXCLUDE).read_text(encoding="utf-8").splitlines() if line.strip()}


def list_songs():
    import numpy as np
    suno_jsonl = os.environ.get("YUE2_SUNO_JSONL", "").strip()
    if suno_jsonl:
        from suno12w_train_data import data_source, list_suno_songs, missing_abc_ids
        missing_path = os.environ.get("YUE2_SUNO_MISSING", "").strip() or str(ROOT / "suno12w_obs_missing.tsv")
        source = data_source()
        local_root = os.environ.get("YUE2_SUNO_LOCAL", "").strip()
        if source == "mox":
            local_root = ""
        elif not local_root:
            raise SystemExit("local read needs YUE2_SUNO_LOCAL, the directory that contains the jsonl, abc and sem.npy")
        songs, no_abc = list_suno_songs(
            suno_jsonl, missing_abc_ids(missing_path), local_root=local_root or None)
        kind = "suno_local" if local_root else "suno_obs"
        step(f"{kind} usable={len(songs)} no_abc={no_abc} songs_per_step={ACCUM} "
             f"songs_per_forward={MICRO} holdout={HOLDOUT_N} eval_every={EVAL_EVERY} "
             f"save_every={SAVE_EVERY} save_best={int(SAVE_BEST)} jsonl={suno_jsonl}"
             + (f" root={local_root}" if local_root else ""))
        return songs
    songs = []
    audio = TREE / "audio"
    skip = excluded_ids()
    step(f"exclude_file={EXCLUDE or 'none'} excluded_ids={len(skip)}")
    for marker in audio.rglob("*.ok"):
        ident = marker.name[:-3]
        if ident in skip:
            continue
        rel = marker.parent.relative_to(audio)
        prefix = TREE / "token" / rel / f"{ident}.prefix.npy"
        codes = TREE / "token" / rel / f"{ident}.{'v9' if CODES == 'v9' else 'semantic'}.npy"
        meta = TREE / "meta" / rel / f"{ident}.result.json"
        if not (prefix.is_file() and codes.is_file() and meta.is_file()):
            continue
        try:
            truncated = bool(json.loads(meta.read_text(encoding="utf-8"))["truncated"]["semantic"])
        except (KeyError, ValueError):
            continue
        plen = int(np.load(prefix, mmap_mode="r").shape[0])
        clen = int(np.load(codes, mmap_mode="r").shape[0])
        songs.append({"id": ident, "prefix": prefix, "codes": codes, "truncated": truncated,
                      "plen": plen, "clen": clen})
    songs.sort(key=lambda item: hashlib.sha256(item["id"].encode("utf-8")).hexdigest())
    return songs


def split_songs(songs):
    if HOLDOUT_FILE:
        # A fixed holdout (ids listed one per line) keeps runs on different data sizes comparable. Every
        # listed id must still be usable; a missing one stops the run instead of changing the metric.
        wanted = [line.strip() for line in Path(HOLDOUT_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        by_id = {item["id"]: item for item in songs}
        missing = [ident for ident in wanted if ident not in by_id]
        if missing:
            raise SystemExit(f"holdout file {HOLDOUT_FILE}: {len(missing)} of {len(wanted)} ids unusable, e.g. {missing[:3]}")
        keep = set(wanted)
        holdout = [item for item in songs if item["id"] in keep]
        train_all = [item for item in songs if item["id"] not in keep]
        step(f"holdout_file={HOLDOUT_FILE} holdout={len(holdout)} train_pool={len(train_all)}")
        return (train_all[:TRAIN_LIMIT] if TRAIN_LIMIT else train_all), holdout
    if TRAIN_LIMIT:
        raise SystemExit("YUE2_TRAIN_LIMIT needs YUE2_HOLDOUT_FILE so the holdout does not move")
    if not SMOKE:
        return songs[HOLDOUT_N:], songs[:HOLDOUT_N]
    longest = sorted(songs, key=lambda item: item["plen"] + item["clen"], reverse=True)[:2]
    rest = [item for item in songs if item not in longest]
    return longest + rest[2:4], rest[:2]


def suno_tokenizer():
    cached = getattr(suno_tokenizer, "value", None)
    if cached is None:
        from yue2.tokenization_yue2 import YuE2TextTokenizer
        cached = YuE2TextTokenizer.from_pretrained(MODEL)
        suno_tokenizer.value = cached
    return cached


def take_song(song, limit=None):
    """One training example, or None when an OBS song has no ABC or no codes."""
    from suno12w_train_data import SkipSong
    try:
        return build(song, limit)
    except SkipSong as exc:
        song["skip"] = str(exc) or song.get("skip") or song.get("id", "")
        return None
    except ValueError as exc:
        if song.get("source") not in ("suno_obs", "suno_local"):
            raise
        song["skip"] = str(exc)
        return None


def build(song, limit=None):
    import numpy as np
    from yue2.protocol import ABC_END, CODEC_OFFSET, CODEC_SIZE, EOD, MUSIC_START
    from suno12w_train_data import SkipSong, load_local_arrays, load_suno_arrays
    if song.get("source") == "suno_local":
        loaded = load_local_arrays(song, suno_tokenizer())
    elif song.get("source") == "suno_obs":
        loaded = load_suno_arrays(song, suno_tokenizer())
    else:
        loaded = None
    if song.get("source") in ("suno_local", "suno_obs"):
        if loaded is None:
            raise SkipSong(song.get("skip") or song["id"])
        prefix, codes = loaded
    else:
        prefix = np.load(song["prefix"], allow_pickle=False).astype(np.int64)
        codes = np.load(song["codes"], allow_pickle=False).astype(np.int64)
    if prefix.ndim != 1 or int(prefix[0]) != EOD or int(prefix[-1]) != MUSIC_START or int(prefix[-2]) != ABC_END:
        raise ValueError("saved prefix is not a generation prefix")
    if codes.ndim != 1 or int(codes.min()) < 0 or int(codes.max()) >= CODEC_SIZE:
        raise ValueError("semantic codes are outside 0..32767")
    count = int(codes.shape[0])
    ended = not song["truncated"]
    if limit is not None and count > limit:
        count, ended = limit, False
    if len(prefix) + count > MAX_LEN:
        count, ended = MAX_LEN - len(prefix), False
    if count < 32:
        raise ValueError("prefix leaves no room for codes")
    ids = np.concatenate([prefix, codes[:count] + CODEC_OFFSET])
    target = codes[:count]
    if ended:
        target = np.append(target, CODEC_SIZE)
    return (torch.from_numpy(ids)[None].cuda(), torch.from_numpy(target.astype(np.int64)).cuda(),
            len(prefix) - 1, count, ended)


def lora_type():
    class LoRALinear(nn.Module):
        def __init__(self, base):
            super().__init__()
            self.base = base
            self.scaling = ALPHA / RANK
            device = base.weight.device
            self.A = nn.Parameter(torch.zeros(RANK, base.in_features, dtype=torch.float32, device=device))
            self.B = nn.Parameter(torch.zeros(base.out_features, RANK, dtype=torch.float32, device=device))
            nn.init.kaiming_uniform_(self.A, a=5 ** 0.5)

        def forward(self, x):
            update = (x.float() @ self.A.T @ self.B.T) * self.scaling
            return self.base(x) + update.to(dtype=self.base.weight.dtype)

    return LoRALinear


def top_parameter_names(model, n_top):
    """Names of the AR weights in the last n_top layers. NAR copies stay frozen."""
    layers = model.model.layers
    if n_top <= 0 or n_top > len(layers):
        raise SystemExit(f"YUE2_TOP_LAYERS must be 1..{len(layers)}")
    start = len(layers) - n_top
    names = []
    for index, layer in enumerate(layers):
        if index < start:
            continue
        for part in ("input_layernorm", "self_attn", "post_attention_layernorm", "mlp"):
            module = getattr(layer, part)
            for name, _param in module.named_parameters():
                names.append(f"layer{index}.{part}.{name}")
    return names


def enable_top_layers(model, n_top):
    """Unfreeze the last n_top AR layers and keep their weights in fp32 for Adam."""
    wanted = set(top_parameter_names(model, n_top))
    named = {}
    for index, layer in enumerate(model.model.layers):
        for part in ("input_layernorm", "self_attn", "post_attention_layernorm", "mlp"):
            module = getattr(layer, part)
            for name, param in module.named_parameters():
                key = f"layer{index}.{part}.{name}"
                if key not in wanted:
                    continue
                param.data = param.data.float()
                param.requires_grad_(True)
                named[key] = param
    if set(named) != wanted:
        raise SystemExit("top-layer parameter names did not match the modules")
    return list(named.values()), named


def attach_lora(model):
    LoRALinear = lora_type()
    params, named = [], {}
    for index, layer in enumerate(model.model.layers):
        for name in ("q_proj", "k_proj", "v_proj", "o_proj"):
            wrapped = LoRALinear(getattr(layer.self_attn, name))
            setattr(layer.self_attn, name, wrapped)
            named[f"layer{index}.{name}.A"] = wrapped.A
            named[f"layer{index}.{name}.B"] = wrapped.B
            params.extend((wrapped.A, wrapped.B))
    return params, named


def enable_checkpointing(model):
    for layer in model.model.layers:
        original = layer.forward

        def wrapped(*args, _original=original, **kwargs):
            if USE_CKPT and torch.is_grad_enabled():
                return checkpoint(_original, *args, use_reentrant=False, preserve_rng_state=False, **kwargs)
            return _original(*args, **kwargs)

        layer.forward = wrapped


def batch_attention_mask(lengths, width, device):
    """True means that query may use that key. Padding cannot see the song, and keys stay causal.

    A padding query still attends to itself. A row that can see nothing makes the attention output nan.
    """
    index = torch.arange(width, device=device)
    lengths = torch.tensor(list(lengths), device=device)
    valid = index[None, :] < lengths[:, None]
    causal = index[None, :] <= index[:, None]
    same = index[None, :] == index[:, None]
    keep = (causal[None, :, :] & valid[:, None, :] & valid[:, :, None]) | same[None, :, :]
    return keep[:, None]


def run_backbone(model, ids, positions=None, attention_mask=None):
    if positions is None:
        positions = torch.arange(ids.shape[1], device=ids.device)[None]
    with torch.autocast("cuda", dtype=torch.float16):
        hidden, _ = model.model(
            input_ids=ids, position_ids=positions, use_cache=False, attention_mask=attention_mask)
    return hidden


def rows_loss(model, rows, weight, head):
    """Sum of token losses. One song keeps the unpadded causal path. Several songs share one forward."""
    if len(rows) == 1:
        ids, target, pos, count, ended = rows[0]
        hidden = run_backbone(model, ids)
        return loss_sum(hidden[0, pos:pos + target.shape[0]], target, weight, head)
    width = max(int(item[0].shape[1]) for item in rows)
    device = rows[0][0].device
    ids = torch.zeros(len(rows), width, dtype=torch.long, device=device)
    positions = torch.zeros(len(rows), width, dtype=torch.long, device=device)
    lengths = []
    for row, (song_ids, target, pos, count, ended) in enumerate(rows):
        length = int(song_ids.shape[1])
        lengths.append(length)
        ids[row, :length] = song_ids[0]
        positions[row, :length] = torch.arange(length, device=device)
    hidden = run_backbone(model, ids, positions, batch_attention_mask(lengths, width, device))
    total = None
    for row, (song_ids, target, pos, count, ended) in enumerate(rows):
        piece = loss_sum(hidden[row, pos:pos + target.shape[0]], target, weight, head)
        total = piece if total is None else total + piece
    return total


def head_piece(h, target, weight, head, reduction):
    from yue2.protocol import CODEC_SIZE
    base = (h.to(weight.dtype) @ weight.T).float()
    with torch.autocast("cuda", enabled=False):
        delta = h.float() @ head.T
    logits = torch.cat([base[:, :CODEC_SIZE] + delta, base[:, CODEC_SIZE:]], dim=1)
    return F.cross_entropy(logits, target, reduction=reduction)


def loss_sum(h, target, weight, head):
    total = h.new_zeros((), dtype=torch.float32)
    for start in range(0, h.shape[0], CHUNK):
        piece = (h[start:start + CHUNK], target[start:start + CHUNK], weight, head, "sum")
        if USE_CKPT and torch.is_grad_enabled():
            total = total + checkpoint(head_piece, *piece, use_reentrant=False, preserve_rng_state=False)
        else:
            total = total + head_piece(*piece)
    return total


def token_losses(h, target, weight, head):
    parts = [head_piece(h[start:start + CHUNK], target[start:start + CHUNK], weight, head, "none")
             for start in range(0, h.shape[0], CHUNK)]
    return torch.cat(parts)


def flop_log_line(rate):
    """Same line the old web job prints, including the doubled strftime time."""
    time_now = time.strftime(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()))
    return f"[{time_now}] throughput per GPU (TFLOP/s/GPU): {rate:.2f}"


def train_flops(model, rows):
    """Forward plus backward FLOPs of the AR path. The web job reads the printed rate."""
    cfg = model.config
    hidden = cfg.hidden_size
    layers = cfg.num_hidden_layers
    query = cfg.num_attention_heads * cfg.head_dim
    key = cfg.num_key_value_heads * cfg.head_dim
    per_token = (2 * hidden * (query + 2 * key + query) + 6 * hidden * cfg.intermediate_size) * layers
    attn = 4 * layers * cfg.num_attention_heads * cfg.head_dim
    head = 2 * hidden * 32769
    total = 0.0
    for ids, target, *_rest in rows:
        length = int(ids.shape[1])
        labelled = int(target.shape[0])
        total += length * per_token + attn * length * length + labelled * head
    return total * 3


def evaluate(model, songs, weight, head):
    """Every rank scores its own share, then the sums are added. Idle ranks were dropped while rank 0 worked alone."""
    mine = [song for index, song in enumerate(songs) if index % WORLD == DIST_RANK]
    sums, counts = defaultdict(float), defaultdict(int)
    print(f"eval_begin rank={DIST_RANK} songs={len(songs)} mine={len(mine)}", flush=True)
    skipped = 0
    with torch.no_grad():
        for index, song in enumerate(mine, 1):
            if index == 1 or index % 25 == 0 or index == len(mine):
                step(f"eval_progress rank={DIST_RANK} {index}/{len(mine)}")
            built = take_song(song)
            if built is None:
                skipped += 1
                if skipped <= 3:
                    step(f"eval_skip rank={DIST_RANK} id={song.get('id')} {song.get('skip', '')}")
                continue
            ids, target, pos, count, ended = built
            h = run_backbone(model, ids)[0, pos:pos + target.shape[0]]
            losses = token_losses(h, target, weight, head).float().cpu()
            codes = losses[:count]
            for name, low, high in BUCKETS:
                part = codes[low:high]
                sums[name] += float(part.sum())
                counts[name] += int(part.numel())
            sums["all"] += float(losses.sum())
            counts["all"] += int(losses.numel())
            if ended:
                sums["end"] += float(losses[-1])
                counts["end"] += 1
            del h
    names = [name for name, _, _ in BUCKETS] + ["all", "end"]
    merged_sums = {name: sync_sum(sums.get(name, 0.0)) for name in names}
    merged_counts = {name: sync_count(counts.get(name, 0)) for name in names}
    if not merged_counts["all"]:
        raise SystemExit(
            f"no usable songs in this eval set; skipped={sync_count(skipped)} of {len(songs)}")
    return {name: merged_sums[name] / merged_counts[name] for name in names if merged_counts[name]}


def snapshot(named, codec_embed, codec_head, tied, extra):
    return {
        "lora": {key: value.detach().float().cpu() for key, value in named.items()},
        "codec_embed": codec_embed.detach().float().cpu(),
        "codec_head": None if codec_head is None else codec_head.detach().float().cpu(),
        "tied": tied, "rank": RANK, "alpha": ALPHA, "max_len": MAX_LEN,
        "dtype": "float16", "recipe": "full-song", **extra,
    }


def save_atomic(path, payload):
    CKPT.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    torch.save(payload, temp)
    os.replace(temp, path)


def selfcheck(model, songs, weight, head, trainable, named):
    """Chunked restricted loss must equal the model's own logits, and checkpointing must not change grads."""
    global USE_CKPT
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE, MUSIC_END
    ids, target, pos, count, ended = build(songs[0], limit=300)
    with torch.no_grad():
        with torch.autocast("cuda", dtype=torch.float16):
            logits = model(input_ids=ids, use_cache=False).logits[0]
        part = logits[pos:pos + target.shape[0]].float()
        allowed = torch.cat([part[:, CODEC_OFFSET:CODEC_OFFSET + CODEC_SIZE], part[:, MUSIC_END:MUSIC_END + 1]], dim=1)
        reference = float(F.cross_entropy(allowed, target))
        mine = float(loss_sum(run_backbone(model, ids)[0, pos:pos + target.shape[0]], target, weight, head)) / target.shape[0]
    step(f"selfcheck loss reference={reference:.5f} mine={mine:.5f}")
    if abs(reference - mine) > 2e-3:
        raise SystemExit("selfcheck failed: chunked loss disagrees with the model logits")
    grads = {}
    for flag in (True, False):
        USE_CKPT = flag
        for param in trainable:
            param.grad = None
        h = run_backbone(model, ids)[0, pos:pos + target.shape[0]]
        (loss_sum(h, target, weight, head) / target.shape[0] * 1024).backward()
        grads[flag] = (float(head.grad.norm()) / 1024, float(named["layer27.o_proj.B"].grad.norm()) / 1024)
        del h
    USE_CKPT = True
    for param in trainable:
        param.grad = None
    step(f"selfcheck grads ckpt={grads[True]} plain={grads[False]}")
    for a, b in zip(grads[True], grads[False]):
        if b <= 0 or abs(a - b) / b > 3e-2:
            raise SystemExit("selfcheck failed: checkpointing changed the gradients")


def lr_factor(index, total):
    if index < WARMUP:
        return (index + 1) / WARMUP
    progress = (index - WARMUP) / max(1, total - WARMUP)
    return LR_FLOOR + (1 - LR_FLOOR) * 0.5 * (1 + math.cos(math.pi * min(1.0, progress)))


def init_dist():
    if WORLD <= 1:
        return
    import datetime as wall
    import torch.distributed as dist
    port = os.environ.get("YUE2_MASTER_PORT", "29531")
    # Local multi-GPU stays on this machine. The web launcher sets the real master host.
    master = os.environ.get("YUE2_MASTER_ADDR", "127.0.0.1")
    minutes = int(os.environ.get("YUE2_DIST_TIMEOUT_MIN", "3"))
    dist.init_process_group(
        backend="gloo", init_method=f"tcp://{master}:{port}",
        rank=DIST_RANK, world_size=WORLD, timeout=wall.timedelta(minutes=minutes))


def sync_count(value):
    if WORLD <= 1:
        return int(value)
    import torch.distributed as dist
    tensor = torch.tensor([int(value)], dtype=torch.long)
    dist.all_reduce(tensor, op=dist.ReduceOp.SUM)
    return int(tensor.item())


def sync_sum(value):
    if WORLD <= 1:
        return float(value)
    import torch.distributed as dist
    tensor = torch.tensor([float(value)])
    dist.all_reduce(tensor, op=dist.ReduceOp.SUM)
    return float(tensor.item())


def sync_grads(trainable):
    if WORLD <= 1:
        return
    import torch.distributed as dist
    for param in trainable:
        if param.grad is None:
            param.grad = torch.zeros_like(param)
        flat = param.grad.detach().float().cpu()
        dist.all_reduce(flat, op=dist.ReduceOp.SUM)
        param.grad.copy_(flat.to(device=param.grad.device, dtype=param.grad.dtype))


def sync_flag(flag):
    if WORLD <= 1:
        return bool(flag)
    import torch.distributed as dist
    tensor = torch.tensor([1 if flag else 0], dtype=torch.long)
    dist.broadcast(tensor, src=0)
    return bool(int(tensor.item()))


def sync_any(flag):
    """True on every rank when any rank's flag is true."""
    if WORLD <= 1:
        return bool(flag)
    import torch.distributed as dist
    tensor = torch.tensor([1 if flag else 0], dtype=torch.long)
    dist.all_reduce(tensor, op=dist.ReduceOp.MAX)
    return bool(int(tensor.item()))


def apply_or_skip_step(optimizer, scaler, loss, grad_norm):
    """Step the optimizer, or skip when this step's loss or gradient is not finite.

    unscale_ has already run. A skip calls update() so the scaler unlocks and, when the
    gradient overflowed, halves the fp16 scale. The weights stay where they were.
    Every rank must call this together.
    """
    bad = sync_any(not math.isfinite(loss) or not math.isfinite(grad_norm))
    before = float(scaler.get_scale())
    if bad:
        optimizer.zero_grad(set_to_none=True)
        scaler.update()
        return True, before, float(scaler.get_scale())
    scaler.step(optimizer)
    scaler.update()
    return False, before, float(scaler.get_scale())


def train():
    os.environ["CUDA_VISIBLE_DEVICES"] = str(GPU)
    print(f"train_start rank={DIST_RANK} world={WORLD} gpu={GPU}", flush=True)
    resume_name = os.environ.get("YUE2_RESUME", "").strip()
    init_name = os.environ.get("YUE2_INIT", "").strip()
    if init_name and resume_name:
        raise SystemExit("YUE2_INIT and YUE2_RESUME cannot both be set")
    if DIST_RANK == 0:
        if not resume_name:
            report_metrics(step=0, total=0, loss=None, batch=ACCUM, done=False)
        patch_progress(stage="準備", train_note=f"正在連接 {WORLD} 張卡", latency="尚未開始訓練。")
    try:
        init_dist()
    except Exception as exc:
        print(f"train_connect_failed rank={DIST_RANK} {type(exc).__name__}: {exc}", flush=True)
        raise
    print(f"train_connected rank={DIST_RANK}", flush=True)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from yue2.modeling_yue2 import YuE2ForCausalLM
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE, MUSIC_END
    if CKPT == MODEL or MODEL in CKPT.parents:
        raise SystemExit("refusing to write inside the base checkpoint")
    if (CKPT / "adapter.pt").exists() and not OVERWRITE and not resume_name:
        raise SystemExit(f"{CKPT}/adapter.pt exists; pick a new YUE2_CKPT or set YUE2_OVERWRITE=1")
    torch.set_num_threads(1)
    random.seed(SEED)
    torch.manual_seed(SEED)
    if MEM_CAP_GIB > 0:
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1.0, MEM_CAP_GIB * 2**30 / total))
        step(f"mem_cap_gib={MEM_CAP_GIB}")

    if DIST_RANK == 0:
        patch_progress(stage="統計歌曲", train_note="正在統計有 ABC 的歌", latency="尚未開始訓練。")
    songs = list_songs()
    train_songs, holdout = split_songs(songs)
    if len(train_songs) < 4 or not holdout:
        raise SystemExit(f"too few songs: train={len(train_songs)} holdout={len(holdout)}")
    code_tokens = sum(min(item["clen"], MAX_LEN - item["plen"]) for item in train_songs)
    cut = sum(1 for item in train_songs if item["plen"] + item["clen"] > MAX_LEN)
    step(f"code_source={CODES} songs={len(songs)} train={len(train_songs)} holdout={len(holdout)} max_len={MAX_LEN} "
         f"cut_by_max_len={cut} code_tokens_per_epoch={code_tokens}")
    steps_per_epoch = -(-len(train_songs) // ACCUM)
    total_steps = steps_per_epoch * EPOCHS
    config = {key: value for key, value in globals().items()
              if key.isupper() and isinstance(value, (int, float, str, bool))}
    config.update(train_songs=len(train_songs), holdout_songs=len(holdout), total_steps=total_steps,
                  steps_per_epoch=steps_per_epoch, code_tokens_per_epoch=code_tokens, model=str(MODEL))
    TB_DIR.mkdir(parents=True, exist_ok=True)
    (TB_DIR / "train_config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    patch_progress(stage="驗證訓練", train_seconds=0,
                   train_note=f"整首訓練載入中。訓練 {len(train_songs)} 首，留出 {len(holdout)} 首，共 {total_steps} 步。",
                   latency="整首訓練載入模型中。")

    started = time.perf_counter()
    model = YuE2ForCausalLM.from_pretrained(MODEL, torch_dtype=torch.float16, low_cpu_mem_usage=True).cuda()
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    if TOP_LAYERS:
        layer_params, named = enable_top_layers(model, TOP_LAYERS)
        step(f"top_layers last={TOP_LAYERS} params={len(layer_params)} lr={LR_LAYERS:g}")
    else:
        layer_params, named = attach_lora(model)
    hidden = model.config.hidden_size
    tied = model.model.embed_tokens.weight.data_ptr() == model.lm_head.weight.data_ptr()
    codec_embed = nn.Parameter(torch.zeros(CODEC_SIZE, hidden, device="cuda", dtype=torch.float32))
    codec_head = None if tied else nn.Parameter(torch.zeros(CODEC_SIZE, hidden, device="cuda", dtype=torch.float32))
    head = codec_embed if codec_head is None else codec_head
    lo, hi = CODEC_OFFSET, CODEC_OFFSET + CODEC_SIZE
    weight = torch.cat([model.lm_head.weight[lo:hi], model.lm_head.weight[MUSIC_END:MUSIC_END + 1]]).detach().clone()

    def embed_hook(module, inputs, output):
        ids = inputs[0]
        mask = ((ids >= lo) & (ids < hi)).unsqueeze(-1)
        extra = codec_embed[(ids - lo).clamp(0, CODEC_SIZE - 1)]
        return output + extra.to(output.dtype) * mask

    model.model.embed_tokens.register_forward_hook(embed_hook)
    enable_checkpointing(model)
    codec_params = [codec_embed] + ([] if codec_head is None else [codec_head])
    trainable = layer_params + codec_params
    layer_lr = LR_LAYERS if TOP_LAYERS else LR_LORA
    optimizer = torch.optim.AdamW(
        [{"params": layer_params, "lr": layer_lr, "base": layer_lr},
         {"params": codec_params, "lr": LR_CODEC, "base": LR_CODEC}], weight_decay=0.0)

    def current_snapshot(extra):
        if TOP_LAYERS:
            return {
                "recipe": "top-layers", "top_layers": TOP_LAYERS,
                "layers": {key: value.detach().float().cpu() for key, value in named.items()},
                "codec_embed": codec_embed.detach().float().cpu(),
                "codec_head": None if codec_head is None else codec_head.detach().float().cpu(),
                "tied": tied, "max_len": MAX_LEN, "dtype": "float32", **extra,
            }
        return snapshot(named, codec_embed, codec_head, tied, extra)
    scaler = torch.amp.GradScaler("cuda")
    resume_step = 0
    init_info = None
    load_name = resume_name or init_name
    if load_name:
        resume_from = os.environ.get("YUE2_RESUME_FROM", "").strip() or os.environ.get("YUE2_INIT_FROM", "").strip()
        resume_path = (Path(resume_from) if resume_from else CKPT) / Path(load_name).name
        if resume_path.name != load_name or not resume_path.is_file():
            raise SystemExit(f"adapter file missing: {load_name}")
        payload = torch.load(resume_path, map_location="cpu")
        if int(payload.get("max_len", MAX_LEN)) != MAX_LEN:
            raise SystemExit(f"adapter max_len={payload.get('max_len')} does not match this launch")
        if TOP_LAYERS:
            if payload.get("recipe") != "top-layers" or int(payload.get("top_layers", 0)) != TOP_LAYERS:
                raise SystemExit("adapter file is not a top-layers checkpoint for this width")
            missing = [key for key in named if key not in payload.get("layers", {})]
            if missing:
                raise SystemExit(f"adapter checkpoint is missing layer weights, e.g. {missing[:3]}")
            source = payload["layers"]
        else:
            if int(payload.get("rank", RANK)) != RANK or int(payload.get("alpha", ALPHA)) != ALPHA:
                raise SystemExit(
                    f"adapter checkpoint rank={payload.get('rank')} alpha={payload.get('alpha')} does not match this launch")
            missing = [key for key in named if key not in payload.get("lora", {})]
            if missing:
                raise SystemExit(f"adapter checkpoint is missing LoRA weights, e.g. {missing[:3]}")
            source = payload["lora"]
        with torch.no_grad():
            for key, param in named.items():
                param.copy_(source[key].to(device=param.device, dtype=param.dtype))
            codec_embed.copy_(payload["codec_embed"].to(device=codec_embed.device, dtype=codec_embed.dtype))
            if codec_head is not None and payload.get("codec_head") is not None:
                codec_head.copy_(payload["codec_head"].to(device=codec_head.device, dtype=codec_head.dtype))
        loaded_step = int(payload.get("step") or 0)
        source_hold = payload.get("holdout_baseline")
        if isinstance(source_hold, dict):
            source_hold = source_hold.get("all")
        if source_hold is None and isinstance(payload.get("holdout"), dict):
            source_hold = payload["holdout"].get("all")
        if init_name:
            init_info = {"file": resume_path.name, "step": loaded_step,
                         "holdout": None if source_hold is None else float(source_hold)}
            step(f"init file={resume_path.name} source_step={loaded_step} "
                 f"source_holdout={init_info['holdout']} "
                 f"schedule lr_lora={LR_LORA:g} lr_codec={LR_CODEC:g} warmup={WARMUP} "
                 f"epochs={EPOCHS} total_steps={total_steps} rank={RANK} alpha={ALPHA}")
            step("init keeps a new Adam state and starts the step counter at 0, so warmup runs")
        else:
            resume_step = loaded_step
            if resume_step <= 0 or resume_step >= total_steps:
                raise SystemExit(f"resume step {resume_step} is outside 1..{total_steps - 1}")
            step(f"resume file={resume_path.name} step={resume_step} next={resume_step + 1}")
    model.eval()
    if DIST_RANK == 0 and SMOKE and not resume_step and not TOP_LAYERS:
        selfcheck(model, train_songs, weight, head, trainable, named)
    if resume_step:
        baseline_value = payload.get("holdout_baseline")
        if isinstance(baseline_value, dict):
            baseline_value = baseline_value.get("all")
        if baseline_value is None and isinstance(payload.get("holdout"), dict):
            baseline_value = payload["holdout"].get("all")
        baseline = {"all": float(baseline_value or 0.0)}
        if DIST_RANK == 0:
            dropped = trim_curve(TB_DIR / "curve.jsonl", resume_step)
            hold_best, best_step = best_holdout(TB_DIR / "curve.jsonl", resume_step, baseline["all"])
            step(f"resume trimmed {dropped} curve points after step {resume_step}")
            report_metrics(step=resume_step, total=total_steps, epochs=EPOCHS, epoch=1, loss=None, lr=LR_LORA,
                           skipped=0, step_s=0.0, elapsed=0.0, base=baseline["all"], latest=baseline["all"],
                           best=hold_best if best_step else None, done=False, usable=len(songs), batch=ACCUM)
            patch_progress(stage="驗證訓練",
                           train_note=f"從第 {resume_step} 步續訓，下一更新是第 {resume_step + 1} 步。",
                           latency="權重已載入，接著原先的歌曲順序。")
        else:
            hold_best, best_step = baseline["all"], 0
    else:
        if DIST_RANK == 0:
            patch_progress(stage="留出評估", train_note=f"正在算留出 {len(holdout)} 首，{WORLD} 張卡一起算。",
                           latency="留出評估進行中。")
        baseline = evaluate(model, holdout, weight, head)
        if DIST_RANK == 0:
            step(f"baseline holdout={baseline['all']:.4f} " + " ".join(f"{k}={v:.4f}" for k, v in baseline.items() if k != "all")
                 + f" load_eval_s={time.perf_counter() - started:.1f}")
            if init_info is not None:
                step(f"step0 holdout={baseline['all']:.4f} source_holdout={init_info['holdout']} "
                     f"source_step={init_info['step']} lr_lora={LR_LORA:g} lr_codec={LR_CODEC:g}")
            write_tb(0, {"holdout/loss": baseline["all"], **{f"holdout/{k}": v for k, v in baseline.items() if k != "all"}},
                     {"holdout_baseline": baseline["all"]})
            report_metrics(step=0, total=total_steps, epochs=EPOCHS, epoch=1, loss=None, lr=LR_LORA, skipped=0, step_s=0.0,
                           elapsed=0.0, base=baseline["all"], latest=baseline["all"], best=None, done=False,
                           usable=len(songs), batch=ACCUM)
        hold_best, best_step = baseline["all"], 0
    if WORLD > 1:
        import torch.distributed as dist
        dist.barrier()
    step(f"peak_gb_before_training={torch.cuda.max_memory_allocated() / 2**30:.1f} "
         f"static_gb={torch.cuda.memory_allocated() / 2**30:.1f}")
    if EVAL_ONLY:
        step("eval_only done")
        return
    torch.cuda.reset_peak_memory_stats()
    bad_evals = 0
    history = [(0, baseline["all"])]
    held_last, held_step = baseline, 0
    if resume_step and isinstance(payload.get("holdout"), dict):
        held_last, held_step = payload["holdout"], resume_step
    train_started = time.perf_counter()
    step_no = 0
    skipped = 0
    bad_steps = 0
    stop = False
    model.train()
    for epoch in range(EPOCHS):
        order = list(range(len(train_songs)))
        random.Random(epoch if SEED == 0 else SEED * 1000 + epoch).shuffle(order)
        for start in range(0, len(order), ACCUM):
            if step_no < resume_step:
                step_no += 1
                continue
            step_t0 = time.perf_counter()
            group = [train_songs[index] for index in order[start:start + ACCUM]]
            mine = [song for index, song in enumerate(group) if index % WORLD == DIST_RANK]
            factor = lr_factor(step_no, total_steps)
            for item in optimizer.param_groups:
                item["lr"] = item["base"] * factor
            built = [item for item in (take_song(song) for song in mine) if item is not None]
            labelled = sync_count(sum(int(item[1].shape[0]) for item in built))
            if labelled == 0:
                continue
            optimizer.zero_grad(set_to_none=True)
            running = 0.0
            compute_ms = 0.0
            if built:
                start_event = torch.cuda.Event(enable_timing=True)
                end_event = torch.cuda.Event(enable_timing=True)
                start_event.record()
                for offset in range(0, len(built), MICRO):
                    total_loss = rows_loss(model, built[offset:offset + MICRO], weight, head)
                    scaler.scale(total_loss / labelled).backward()
                    running += float(total_loss.detach())
                    del total_loss
                end_event.record()
            else:
                scaler.scale((trainable[0] * 0).sum()).backward()
            sync_grads(trainable)
            running = sync_sum(running)
            scaler.unscale_(optimizer)
            grad_norm = float(torch.nn.utils.clip_grad_norm_(trainable, CLIP))
            loss = running / labelled
            skipped_step, scale_before, scale_after = apply_or_skip_step(
                optimizer, scaler, loss, grad_norm)
            if skipped_step:
                skipped += 1
                bad_steps += 1
            else:
                bad_steps = 0
                if scale_after < scale_before:
                    skipped += 1
            step_no += 1
            this_s = time.perf_counter() - step_t0
            if built:
                end_event.synchronize()
                compute_ms = start_event.elapsed_time(end_event)
            flops = train_flops(model, built) if built else 0.0
            rate = (flops / 1e12) / compute_ms * 1000 if compute_ms else 0.0
            elapsed = time.perf_counter() - train_started
            if math.isfinite(loss):
                RECENT_LOSS.append(loss)
                del RECENT_LOSS[:-10]
            if DIST_RANK == 0:
                recent = sum(RECENT_LOSS) / len(RECENT_LOSS) if RECENT_LOSS else loss
                report_metrics(step=step_no, total=total_steps, epoch=epoch + 1, loss=recent,
                               lr=optimizer.param_groups[0]["lr"], step_s=elapsed / step_no, last_s=this_s,
                               elapsed=elapsed, usable=len(songs), batch=ACCUM)
                step(f"step={step_no}/{total_steps} loss={loss:.4f} lr={optimizer.param_groups[0]['lr']:.2e} "
                     f"gnorm={grad_norm:.2f} step_s={this_s:.2f} avg_s={elapsed / step_no:.2f} "
                     f"songs={ACCUM} tokens={labelled} peak_gb={torch.cuda.max_memory_allocated() / 2**30:.1f}")
                step(flop_log_line(rate))
                write_tb(step_no, {"train/loss": loss, "train/lr": optimizer.param_groups[0]["lr"],
                                   "train/grad_norm": grad_norm, "train/seconds_per_step": this_s,
                                   "train/labelled_tokens": labelled},
                         {"loss": loss, "holdout_best": hold_best, "best_step": best_step})
                patch_progress(
                    stage="驗證訓練",
                    train_note=(f"第 {step_no}/{total_steps} 步，損失 {loss:.4f}，本步 {this_s:.1f} 秒，"
                                f"可用 {len(songs)} 首，每步 {ACCUM} 首、每次前向 {MICRO} 首，"
                                f"留出起點 {baseline['all']:.4f}，目前最佳 {hold_best:.4f}"),
                    latency=f"訓練已跑 {elapsed / 60:.1f} 分，本步 {this_s:.1f} 秒，平均每步 {elapsed / step_no:.1f} 秒。")
            if skipped_step:
                step(f"skip_not_finite step={step_no} loss={loss} gnorm={grad_norm} "
                     f"scale={scale_before:.4g}->{scale_after:.4g} consecutive={bad_steps}")
                if bad_steps >= NONFINITE_LIMIT:
                    step(f"stop_not_finite step={step_no} loss={loss} gnorm={grad_norm} consecutive={bad_steps}")
                    raise SystemExit(
                        f"training stuck: {bad_steps} consecutive non-finite steps at step {step_no}")
            last = step_no >= total_steps
            epoch_end = start + ACCUM >= len(order)
            due = (EVAL_EVERY > 0 and step_no % EVAL_EVERY == 0) or last or (SAVE_EPOCHS and epoch_end)
            if due:
                model.eval()
                held = evaluate(model, holdout, weight, head)
                model.train()
            if DIST_RANK == 0 and due:
                held_last, held_step = held, step_no
                history.append((step_no, held["all"]))
                step(f"eval step={step_no} holdout={held['all']:.4f} " +
                     " ".join(f"{k}={v:.4f}" for k, v in held.items() if k != "all"))
                write_tb(step_no, {"holdout/loss": held["all"], **{f"holdout/{k}": v for k, v in held.items() if k != "all"}},
                         {"loss": loss, "holdout": held["all"], "holdout_best": min(hold_best, held["all"])})
                if held["all"] < hold_best:
                    hold_best, best_step, bad_evals = held["all"], step_no, 0
                    if SAVE_BEST:
                        save_atomic(CKPT / "adapter_best.pt", current_snapshot({
                            "step": step_no, "holdout": held, "holdout_baseline": baseline}))
                        step(f"saved_best step={step_no} holdout={hold_best:.4f}")
                    else:
                        step(f"holdout_best step={step_no} holdout={hold_best:.4f}")
                else:
                    bad_evals += 1
                    if SAVE_BEST and not TOP_LAYERS and bad_evals >= PATIENCE:
                        step(f"early_stop step={step_no} best={hold_best:.4f}@{best_step}")
                        stop = True
                report_metrics(latest=held["all"], best=hold_best if best_step else None, usable=len(songs), batch=ACCUM)
            stop = sync_flag(stop)
            if DIST_RANK == 0 and SAVE_EVERY > 0 and step_no % SAVE_EVERY == 1:
                try:
                    save_atomic(CKPT / f"adapter_step{step_no:06d}.pt", current_snapshot({
                        "step": step_no, "holdout": held_last, "holdout_baseline": baseline}))
                    step(f"saved_step step={step_no} path=adapter_step{step_no:06d}.pt")
                except Exception as exc:
                    step(f"step_save_failed step={step_no} {type(exc).__name__}: {exc}")
            if DIST_RANK == 0 and SAVE_EPOCHS and epoch_end:
                try:
                    save_atomic(CKPT / f"adapter_epoch{epoch + 1:02d}.pt", current_snapshot({
                        "step": step_no, "epoch": epoch + 1, "holdout": held_last, "holdout_baseline": baseline}))
                    step(f"saved_epoch epoch={epoch + 1} step={step_no} holdout={held_last['all']:.4f}")
                    METRICS["epoch_holdout"][str(epoch + 1)] = held_last["all"]
                    report_metrics()
                except Exception as exc:  # a full disk must not end a long run
                    step(f"epoch_save_failed epoch={epoch + 1} {type(exc).__name__}: {exc}")
            if stop or last:
                break
        if stop:
            break
    if sync_flag(held_step != step_no):
        model.eval()
        final = evaluate(model, holdout, weight, head)
    elif DIST_RANK == 0:
        final = held_last
    if DIST_RANK != 0:
        return
    seconds = time.perf_counter() - train_started
    save_atomic(CKPT / "adapter.pt", current_snapshot({
        "step": step_no, "holdout": final, "holdout_baseline": baseline, "best_step": best_step,
        "holdout_best": hold_best, "history": history}))
    summary = {"baseline": baseline, "final": final, "best": hold_best, "best_step": best_step, "steps": step_no,
               "seconds": round(seconds, 1), "skipped_steps": skipped, "history": history, "config": config,
               "peak_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2)}
    (CKPT / "train_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    note = (f"整首訓練完成。訓練 {len(train_songs)} 首，留出 {len(holdout)} 首。"
            f"留出損失起點 {baseline['all']:.4f}，最佳 {hold_best:.4f}（第 {best_step} 步），結束 {final['all']:.4f}。"
            f"訓練 {seconds / 60:.1f} 分，每步 {seconds / max(1, step_no):.2f} 秒。權重在 {CKPT}。")
    write_tb(step_no, {"holdout/loss": final["all"]}, {"holdout": final["all"], "holdout_best": hold_best,
                                                      "best_step": best_step})
    report_metrics(done=True, step=step_no, total=total_steps, latest=final["all"], best=hold_best, elapsed=seconds)
    patch_progress(stage="完成", train_note=note, train_seconds=round(seconds, 1), latency=f"訓練共 {seconds / 60:.1f} 分。",
                   baseline=baseline["all"], final=final["all"])
    step(f"final holdout={final['all']:.4f} best={hold_best:.4f}@{best_step} train_s={seconds:.1f} saved={CKPT} "
         f"peak_gb={torch.cuda.max_memory_allocated() / 2**30:.1f}")


if __name__ == "__main__":
    train()
