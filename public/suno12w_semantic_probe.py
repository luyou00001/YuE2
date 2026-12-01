"""Probe the next training step on the GPU with the most free memory.

Encodes 30 seconds with the v9 semantic head, then 10 seconds with YuE2-Vae.
Does not load YuE2-3B and refuses to start unless one GPU has 12 GiB free.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

from suno12w_v9_one import HEAD, MERT, VAE, SemanticHead, mert_features

OUT = Path("/cache/yue2_outputs/suno12w_semantic_probe/suno_cn_013117_0")
SOURCE = Path("/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/source.mp3")
MIN_FREE_MIB = 12288


def freest_gpu():
    text = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=index,memory.free", "--format=csv,noheader,nounits"],
        text=True, stderr=subprocess.DEVNULL)
    best = None
    for line in text.splitlines():
        if "," not in line:
            continue
        index, free = [part.strip() for part in line.split(",", 1)]
        pair = (int(index), int(float(free)))
        if best is None or pair[1] > best[1]:
            best = pair
    if best is None or best[1] < MIN_FREE_MIB:
        raise SystemExit(f"need {MIN_FREE_MIB} MiB free, best={best}")
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--latent-seconds", type=float, default=10.0)
    args = parser.parse_args()
    if not SOURCE.is_file():
        raise SystemExit(f"missing local audio {SOURCE}")
    if not HEAD.is_file() or not MERT.is_dir() or not VAE.is_dir():
        raise SystemExit("missing v9 head, MERT, or YuE2-Vae")
    gpu, free = freest_gpu()
    import os
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    import numpy as np
    import torch
    import torchaudio
    torch.cuda.set_per_process_memory_fraction(max(0.05, (free * 0.7) / 32768))
    print(f"probe_gpu={gpu} free_mib={free}", flush=True)
    wave, rate = torchaudio.load(str(SOURCE))
    mono = wave.float().mean(dim=0)
    if rate != 24000:
        mono = torchaudio.functional.resample(mono, rate, 24000)
    mono = mono[:int(args.seconds * 24000)]
    features = mert_features(mono)
    head = SemanticHead()
    head.load(HEAD)
    codes = head.codes(features)
    del head
    torch.cuda.empty_cache()
    OUT.mkdir(parents=True, exist_ok=True)
    np.save(OUT / "semantic.npy", codes.astype("int32"))
    print(
        f"semantic_frames={len(codes)} semantic_min={int(codes.min())} semantic_max={int(codes.max())}",
        flush=True)
    print(f"semantic_peak_gib={torch.cuda.max_memory_allocated() / 2**30:.2f}", flush=True)
    torch.cuda.reset_peak_memory_stats()
    stereo = wave.float()
    if stereo.shape[0] == 1:
        stereo = stereo.repeat(2, 1)
    stereo = stereo[:2]
    if rate != 48000:
        stereo = torchaudio.functional.resample(stereo, rate, 48000)
    stereo = stereo[:, :int(args.latent_seconds * 48000)]
    from yue2.modeling_vae import YuE2VAE
    vae = YuE2VAE.from_pretrained(VAE, decoder_only=False, device="cuda", local_files_only=True)
    latent = vae.encode(stereo.unsqueeze(0).contiguous())
    np.save(OUT / "latent.npy", latent.detach().float().cpu().numpy().astype("float32"))
    print(f"latent_shape={tuple(latent.shape)}", flush=True)
    print(f"latent_peak_gib={torch.cuda.max_memory_allocated() / 2**30:.2f}", flush=True)
    print("probe_done", flush=True)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
