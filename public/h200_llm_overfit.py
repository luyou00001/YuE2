"""Overfit YuE2-3B on the 100-song v9 pilot.

Weights stay fp16. LoRA and the semantic-code row deltas stay fp32.
The same settings are meant to fit a 32GB V100. The base checkpoint is not written.
"""
import fcntl
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
PILOT = Path(os.environ.get("YUE2_PILOT", str(DATA / "yue2_llm_pilot")))
PROGRESS = Path(os.environ.get("YUE2_PROGRESS", str(PILOT / "progress.json")))
MODEL = DATA / "yue2_files" / "YuE2-3B"
CKPT = Path(os.environ.get("YUE2_CKPT", str(DATA / "yue2_ckpts" / "llm-v9-pilot")))
GPUS = tuple(int(item) for item in os.environ.get("YUE2_GPUS", "2,3,4,5").split(",") if item)
TRAIN_GPU = GPUS[0]
MAX_LEN = 2048
MIN_CODES = 128
RANK = 8
ALPHA = 16


def step(text):
    print(text, flush=True)


def write_tb(step_no, scalars):
    payload = {"step": step_no, **scalars}
    (PILOT / "tb_latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        from torch.utils.tensorboard import SummaryWriter
        writer = getattr(write_tb, "writer", None)
        if writer is None:
            writer = SummaryWriter(log_dir=str(PILOT / "tb"))
            write_tb.writer = writer
        for key, value in scalars.items():
            if isinstance(value, (int, float)):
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
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        handle.seek(0)
        handle.truncate()
        handle.write(text)
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def pid_alive(path):
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


def wait_for_prep():
    step("wait_prep")
    listed = PILOT / "logs" / "workers.txt"
    names = listed.read_text(encoding="utf-8").split() if listed.is_file() else [f"gpu{gpu}.log" for gpu in GPUS]
    while True:
        texts = []
        alive = 0
        for name in names:
            log = PILOT / "logs" / name
            texts.append(log.read_text(encoding="utf-8", errors="replace") if log.is_file() else "")
            if pid_alive(log.with_suffix(".pid")):
                alive += 1
        if texts and all("worker_done" in text for text in texts):
            step("prep_done")
            return True
        groups = [PILOT / "logs" / f"gpu{gpu}_group.pid" for gpu in GPUS]
        group_alive = any(pid_alive(path) for path in groups)
        finished = texts and all(
            text and any(mark in text for mark in ("worker_done", "Traceback", "gpu_guard"))
            for text in texts
        )
        if alive == 0 and not group_alive and finished:
            step("prep_stopped")
            return False
        time.sleep(20)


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


def attach_lora(model):
    LoRALinear = lora_type()
    params = []
    named = {}
    for index, layer in enumerate(model.model.layers):
        for name in ("q_proj", "k_proj", "v_proj", "o_proj"):
            base = getattr(layer.self_attn, name)
            wrapped = LoRALinear(base)
            setattr(layer.self_attn, name, wrapped)
            named[f"layer{index}.{name}.A"] = wrapped.A
            named[f"layer{index}.{name}.B"] = wrapped.B
            params.extend((wrapped.A, wrapped.B))
    return params, named


def pack(row, tokenizer):
    import numpy as np
    from yue2.protocol import ABC_END, CODEC_OFFSET, CODEC_SIZE, MUSIC_END, MUSIC_START, SongRequest, token_prefixes
    codes = np.load(PILOT / row["id"] / "semantic_v9.npy")
    bare = token_prefixes(SongRequest(style=row["style"], lyrics=row["lyrics"], cot="full", id=row["id"]), tokenizer)
    abc_ids = tokenizer.encode(row["abc"])
    room = MAX_LEN - 1 - MIN_CODES - (len(bare) + 2)
    if room < 32:
        raise RuntimeError("prefix leaves no room for codes")
    prefix = bare + abc_ids[:room] + [ABC_END, MUSIC_START]
    take = min(int(codes.shape[0]), MAX_LEN - len(prefix) - 1)
    if take < 32:
        raise RuntimeError("semantic codes are too short")
    if int(codes[:take].min()) < 0 or int(codes[:take].max()) >= CODEC_SIZE:
        raise RuntimeError("semantic codes are outside 0..32767")
    codec = [CODEC_OFFSET + int(code) for code in codes[:take]]
    ids = prefix + codec + [MUSIC_END]
    labels = [-100] * len(prefix) + codec + [MUSIC_END]
    return ids, labels


def load_examples(tokenizer):
    holdout_ids = set()
    holdout_path = PILOT / "holdout.txt"
    if holdout_path.is_file():
        holdout_ids = set(holdout_path.read_text(encoding="utf-8").split())
    train, held = [], []
    skipped = 0
    for path in sorted(PILOT.glob("*/request.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        try:
            packed = pack(row, tokenizer)
        except Exception as exc:
            skipped += 1
            step(f"skip id={row.get('id')} error={type(exc).__name__}")
            continue
        if row.get("id") in holdout_ids:
            held.append(packed)
        else:
            train.append(packed)
    step(f"train={len(train)} holdout={len(held)} skipped={skipped} max_len={MAX_LEN}")
    return train, held


def pad_batch(pairs):
    width = max(len(ids) for ids, _ in pairs)
    sequences, targets = [], []
    for ids, labels in pairs:
        pad = width - len(ids)
        sequences.append(ids + [0] * pad)
        targets.append(labels + [-100] * pad)
    return sequences, targets


def loss_on(model, pairs):
    sequences, targets = pad_batch(pairs)
    batch = torch.tensor(sequences, device="cuda")
    target = torch.tensor(targets, device="cuda")
    with torch.amp.autocast("cuda", dtype=torch.float16):
        return model(input_ids=batch, labels=target, use_cache=False).loss


def mean_loss(model, examples):
    total = 0.0
    with torch.no_grad():
        for ids, labels in examples:
            total += float(loss_on(model, [(ids, labels)]).float())
    return total / max(1, len(examples))


def train():
    os.environ["CUDA_VISIBLE_DEVICES"] = str(TRAIN_GPU)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    global torch, nn
    import torch
    from torch import nn
    from yue2.modeling_yue2 import YuE2ForCausalLM
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE
    from yue2.tokenization_yue2 import YuE2TextTokenizer
    if CKPT == MODEL or MODEL in CKPT.parents:
        raise SystemExit("refusing to write inside the base checkpoint")
    tokenizer = YuE2TextTokenizer(MODEL / "qwen.tiktoken")
    examples, holdout = load_examples(tokenizer)
    if len(examples) < 80:
        patch_progress(stage="準備不足", note=f"可用樣本 {len(examples)}，少於 80，沒有開始過擬合。")
        raise SystemExit(f"too few examples: {len(examples)}")
    step(f"load_model fp16 gpu={TRAIN_GPU}")
    started = time.perf_counter()
    model = YuE2ForCausalLM.from_pretrained(MODEL, torch_dtype=torch.float16, low_cpu_mem_usage=True).cuda()
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    lora_params, named = attach_lora(model)
    hidden = model.config.hidden_size
    embed = model.model.embed_tokens.weight
    head = model.lm_head.weight
    tied = embed.data_ptr() == head.data_ptr()
    codec_embed = nn.Parameter(torch.zeros(CODEC_SIZE, hidden, device="cuda", dtype=torch.float32))
    codec_head = None if tied else nn.Parameter(torch.zeros(CODEC_SIZE, hidden, device="cuda", dtype=torch.float32))
    lo, hi = CODEC_OFFSET, CODEC_OFFSET + CODEC_SIZE

    def embed_hook(module, inputs, output):
        ids = inputs[0]
        mask = ((ids >= lo) & (ids < hi)).unsqueeze(-1)
        extra = codec_embed[(ids - lo).clamp(0, CODEC_SIZE - 1)]
        return output + extra.to(output.dtype) * mask

    def head_hook(module, inputs, output):
        delta = nn.functional.linear(inputs[0].float(), codec_head if codec_head is not None else codec_embed)
        output = output.clone()
        output[..., lo:hi] = output[..., lo:hi] + delta.to(output.dtype)
        return output

    model.model.embed_tokens.register_forward_hook(embed_hook)
    model.lm_head.register_forward_hook(head_hook)
    trainable = lora_params + [codec_embed] + ([] if codec_head is None else [codec_head])
    optimizer = torch.optim.AdamW(
        [{"params": lora_params, "lr": 1e-4}, {"params": trainable[len(lora_params):], "lr": 5e-4}],
        weight_decay=0.0,
    )
    scaler = torch.amp.GradScaler("cuda")
    total_mem = torch.cuda.get_device_properties(0).total_memory
    batch_size = 1 if total_mem < 40 * 2**30 else 8
    model.train()
    picked = 1
    for candidate in ((batch_size,) if batch_size == 1 else (batch_size, 4, 2, 1)):
        try:
            probe = loss_on(model, examples[:candidate])
            scaler.scale(probe).backward()
            optimizer.zero_grad(set_to_none=True)
            torch.cuda.empty_cache()
            picked = candidate
            break
        except torch.cuda.OutOfMemoryError:
            optimizer.zero_grad(set_to_none=True)
            torch.cuda.empty_cache()
    scaler = torch.amp.GradScaler("cuda")
    batch_size = picked
    step(f"batch={batch_size} mem_gb={torch.cuda.max_memory_allocated() / 2**30:.1f}")
    model.eval()
    baseline = mean_loss(model, examples)
    hold_base = mean_loss(model, holdout) if holdout else None
    hold_text = f"，留出 {hold_base:.4f}" if hold_base is not None else ""
    step(f"baseline={baseline:.4f}{hold_text} tie={tied} load_s={time.perf_counter() - started:.1f}")
    train_note = f"GPU {TRAIN_GPU} 第 0 步損失 {baseline:.4f}{hold_text}，開始更新。訓練樣本 {len(examples)}。"
    write_tb(0, {"baseline": baseline, **({"holdout": hold_base} if hold_base is not None else {})})
    patch_progress(stage="驗證訓練", train_note=train_note, latency=f"訓練剛開始。載入和第 0 步用了 {time.perf_counter() - started:.1f} 秒。")
    model.train()
    history = []
    order = list(range(len(examples)))
    total_steps = max(1, -(-2 * len(examples) // batch_size))
    step_no = 0
    train_started = time.perf_counter()
    for epoch in (1, 2):
        random.Random(epoch).shuffle(order)
        for start in range(0, len(order), batch_size):
            step_no += 1
            pairs = [examples[index] for index in order[start:start + batch_size]]
            optimizer.zero_grad(set_to_none=True)
            loss = loss_on(model, pairs)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(trainable, 1.0)
            scaler.step(optimizer)
            scaler.update()
            value = float(loss.detach().float())
            history.append(value)
            if step_no == 1 or step_no % 10 == 0:
                elapsed = time.perf_counter() - train_started
                step(f"step={step_no} loss={value:.4f} step_s={elapsed / step_no:.2f}")
                write_tb(step_no, {"loss": value, "seconds_per_step": elapsed / step_no})
                patch_progress(
                    stage="驗證訓練",
                    train_note=(
                        f"GPU {TRAIN_GPU} 第 {step_no}/{total_steps} 步，損失 {value:.4f}，"
                        f"第 0 步 {baseline:.4f}，每步 {elapsed / step_no:.2f} 秒"
                    ),
                    latency=f"訓練已跑 {elapsed / 60:.1f} 分，每步 {elapsed / step_no:.2f} 秒。",
                )
    model.eval()
    final = mean_loss(model, examples)
    hold_final = mean_loss(model, holdout) if holdout else None
    elapsed = time.perf_counter() - train_started
    CKPT.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "lora": {key: value.detach().float().cpu() for key, value in named.items()},
            "codec_embed": codec_embed.detach().float().cpu(),
            "codec_head": None if codec_head is None else codec_head.detach().float().cpu(),
            "tied": tied,
            "max_len": MAX_LEN,
            "rank": RANK,
            "alpha": ALPHA,
            "baseline": baseline,
            "final": final,
            "holdout_baseline": hold_base,
            "holdout_final": hold_final,
            "history": history,
            "dtype": "float16",
        },
        CKPT / "adapter.pt",
    )
    hold_note = ""
    if hold_base is not None and hold_final is not None:
        hold_note = f"留出 {len(holdout)} 首從 {hold_base:.4f} 到 {hold_final:.4f}。"
    note = (
        f"驗證訓練完成。訓練 {len(examples)} 首，第 0 步 {baseline:.4f}，訓完 {final:.4f}。"
        f"{hold_note}訓練 {elapsed / 60:.1f} 分，每步 {elapsed / max(1, step_no):.2f} 秒。權重在 {CKPT}。"
    )
    write_tb(step_no, {"loss": final, **({"holdout": hold_final} if hold_final is not None else {})})
    patch_progress(
        stage="過擬合完成", note=note, train_note=note, latency=f"訓練共 {elapsed / 60:.1f} 分。",
        baseline=baseline, final=final, train_seconds=round(elapsed, 1),
    )
    step(f"final={final:.4f} train_s={elapsed:.1f} saved={CKPT}")


def main():
    if not wait_for_prep():
        patch_progress(stage="準備中斷", note="生成行程已停，但沒有全部完成。沒有開始訓練。")
        raise SystemExit("prep did not finish")
    train()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "train":
        train()
    else:
        main()
