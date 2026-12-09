#!/usr/bin/env python3
"""Distributed training for the LaDA-Band V2A masked-diffusion model.

Single GPU:
    python scripts/train.py --config configs/base_0.6b.yaml

Multi-GPU (8x):
    torchrun --nproc_per_node=8 scripts/train.py --config configs/base_0.6b.yaml

Any ``train.*`` / ``data.*`` / ``model.*`` field can be overridden from the CLI,
e.g. ``--train.learning_rate 2e-5 --model.use_rtd false``.
"""

import os
import sys
import math
import time
import json
import argparse
import functools
import gc
import shutil
from tqdm import tqdm

from torch.utils.tensorboard import SummaryWriter

import torch
import torch.distributed as dist
from torch.nn.parallel import DistributedDataParallel as DDP
import functools
from torch.distributed.fsdp import (
    FullyShardedDataParallel as FSDP,
    ShardingStrategy,
    StateDictType,
    FullStateDictConfig,
    FullOptimStateDictConfig,
    MixedPrecision,
)
from torch.distributed.fsdp.wrap import transformer_auto_wrap_policy
# 【新增】Activation Checkpointing 與 ShardedGradScaler
from torch.distributed.algorithms._checkpoint.checkpoint_wrapper import (
    checkpoint_wrapper, CheckpointImpl, apply_activation_checkpointing,
)
from torch.distributed.fsdp.sharded_grad_scaler import ShardedGradScaler
from torch.utils.data import DataLoader, DistributedSampler
# from bitsandbytes.optim import AdamW8bit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lada_band.config import Config
from lada_band.model import LaDABandV2A, take_rtd_pack, _disable_rtd_fp32
from lada_band.data import V2ADataset, V2ACollator
from lada_band.masking import sample_cosine_mask_ratio
# 引入 Online Jukebox 所需模組
from lada_band.online_data import (
    OnlineJukeboxV2ADataset, build_jukebox_index,
    collate_online_wavs, wav_batch_to_muse_tensors
)
# from scripts.infer import load_model

FLOPS_PER_ITER_TFLOP = 195.0


def load_mucodec(ckpt_path: str, audio_ldm_path: str, muencoder_ckpt_path: str, layer_num: int, device):
    """動態載入 MuCodec (確保不在 FSDP 內，且 requires_grad=False)"""
    import sys
    import os
    
    # =====================================================================
    # 【新增】Bypass DeepSpeed 檢查
    # Fairseq 會強制 import deepspeed，導致尋找 nvcc 失敗。
    # 因為我們訓練使用的是 FSDP，完全用不到 deepspeed，所以直接 Mock 掉它。
    # =====================================================================
    if "deepspeed" not in sys.modules:
        from unittest.mock import MagicMock
        sys.modules["deepspeed"] = MagicMock()
        sys.modules["deepspeed.ops"] = MagicMock()
        sys.modules["deepspeed.ops.op_builder"] = MagicMock()

    # 計算 Muse/infer 的絕對路徑並加入 sys.path，這樣 decode_audio.py 裡面的 "from model import ..." 就能正確找到該目錄下的 model.py
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    infer_dir = os.path.join(project_root, "Muse", "infer")
    
    if infer_dir not in sys.path:
        sys.path.insert(0, infer_dir)
        
    import decode_audio
    mucodec = decode_audio.MuCodec(
        model_path=ckpt_path, layer_num=layer_num, 
        load_main_model=True, device=str(device),
        model_audio_ldm_path=audio_ldm_path, muencoder_ckpt_path=muencoder_ckpt_path,
    )
    mucodec.model.eval()
    for p in mucodec.model.parameters():
        p.requires_grad = False
        
    return mucodec


def load_style_extractor(restore_muq_mulan: str, device):
    from types import SimpleNamespace
    from jukebox.prior.style_models import StyleWrapper
    hps = SimpleNamespace(
        restore_muq_mulan=restore_muq_mulan,
        sr=48000,
        style_online_model="muq_mulan",
        extract_style_online=True,
        style_speed=[0.5, 2],
        style_volume=[0.5, 2],
    )
    wrapper = StyleWrapper(hps, device)
    wrapper.model.eval()
    for p in wrapper.model.parameters():
        p.requires_grad = False
    return wrapper


def wrap_fsdp(model, local_rank, fp16: bool, activation_checkpointing: bool):
    layer_cls = type(model.backbone.layers[0])  # HF Qwen3DecoderLayer
    auto_wrap_policy = functools.partial(
        transformer_auto_wrap_policy,
        transformer_layer_cls={layer_cls},
    )
    mixed_precision = None
    if fp16:
        mixed_precision = MixedPrecision(
            param_dtype=torch.float16,
            reduce_dtype=torch.float32,   # 和 jukebox 一樣，reduce 用 fp32 更穩
            buffer_dtype=torch.float16,
        )
    wrapped = FSDP(
        model,
        auto_wrap_policy=auto_wrap_policy,
        sharding_strategy=ShardingStrategy.FULL_SHARD,  # ZeRO-3，對齊 jukebox
        device_id=local_rank,
        use_orig_params=False,
        sync_module_states=True,
        limit_all_gathers=True,
        mixed_precision=mixed_precision,
    )
    # 【新增】套用層級 Activation Checkpointing
    if activation_checkpointing:
        apply_activation_checkpointing(
            wrapped,
            checkpoint_wrapper_fn=functools.partial(
                checkpoint_wrapper, checkpoint_impl=CheckpointImpl.NO_REENTRANT,
            ),
            check_fn=lambda m: isinstance(m, layer_cls),
        )
    if dist.get_rank() == 0:
        print(f"[fsdp] wrapped {layer_cls.__name__} "
              f"x{len(model.backbone.layers)}  strategy=FULL_SHARD")
    return wrapped


# --------------------------------------------------------------------------- ddp
def fsdp_setup():
    if "RANK" in os.environ and "WORLD_SIZE" in os.environ:
        dist.init_process_group(backend="nccl" if torch.cuda.is_available() else "gloo")
        local_rank = int(os.environ.get("LOCAL_RANK", 0))
        if torch.cuda.is_available():
            torch.cuda.set_device(local_rank)
        return True, int(os.environ["RANK"]), int(os.environ["WORLD_SIZE"]), local_rank
    return False, 0, 1, 0


def is_main(rank):
    return rank == 0


# ----------------------------------------------------------------------- config
def parse_overrides(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args, extra = ap.parse_known_args(argv)
    cfg = Config.from_yaml(args.config)

    # apply --section.key value overrides
    def cast(old, val):
        if isinstance(old, bool):
            return str(val).lower() in ("1", "true", "yes")
        if old is None:
            return val
        return type(old)(val)

    i = 0
    roma_keywords = [
        "--model_pretrained_backbone=",
        "--data_train_manifest=",
        "--data_val_manifest=",
        "--train_output_dir=",
        "--data_audio_config_dir",
        "--train_mucodec_ckpt_path",
        "--train_audio_ldm_path",
        "--train_muencoder_ckpt_path",
        "--train_restore_muq_mulan",
        "--train_resume_from",
    ]
    while i < len(extra):
        # For roma
        if any(kw in extra[i] for kw in roma_keywords):
            key, val = extra[i].lstrip("-").split("=", 1)
            if key == "model_pretrained_backbone":
                key = "model.pretrained_backbone"
            if key == "data_train_manifest":
                key = "data.train_manifest"
            if key == "data_val_manifest":
                key = "data.val_manifest"
            if key == "train_output_dir":
                key = "train.output_dir"
            if key == "data_audio_config_dir":
                key = "data.audio_config_dir"
            if key == "train_mucodec_ckpt_path":
                key = "train.mucodec_ckpt_path"
            if key == "train_audio_ldm_path":
                key = "train.audio_ldm_path"
            if key == "train_muencoder_ckpt_path":
                key = "train.muencoder_ckpt_path"
            if key == "train_restore_muq_mulan":
                key = "train.restore_muq_mulan"
            if key == "train_resume_from":
                key = "train.resume_from"
            sec, field = key.split(".", 1)
            obj = getattr(cfg, sec)
            setattr(obj, field, cast(getattr(obj, field), val))
            i += 1
        else:
            key = extra[i].lstrip("-")
            val = extra[i + 1]
            sec, field = key.split(".", 1)
            obj = getattr(cfg, sec)
            setattr(obj, field, cast(getattr(obj, field), val))
            i += 2
    return cfg, args.config


# -------------------------------------------------------------------- scheduler
def build_lr_lambda(tcfg):
    warmup, total = tcfg.warmup_steps, tcfg.max_steps
    min_ratio = tcfg.min_lr_ratio

    def fn(step):
        if step < warmup:
            return step / max(1, warmup)
        if tcfg.lr_scheduler == "constant":
            return 1.0
        progress = (step - warmup) / max(1, total - warmup)
        cos = 0.5 * (1.0 + math.cos(math.pi * min(progress, 1.0)))
        return min_ratio + (1.0 - min_ratio) * cos

    return fn


# ----------------------------------------------------------------- checkpoint io
def save_checkpoint(path, model, optimizer, scheduler, scaler, step, cfg, use_fsdp: bool):
    os.makedirs(path, exist_ok=True)
    cfg.save_yaml(os.path.join(path, "config.yaml"))

    if use_fsdp:
        model_policy = FullStateDictConfig(offload_to_cpu=True, rank0_only=True)
        optim_policy = FullOptimStateDictConfig(offload_to_cpu=True, rank0_only=True)
        with FSDP.state_dict_type(model, StateDictType.FULL_STATE_DICT, model_policy, optim_policy):
            # Model
            model_sd = model.state_dict()
            if dist.get_rank() == 0:
                torch.save(model_sd, os.path.join(path, "model.pt"))
            del model_sd
            gc.collect()
            # Trainer
            optim_sd = FSDP.optim_state_dict(model, optimizer)
            if dist.get_rank() == 0:
                torch.save(
                    {
                        "optimizer": optim_sd,
                        "scheduler": scheduler.state_dict(),
                        "scaler": scaler.state_dict() if scaler is not None else None,
                        "step": step,
                    },
                    os.path.join(path, "trainer.pt"),
                )
            del optim_sd
            gc.collect()
        torch.cuda.empty_cache()
    else:
        raw = model.module if isinstance(model, DDP) else model
        torch.save(raw.state_dict(), os.path.join(path, "model.pt"))
        torch.save(
            {
                "optimizer": optimizer.state_dict(),
                "scheduler": scheduler.state_dict(),
                "scaler": scaler.state_dict() if scaler is not None else None,
                "step": step,
            },
            os.path.join(path, "trainer.pt"),
        )


def prune_checkpoints(output_dir, keep):
    cks = sorted(
        [d for d in os.listdir(output_dir) if d.startswith("checkpoint-")],
        key=lambda d: int(d.split("-")[1]),
    )
    for d in cks[:-keep] if keep > 0 else []:
        shutil.rmtree(os.path.join(output_dir, d), ignore_errors=True)


@torch.no_grad()
def evaluate(model, loader, device, amp_dtype, use_amp, mucodec=None, style_model=None, cfg=None, pbar=None):
    model.eval()
    total_loss, total_cml, total_rtd = 0.0, 0.0, 0.0
    count = 0
    
    for batch in loader:
        # 🌟 若為 Online 模式，先在 GPU 提取特徵
        if cfg is not None and cfg.data.format == "online_data" and mucodec is not None:
            batch = wav_batch_to_muse_tensors(batch, mucodec, device, style_model=style_model)
        
        pipeline_trace = batch.get("pipeline_trace")
        # self._add_debug_panel("\n" + "═"*20 + " 🗑️ [CFG 條件隨機丟棄] " + "═"*20)
        debug_msg = (
            "\n" + "="*50 + "\n"
            f"🎵 ONLINE EVALUATE TRACEBOAD\n"
            + "="*50 + "\n"
            + pipeline_trace[0]  # 只印 Batch 中的第一首歌作為範例
        )
        if pbar is not None:
            pbar.write(debug_msg)

        # 🌟 過濾掉 List 等非 Tensor 物件
        batch = {k: v.to(device, non_blocking=True) for k, v in batch.items() if isinstance(v, torch.Tensor)}
        cond = batch.get("cond")
        
        with torch.autocast(device_type="cuda" if torch.cuda.is_available() else "cpu",
                            dtype=amp_dtype, enabled=use_amp):
            out = model(batch["vocal_ids"], batch["acc_ids"], batch["pad_mask"], cond=cond)
            if out["debug_panel"] is not None and pbar is not None:
                pbar.write("\n".join(out["debug_panel"]))
            
        total_loss += out["loss"].item()
        if "cml_loss" in out: total_cml += out["cml_loss"].item()
        if "rtd_loss" in out: total_rtd += out["rtd_loss"].item()
        count += 1

    model.train()
    return total_loss / count, total_cml / count, total_rtd / count if count > 0 else 0


@torch.no_grad()
def local_model_bad(model, rank):
    for name, p in model.named_parameters():
        if not torch.isfinite(p).all():
            print(f"[bad-param] rank={rank} name={name}", flush=True)
            return 1
    return 0


# ------------------------------------------------------------------------- main
def main():
    cfg, cfg_path = parse_overrides(sys.argv[1:])
    use_fsdp, rank, world_size, local_rank = fsdp_setup()
    bf16 = cfg.train.bf16
    fp16 = cfg.train.fp16
    activation_checkpointing = cfg.train.activation_checkpointing
    device = torch.device(f"cuda:{local_rank}" if torch.cuda.is_available() else "cpu")
    torch.manual_seed(cfg.train.seed + rank)

    # if is_main(rank):
    #     os.makedirs(cfg.train.output_dir, exist_ok=True)
    #     cfg.save_yaml(os.path.join(cfg.train.output_dir, "config.yaml"))
    #     print(f"[config] {json.dumps(cfg.to_dict(), indent=2)}")
    writer = None
    if is_main(rank):
        os.makedirs(cfg.train.output_dir, exist_ok=True)
        cfg.save_yaml(os.path.join(cfg.train.output_dir, "config.yaml"))
        print(f"[config] {json.dumps(cfg.to_dict(), indent=2)}")
        # 啟動 TensorBoard 紀錄器，並將 log 存放在 output_dir 下
        writer = SummaryWriter(log_dir=cfg.train.output_dir)

    # ---- model
    # model = LaDABandV2A(cfg.model, mask_seed=cfg.train.seed + rank).to(device)
    if cfg.train.resume_from:
        cfg.model.pretrained_backbone = None
    model = LaDABandV2A(cfg.model, mask_seed=cfg.train.seed + rank) # CPU
    # print(f"Loading checkpoints from {cfg.model.pretrained_backbone} ...")
    # model, _ = load_model(cfg.model.pretrained_backbone, device, attn_impl="sdpa")
    # print(f"Finished loading checkpoints from {cfg.model.pretrained_backbone} ...")

    # # 嘗試為 Qwen3 Backbone 開啟梯度檢查點 (Gradient Checkpointing)
    # if hasattr(model, "gradient_checkpointing_enable"):
    #     model.gradient_checkpointing_enable()
    # elif hasattr(model, "backbone") and hasattr(model.backbone, "gradient_checkpointing_enable"):
    #     model.backbone.gradient_checkpointing_enable()
    #     if is_main(rank):
    #         print("[config] Gradient Checkpointing enabled on backbone.")


    if cfg.train.resume_from:
        # sd = torch.load(os.path.join(cfg.train.resume_from, "model.pt"), map_location="cpu")
        # model.load_state_dict(sd)
        # if is_main(rank):
        #     print(f"[resume] loaded weights from {cfg.train.resume_from}")
        if is_main(rank):
            sd = torch.load(os.path.join(cfg.train.resume_from, "model.pt"), map_location="cpu")
            model.load_state_dict(sd)
            del sd
            gc.collect()
            print(f"[resume] loaded weights from {cfg.train.resume_from}")
        if use_fsdp:
            dist.barrier()
    if use_fsdp:
        # model = DDP(model, device_ids=[local_rank] if torch.cuda.is_available() else None,
        #             find_unused_parameters=cfg.model.use_condition_prefix)
        model = wrap_fsdp(
            model,
            local_rank,
            fp16, 
            activation_checkpointing,
        )
        gc.collect()
        torch.cuda.empty_cache()
    else:
        model = model.to(device)

    # ---- data
    if cfg.data.format == "online_data":
        # online data and augmentation
        all_recs = build_jukebox_index(
            cfg.data.audio_files_dir, cfg.data.audio_config_dir,
            cfg.data.audio_subset_name, suffix=cfg.data.suffix,
            min_duration=cfg.data.min_crop_sec,
        )
        n_train = int(len(all_recs) * cfg.data.train_test_split)
        train_ds = OnlineJukeboxV2ADataset(
            all_recs[:n_train], is_train=True, min_sec=cfg.data.min_crop_sec, max_sec=cfg.data.max_crop_sec,
            time_stretch_rate=cfg.data.time_stretch_rate, pitch_shift_rate=cfg.data.pitch_shift_rate,
            speed_mode=cfg.data.speed_mode, speed_low=cfg.data.speed_low, speed_up=cfg.data.speed_up,
            semitone_low=cfg.data.semitone_low, semitone_up=cfg.data.semitone_up,
            use_volume_clip=cfg.data.use_volume_clip, vocal_max=cfg.data.vocal_max
        )
        collate_fn = collate_online_wavs
    else:
        # v2 dataset
        train_ds = V2ADataset(cfg.data.train_manifest, data_format=cfg.data.format,
                              max_frames=cfg.data.max_frames, min_frames=cfg.data.min_frames,
                              max_len_mismatch=cfg.data.max_len_mismatch, random_crop=True)
        collate_fn = V2ACollator()

    train_ds._epoch.share_memory_()
    sampler = DistributedSampler(train_ds, num_replicas=world_size, rank=rank, shuffle=True) if use_fsdp else None
    loader = DataLoader(
        train_ds, batch_size=cfg.train.per_device_batch_size, sampler=sampler,
        shuffle=(sampler is None), num_workers=cfg.data.num_workers, drop_last=True,
        collate_fn=collate_fn, pin_memory=torch.cuda.is_available(),
        persistent_workers=cfg.data.num_workers > 0,
    )

    # 載入驗證集
    val_loader = None
    if cfg.data.format == "online_data":
        val_ds = OnlineJukeboxV2ADataset(
            all_recs[n_train:], is_train=False, min_sec=cfg.data.min_crop_sec, max_sec=cfg.data.max_crop_sec,
            time_stretch_rate=0.0, pitch_shift_rate=0.0, use_volume_clip=False,
        )
        val_sampler = DistributedSampler(val_ds, num_replicas=world_size, rank=rank, shuffle=False) if use_fsdp else None
        val_loader = DataLoader(
            val_ds, batch_size=cfg.train.per_device_batch_size, sampler=val_sampler,
            shuffle=False, num_workers=cfg.data.num_workers, drop_last=False,
            collate_fn=collate_fn, pin_memory=torch.cuda.is_available()
        )
    elif getattr(cfg.data, "val_manifest", None):
        val_ds = V2ADataset(cfg.data.val_manifest, data_format=cfg.data.format,
                            max_frames=cfg.data.max_frames, min_frames=cfg.data.min_frames,
                            max_len_mismatch=cfg.data.max_len_mismatch, random_crop=False)
        # 驗證集通常不需要 drop_last，且 batch_size 可以稍微設大一點加速評估
        val_sampler = DistributedSampler(val_ds, num_replicas=world_size, rank=rank, shuffle=False) if use_fsdp else None
        val_loader = DataLoader(
            val_ds, batch_size=cfg.train.per_device_batch_size, sampler=val_sampler,
            shuffle=False, num_workers=cfg.data.num_workers, drop_last=False,
            collate_fn=V2ACollator(), pin_memory=torch.cuda.is_available()
        )
    
    # Set max steps according to gradient_accumulation_steps and loader length is max_epochs is set
    steps_per_epoch = len(loader) // cfg.train.gradient_accumulation_steps
    if steps_per_epoch < 1:
        raise ValueError("one epoch has fewer microbatches than gradient_accumulation_steps")
    if cfg.train.max_epochs > 0:
        cfg.train.max_steps = cfg.train.max_epochs * steps_per_epoch
    gbs = world_size * cfg.train.gradient_accumulation_steps * cfg.train.per_device_batch_size
    if is_main(rank):
        print(
            f"[epoch] n_samples={len(train_ds)}  GBS={gbs}  "
            f"microbatches/epoch={len(loader)}  steps/epoch={steps_per_epoch}  "
            f"max_epochs={cfg.train.max_epochs}  max_steps={cfg.train.max_steps}"
        )
        print(
            f"[dist] world_size={world_size}  GBS={gbs}  "
            f"samples_per_rank_per_step={cfg.train.per_device_batch_size * cfg.train.gradient_accumulation_steps}"
        )

    # ---- optim / sched
    # optimizer = torch.optim.AdamW(model.parameters(), lr=cfg.train.learning_rate,
    #                               weight_decay=cfg.train.weight_decay, eps=cfg.train.adam_epsilon)
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=cfg.train.learning_rate,
        weight_decay=cfg.train.weight_decay,
        eps=cfg.train.adam_epsilon,
        foreach=False,
        fused=False,
    )
    # optimizer = AdamW8bit(
    #     model.parameters(),
    #     lr=cfg.train.learning_rate,
    #     weight_decay=cfg.train.weight_decay,
    #     eps=cfg.train.adam_epsilon,
    # )
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, build_lr_lambda(cfg.train))
    start_step = 0
    resume_scaler_state = None
    if cfg.train.resume_from and os.path.exists(os.path.join(cfg.train.resume_from, "trainer.pt")):
        # tr = torch.load(os.path.join(cfg.train.resume_from, "trainer.pt"), map_location="cpu")
        # # optimizer.load_state_dict(tr["optimizer"]); scheduler.load_state_dict(tr["scheduler"])
        # # 注意：如果第一步是從「沒有 FSDP 的舊 ckpt」續訓，請將下方兩行註解掉，只恢復 weights！
        # opt_sd = FSDP.optim_state_dict_to_load(model, optimizer, tr["optimizer"])
        # optimizer.load_state_dict(opt_sd)
        # scheduler.load_state_dict(tr["scheduler"])

        # start_step = tr["step"]
        full_osd = None
        sched_sd = None
        step_t = torch.zeros((), dtype=torch.long, device=device)
        if is_main(rank):
            tr = torch.load(os.path.join(cfg.train.resume_from, "trainer.pt"), map_location="cpu")
            full_osd = tr["optimizer"]
            sched_sd = tr["scheduler"]
            step_t.fill_(int(tr["step"]))
            resume_scaler_state = tr.get("scaler")
            del tr
            gc.collect()
        if use_fsdp:
            dist.broadcast(step_t, src=0)
            local_osd = FSDP.scatter_full_optim_state_dict(full_osd, model)
            optimizer.load_state_dict(local_osd)
            del full_osd, local_osd
            gc.collect()
            optimizer.defaults["foreach"] = False
            optimizer.defaults["fused"] = False
            for g in optimizer.param_groups:
                g["foreach"] = False
                g["fused"] = False
            for st in optimizer.state.values():
                for k, v in list(st.items()):
                    if torch.is_tensor(v):
                        st[k] = v.to(device=device, dtype=v.dtype)
            # obj = [sched_sd]
            # dist.broadcast_object_list(obj, src=0)
            # scheduler.load_state_dict(obj[0])
            obj = [sched_sd, resume_scaler_state]
            dist.broadcast_object_list(obj, src=0)
            sched_sd, resume_scaler_state = obj
            scheduler.load_state_dict(sched_sd)
        else:
            optimizer.load_state_dict(full_osd)
            scheduler.load_state_dict(sched_sd)
            del full_osd
            gc.collect()
            optimizer.defaults["foreach"] = False
            optimizer.defaults["fused"] = False
            for g in optimizer.param_groups:
                g["foreach"] = False
                g["fused"] = False
            for st in optimizer.state.values():
                for k, v in list(st.items()):
                    if torch.is_tensor(v):
                        st[k] = v.to(device=device, dtype=v.dtype)
        start_step = int(step_t.item())
        if is_main(rank):
            print(f"[resume] trainer step={start_step}")

    # amp_dtype = torch.bfloat16 if cfg.train.bf16 and torch.cuda.is_available() else torch.float32
    # use_amp = amp_dtype == torch.bfloat16
    if bf16 and fp16:
        raise ValueError("bf16 and fp16 are mutually exclusive")
    if bf16:
        amp_dtype, use_amp = torch.bfloat16, True
    elif fp16:
        amp_dtype, use_amp = torch.float16, True
    else:
        amp_dtype, use_amp = torch.float32, False
    scaler = None
    if fp16:
        scaler = ShardedGradScaler(
            init_scale=1024.0,
            growth_factor=2 ** (1.0 / 1000.0),
            growth_interval=1,
            backoff_factor=0.5,
        )
        if resume_scaler_state is not None:
            scaler.load_state_dict(resume_scaler_state)
            if is_main(rank):
                print(f"[resume] restored grad scaler: scale={float(scaler.get_scale())}")
    mask_gen = torch.Generator(device=device)
    mask_gen.manual_seed(cfg.train.seed + 1_000_003 * rank)

    # 🌟 若啟用 Online Jukebox，載入獨立的 MuCodec
    mucodec = None
    style_model = None
    if cfg.data.format == "online_data":
        if is_main(rank):
            print(f"[init] Loading MuCodec from {cfg.train.mucodec_ckpt_path}")
            print(f"[init] Loading Audio LDM from {cfg.train.audio_ldm_path}")
            print(f"[init] Loading MuEncoder from {cfg.train.muencoder_ckpt_path}")
        mucodec = load_mucodec(
            cfg.train.mucodec_ckpt_path,
            cfg.train.audio_ldm_path,
            cfg.train.muencoder_ckpt_path,
            cfg.train.layer_num,
            device,
        )
        if is_main(rank):
            print(f"[init] Loading MuQ-MuLan from {cfg.train.restore_muq_mulan}")
        style_model = load_style_extractor(cfg.train.restore_muq_mulan, device)

    # ---- loop
    model.train()
    step = start_step
    accum = cfg.train.gradient_accumulation_steps

    n_loader = len(loader)
    micro_done = start_step * accum
    # micro_done = 8250 * accum
    epoch = micro_done // n_loader
    skip_batches = micro_done % n_loader
    skip_samples = skip_batches * cfg.train.per_device_batch_size
    if hasattr(train_ds, "set_resume_skip"):
        train_ds.set_resume_skip(skip_samples)
    if start_step > 0 and is_main(rank):
        print(f"[resume] step={start_step} epoch={epoch} skip_batches={skip_batches}")

    micro = 0
    window_bad = 0
    consecutive_skip = 0
    optimizer.zero_grad(set_to_none=True)
    running = {}
    t0 = time.time()

    # 只在主進程 (Rank 0) 初始化 tqdm
    pbar = None
    if is_main(rank):
        pbar = tqdm(total=cfg.train.max_steps, initial=start_step, desc="Training", dynamic_ncols=True)

    def batches():
        nonlocal epoch, skip_batches
        while True:
            train_ds.set_epoch(epoch)
            if sampler is not None:
                sampler.set_epoch(epoch)
            for b in loader:
                if skip_batches > 0:
                    skip_batches -= 1
                    continue
                yield b
            epoch += 1

    for batch in batches():
        if step >= cfg.train.max_steps:
            break
        
        # 紀錄 CUDA 執行時間起始點 (計算 FLOPs 用)
        start_event = torch.cuda.Event(enable_timing=True)
        end_event = torch.cuda.Event(enable_timing=True)
        start_event.record()

        # 🌟 階段 1: Online Encode (在 GPU 上將 Wav 轉為 Tokens)
        # if cfg.data.format == "online_data":
        #     with torch.no_grad():
        #         batch = wav_batch_to_muse_tensors(batch, mucodec, device, style_model=style_model)
        
        if cfg.data.format == "online_data":
            with torch.no_grad():
                encoded_batch = wav_batch_to_muse_tensors(
                    batch,
                    mucodec,
                    device,
                    style_model=style_model,
                )

            # 一張卡資料失敗，整個 global batch 一起丟棄。
            local_data_bad = int(encoded_batch is None)
            data_bad = torch.tensor(
                [local_data_bad],
                device=device,
                dtype=torch.int32,
            )
            if use_fsdp:
                dist.all_reduce(data_bad, op=dist.ReduceOp.MAX)

            if data_bad.item():
                if local_data_bad:
                    print(
                        f"[data-skip] rank={rank} online feature extraction failed",
                        flush=True,
                    )
                continue

            batch = encoded_batch

        # 🌟 階段 2: 整理 Tensor (過濾掉 List 等非 Tensor 物件)
        pipeline_trace = batch.get("pipeline_trace")
        batch = {k: v.to(device, non_blocking=True) for k, v in batch.items() if isinstance(v, torch.Tensor)}
        cond = batch.get("cond")
        if cfg.model.use_condition_prefix and cond is None and step <= start_step + 10 and is_main(rank):
            msg = "[warn] use_condition_prefix=True 但 batch['cond'] is None，模型在用 null_cond"
            if pbar is not None:
                pbar.write(msg)
            else:
                print(msg)

        # 🌟 階段 3: 資料流視覺化 (僅在 Step 0 且 Rank 0 觸發)
        if step <= start_step + 10 and is_main(rank) and pipeline_trace:
            current_micro = micro + 1
            batch_size = len(pipeline_trace)
            debug_msg = (
                "\n" + "="*50 + "\n"
                f"🎵 ONLINE DATA PIPELINE VISUALIZATION (Step: {step} | Accumulation: {current_micro}/{accum} | Micro-Batch Size: {batch_size})\n"
                + "="*50 + "\n"
                + pipeline_trace[0]  # 只印 Batch 中的第一首歌作為範例
            )
            if pbar is not None:
                pbar.write(debug_msg)
            else:
                print(debug_msg)

        # 🌟 階段 4: 訓練！
        sync = (micro + 1) % accum == 0
        ctx = model.no_sync() if (use_fsdp and not sync) else _nullcontext()
        with ctx:
            with torch.autocast(
                device_type="cuda" if torch.cuda.is_available() else "cpu",
                dtype=amp_dtype,
                enabled=use_amp,
            ):
                # 加入 forced_full
                if cfg.train.use_stratified_mask:
                    t, ff_prob, ff_frac = sample_cosine_mask_ratio(
                        batch_size=batch["vocal_ids"].size(0),
                        device=device,
                        generator=mask_gen,
                        world_size=world_size,
                        rank=rank,
                        step=step,          # 用 optimizer step，同一 accum 内不变
                        base_seed=cfg.train.seed,
                        force_full=cfg.train.force_full_mask,
                        force_full_start=cfg.train.force_full_start,
                        force_full_end=cfg.train.force_full_end,
                        force_full_ramp_steps=cfg.train.force_full_ramp_steps,
                    )
                else:
                    t, ff_prob, ff_frac = None, 0.0, None
                out = model(
                    batch["vocal_ids"], batch["acc_ids"], batch["pad_mask"],
                    cond=cond, mask_t=t, defer_rtd=True,
                )
            if out["debug_panel"] is not None and pbar is not None:
                pbar.write("\n".join(out["debug_panel"]))
            # CML 先反傳。RTD 的 FP32 checkpoint recompute 不能跟 CML 圖一起留在 32GB 上。
            loss_cml = out["loss"] / accum
            rtd_pack = take_rtd_pack()
            if scaler is not None:
                scaler.scale(loss_cml).backward()
            else:
                loss_cml.backward()
            del loss_cml
            out["loss"] = out["cml_loss"]
            if rtd_pack is not None:
                try:
                    # autograd 圖有循環參照，要先 collect 才還得回顯存。
                    gc.collect()
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                    with torch.autocast(
                        device_type="cuda" if torch.cuda.is_available() else "cpu",
                        dtype=amp_dtype,
                        enabled=use_amp,
                    ):
                        rtd_out = model(
                            batch["vocal_ids"], batch["acc_ids"], batch["pad_mask"],
                            cond=cond, rtd_pack=rtd_pack,
                        )
                    if rtd_out.get("debug_panel") is not None and pbar is not None:
                        pbar.write("\n".join(rtd_out["debug_panel"]))
                    out["rtd_loss"] = rtd_out["rtd_loss"]
                    out["loss"] = out["cml_loss"] + rtd_out["loss"].detach()
                    loss_rtd = rtd_out["loss"] / accum
                    if scaler is not None:
                        scaler.scale(loss_rtd).backward()
                    else:
                        loss_rtd.backward()
                finally:
                    _disable_rtd_fp32()
            loss = out["loss"].detach() / accum
            # local_bad = 0 if torch.isfinite(loss.detach()) else 1
            # flag = torch.tensor([local_bad], device=device, dtype=torch.int32)
            # 任一卡 forward loss 非有限，整個 global step 都標記為 bad。
            local_bad = int(not torch.isfinite(loss.detach()))
            bad_count = torch.tensor([local_bad], device=device, dtype=torch.int32)
            if use_fsdp:
                dist.all_reduce(bad_count, op=dist.ReduceOp.SUM)
            step_bad = int(bad_count.item() > 0)
            
            if local_bad:
                print(
                    f"[forward-nan] rank={rank} step={step+1} micro={micro+1}/{accum} "
                    f"world_size={world_size} "
                    f"bad_count={int(bad_count.item())} "
                    f"cml={float(out['cml_loss'])} "
                    f"rtd={float(out.get('rtd_loss', torch.tensor(0.0, device=device)))} "
                    f"cond_finite={cond is None or bool(torch.isfinite(cond).all())} "
                    f"valid_tokens={int(batch['pad_mask'].sum())} "
                    f"trace={pipeline_trace[0] if pipeline_trace else 'N/A'}",
                    flush=True,
                )
            # # 結合同事精神：遇到 NaN 也要 Backward，且給予 0 梯度
            # if step_bad or window_bad:
            #     # 使用 nan_to_num 保留原計算圖 (grad_fn)，讓 FSDP Hooks 能順利被喚醒，
            #     # 但數值為 0，確保傳下去的梯度全是 0，不會污染 FP16 狀態
            #     loss_bwd = torch.nan_to_num(loss, nan=0.0, posinf=0.0, neginf=0.0)
            # else:
            #     loss_bwd = loss
            # # 🌟 [關鍵修復] 無論 loss 是否為 NaN 都必須執行 backward，
            # # 否則 FSDP 的 Hooks 會殘留並破壞下一次的梯度精度。
            # if scaler is not None:
            #     scaler.scale(loss_bwd).backward()
            # else:
            #     loss_bwd.backward()

            # # 結合同事精神：遇到 NaN 也要 Backward，且給予 0 梯度
            # if step_bad or window_bad:
            #     # 🌟 [完美 Dummy Backward] 直接對 FSDP 參數造 0，徹底繞開包含 NaN 的 Forward Graph
            #     loss_bwd = None
            #     for p in model.parameters():
            #         if p.requires_grad:
            #             t = p.reshape(-1)[0] * 0
            #             loss_bwd = t if loss_bwd is None else loss_bwd + t
            # else:
            #     loss_bwd = loss    
            # # 🌟 [關鍵修復] 無論 loss 是否為 NaN 都必須執行 backward
            # if scaler is not None:
            #     scaler.scale(loss_bwd).backward()
            # else:
            #     loss_bwd.backward()

            # CML / RTD 已各自 scale().backward()。這裡的 loss 是 detach 後的總和，只用來判斷 NaN。
            window_bad = max(window_bad, step_bad)

        for k, v in out.items():
            if k == "debug_panel":
                continue
            if math.isfinite(float(v.detach())) and v.dim() == 0:
                running[k] = running.get(k, 0.0) + float(v.detach()) / accum
        running["force_full_prob"] = running.get("force_full_prob", 0.0) + float(ff_prob) / accum
        if ff_frac is not None:
            running["force_full_frac"] = running.get("force_full_frac", 0.0) + float(ff_frac.detach()) / accum
        else:
            running["force_full_frac"] = 0.0
        micro += 1

        if sync:
            # 1. 只要有 scale().backward()，就必須無條件 unscale_
            if scaler is not None:
                scaler.unscale_(optimizer)
            
            # # 2. (安全保險) 強制轉回 FP32，確保梯度不會是 Half
            # for p in model.parameters():
            #     if p.grad is not None and p.grad.dtype != torch.float32:
            #         p.grad = p.grad.float()

            grad_norm = model.clip_grad_norm_(cfg.train.max_grad_norm)
            gnorm_ok = bool(torch.isfinite(grad_norm)) and float(grad_norm) > 0.0
            
            gflag = torch.tensor([0 if gnorm_ok else 1], device=device, dtype=torch.int32)
            if use_fsdp:
                dist.all_reduce(gflag, op=dist.ReduceOp.MAX)

            skip_grad = int(gflag.item())
            skip_step = window_bad or skip_grad
            # optimizer_updated = False

            scale_before = (
                float(scaler.get_scale())
                if scaler is not None else 1.0
            )
            # scale = float(scaler.get_scale()) if scaler is not None else 1.0

            if skip_step:
                optimizer.zero_grad(set_to_none=False)  # 用 False 對 FSDP 更友善

                # # 3. 🌟 關鍵修復：無論如何都必須呼叫 update()，重置 unscale_ 的鎖定狀態
                # if scaler is not None:
                #     # 如果是 inf-grad (window_bad == 0)，讓它自然 update() 去砍 scale
                #     if window_bad == 0:
                #         scaler.update()
                #     else:
                #         # 如果是 forward-nan，我們只做 update() 來解鎖，但強行塞回舊 Scale，避免被砍
                #         old_scale = float(scaler.get_scale())
                #         scaler.update()
                #         scaler._scale.fill_(old_scale)
                        
                #     scale = float(scaler.get_scale())
                    
                # if scaler is not None:
                #     scaler.update()
                if scaler is not None:
                    if window_bad:
                        # Forward NaN 與 loss scale 無關。
                        # 使用公開 API 解鎖 scaler，但維持原 scale。
                        scaler.update(new_scale=scale_before)
                    else:
                        # Loss finite、gradient overflow：
                        # 讓 scaler 正常降低 scale。
                        scaler.update()
                scale_after = (
                    float(scaler.get_scale())
                    if scaler is not None else 1.0
                )

                consecutive_skip += 1
                kind = "forward-nan" if window_bad else "inf-grad"
                if is_main(rank):
                    msg = (
                        f"[skip] step {step + 1} {kind} "
                        f"window_bad={window_bad} "
                        f"gnorm={float(grad_norm):.4f} "
                        f"scale={scale_before:.4g}->{scale_after:.4g} "
                        f"consecutive={consecutive_skip}"
                    )
                    if pbar is not None:
                        pbar.write(msg)
                    else:
                        print(msg)
                        
                if consecutive_skip >= 32:
                    raise RuntimeError(
                        f"training stuck: {consecutive_skip} consecutive skips, "
                        f"kind={kind} scale={scale_after} "
                        f"gnorm={float(grad_norm)}"
                    )
                # 4. 只有在真的 inf-grad 且 scale 崩潰時才報錯
                # if scaler is not None and scale < 1.0:
                if not window_bad and scaler is not None and scale_after < 1.0:
                    raise RuntimeError(
                        f"grad scaler collapsed: scale={scale_after} at step {step + 1} (repeated inf-grad)"
                    )
            else:
                if scaler is not None:
                    scaler.step(optimizer)
                    # if 8248 <= step + 1 <= 8260:
                    #     bad = torch.tensor(
                    #         [local_model_bad(model, rank)],
                    #         device=device,
                    #         dtype=torch.int32,
                    #     )
                    #     if use_fsdp:
                    #         dist.all_reduce(bad, op=dist.ReduceOp.MAX)
                    #     if bad.item():
                    #         raise RuntimeError(
                    #             f"optimizer produced non-finite parameters at step {step+1}"
                    #         )
                    scaler.update()
                else:
                    optimizer.step()
                optimizer.zero_grad(set_to_none=False)
                consecutive_skip = 0
                # optimizer_updated = True

            scheduler.step()  # 是否跳过由你定：跳过则 nan 步不耗 lr；建议仍 step，和 skip 次数无关
            step += 1
            window_bad = 0

            # 第一步成功後列印峰值顯存
            if is_main(rank) and step == 1:
                torch.cuda.synchronize()
                alloc = torch.cuda.max_memory_allocated(device) / 1024**3
                reserved = torch.cuda.max_memory_reserved(device) / 1024**3
                mem_msg = f"[mem] max_alloc={alloc:.2f} GiB  max_reserved={reserved:.2f} GiB"
                if pbar is not None:
                    pbar.write(mem_msg)
                else:
                    print(mem_msg)

            # 【新增】更新 tqdm 進度條
            if pbar is not None:
                pbar.update(1)

            # if is_main(rank) and step % cfg.train.log_every == 0:
            # 所有 rank 都要进这段（集体通信），不能包在 is_main 里
            if step % cfg.train.log_every == 0:
                
                keys_required = ["loss", "cml_loss", "rtd_loss", "mask_prob", "force_full_prob", "force_full_frac"]
                # keys = [k for k in keys_required if k in running]
                # 没有 rtd 时 keys 会短一截，必须全 rank 一致；用固定顺序 + 缺省 0
                vec = torch.zeros(len(keys_required), device=device, dtype=torch.float64)
                for i, k in enumerate(keys_required):
                    vec[i] = float(running.get(k, 0.0))

                if use_fsdp:
                    dist.all_reduce(vec, op=dist.ReduceOp.SUM)
                    vec /= world_size
                
                # 計算平均值
                avg_running = {k: (vec[i].item() / cfg.train.log_every) for i, k in enumerate(keys_required)}
                dt = time.time() - t0
                lr = scheduler.get_last_lr()[0]
                
                if is_main(rank):
                
                    # 組裝訓練的文字日誌
                    run_msg = " | ".join(f"{k}={v:.4f}" for k, v in avg_running.items())
                    # 取得當前的 Scale 與 Log Scale
                    current_scale = (
                        float(scaler.get_scale())
                        if scaler is not None else 1.0
                    )
                    lg_scale = (
                        math.log2(current_scale)
                        if current_scale > 0 else float("-inf")
                    )
                    # 列印出文字日志
                    log_str = (
                        f"step {step}/{cfg.train.max_steps} | {run_msg} | lr={lr:.2e} "
                        f"| gnorm={float(grad_norm):.2f} | scale={current_scale:.1f} (2^{lg_scale:.1f}) "
                        f"| {cfg.train.log_every / dt:.2f} it/s"
                    )
                    
                    # 使用 pbar.write() 安全地在進度條上方印出 log，避免畫面錯亂
                    if pbar is not None:
                        pbar.write(log_str)
                    else:
                        print(log_str)
                
                    # 將數據寫入 TensorBoard
                    if writer is not None:
                        writer.add_scalar("3_Train/1_grad_norm", float(grad_norm), step)
                        writer.add_scalar("3_Train/2_learning_rate", lr, step)
                        if scaler is not None:
                            scale = float(scaler.get_scale())
                            # writer.add_scalar("3_Train/3_grad_scaler", scale, step)
                            if scale > 0:
                                writer.add_scalar("3_Train/3_lg_loss_scale", math.log2(scale), step)
                        # writer.add_scalar("3_Train/5_step_was_skipped", float(skip_step), step)
                        # writer.add_scalar("3_Train/6_gn_finite", 0.0 if skip_step else 1.0, step)
                        for k, v in avg_running.items():
                            # 控制第一行內部的順序，你可以直接寫死 key，或者加上前綴
                            if k == "loss":
                                writer.add_scalar("1_Loss/1_Loss", v, step)
                            elif k == "cml_loss":
                                writer.add_scalar("1_Loss/2_cml_loss", v, step)
                            elif k == "rtd_loss":
                                writer.add_scalar("1_Loss/3_rtd_loss", v, step)
                            elif k == "mask_prob":
                                writer.add_scalar("4_Mask/1_mask_prob", v, step)
                            elif k == "force_full_prob":
                                writer.add_scalar("4_Mask/2_force_full_prob", v, step)
                            elif k == "force_full_frac":
                                writer.add_scalar("4_Mask/3_force_full_frac", v, step)
                
                running = {}
                t0 = time.time()

            # 紀錄 CUDA 執行時間結束點
            time_now = time.strftime(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()))
            end_event.record()
            torch.cuda.synchronize()
            elapsed_time = start_event.elapsed_time(end_event)
            MFU_log = (
                f"[{time_now}] throughput per GPU (TFLOP/s/GPU): "
                f"{FLOPS_PER_ITER_TFLOP / elapsed_time * 1000:.2f}"
            )
            if is_main(rank):
                if pbar is not None:
                    pbar.write(MFU_log)
                else:
                    print(MFU_log)

            if step % cfg.train.save_every == 1:
                # 保存前確認所有 rank 的參數均為 finite。
                bad = torch.tensor(
                    [local_model_bad(model, rank)],
                    device=device,
                    dtype=torch.int32,
                )
                if use_fsdp:
                    dist.all_reduce(bad, op=dist.ReduceOp.MAX)

                if bad.item():
                    raise RuntimeError(
                        f"refusing to save non-finite checkpoint at step {step}"
                    )

                ckpt = os.path.join(cfg.train.output_dir, f"checkpoint-{step}")
                # 所有 GPU 都要呼叫 save_checkpoint
                save_checkpoint(ckpt, model, optimizer, scheduler, scaler, step, cfg, use_fsdp=use_fsdp)
                # 1. DDP 只有主進程負責將 Checkpoint 寫入硬碟，FSDP 則不用
                if is_main(rank):
                    # save_checkpoint(ckpt, model, optimizer, scheduler, step, cfg)
                    prune_checkpoints(cfg.train.output_dir, cfg.train.save_total_limit)
                    print(f"[ckpt] saved {ckpt}")
                
                # 2. 強制所有 GPU 在這裡集合等待，確保 Rank 0 存檔完成
                if use_fsdp:
                    torch.distributed.barrier()
                
                # 3. 所有 GPU 同步清理記憶體碎片，迎接下一個階段
                torch.cuda.empty_cache()
            
            # 驗證邏輯
            if step % cfg.train.eval_every == -1 and val_loader is not None:
                val_loss, val_cml, val_rtd = evaluate(model, val_loader, device, amp_dtype, use_amp, mucodec=mucodec, style_model=style_model, cfg=cfg, pbar=pbar)
                
                # 若有多卡，需要將各卡的 loss 進行 all_reduce 平均
                if use_fsdp:
                    metrics = torch.tensor([val_loss, val_cml, val_rtd], device=device)
                    dist.all_reduce(metrics, op=dist.ReduceOp.SUM)
                    metrics /= world_size
                    val_loss, val_cml, val_rtd = metrics.tolist()

                if is_main(rank):
                    val_msg = f"[Eval] step {step} | loss={val_loss:.4f} cml={val_cml:.4f} rtd={val_rtd:.4f}"
                    if pbar is not None:
                        pbar.write(val_msg)
                    else:
                        print(val_msg)
                    
                    if writer is not None:
                        writer.add_scalar("2_Val/1_loss", val_loss, step)
                        writer.add_scalar("2_Val/2_cml_loss", val_cml, step)
                        writer.add_scalar("2_Val/3_rtd_loss", val_rtd, step)

                # 所有 GPU 同步清理記憶體碎片，迎接下一個階段
                torch.cuda.empty_cache()
            
            micro = 0

    # if is_main(rank):
    #     ckpt = os.path.join(cfg.train.output_dir, f"checkpoint-{step}")
    #     save_checkpoint(ckpt, model, optimizer, scheduler, step, cfg)
    #     print(f"[done] final checkpoint {ckpt}")
    # if use_fsdp:
    #     dist.destroy_process_group()
    ckpt = os.path.join(cfg.train.output_dir, f"checkpoint-{step}")
    save_checkpoint(ckpt, model, optimizer, scheduler, scaler, step, cfg, use_fsdp=use_fsdp)
    if is_main(rank):
        # ckpt = os.path.join(cfg.train.output_dir, f"checkpoint-{step}")
        # save_checkpoint(ckpt, model, optimizer, scheduler, step, cfg)
        print(f"[done] final checkpoint {ckpt}")
        if writer is not None:
            writer.close()  # 關閉 TensorBoard 紀錄器
        if pbar is not None:
            pbar.close()
    if use_fsdp:
        dist.destroy_process_group()


class _nullcontext:
    def __enter__(self):
        return None
    def __exit__(self, *a):
        return False


if __name__ == "__main__":
    main()
