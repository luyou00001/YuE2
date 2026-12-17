"""Download public weights under /public/sunchoi and prove inference, ABC, and v9 codes.

Does not use S3. Weights stay in /public/sunchoi/yue2_files. Outputs stay in
/public/sunchoi/yue2_outputs/h200_demo.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def choose_data():
    chosen = os.environ.get("YUE2_DATA", "").strip()
    if chosen:
        return Path(chosen)
    return Path("/public/sunchoi")


DATA = choose_data()
FILES = DATA / "yue2_files"
OUT = DATA / "yue2_outputs" / "h200_demo"
HEAD_DIR = FILES / "yue2-mothersuperior-realaudio-tokenizer-v4"


def step(text):
    print(text, flush=True)


def download():
    from huggingface_hub import hf_hub_download, snapshot_download

    FILES.mkdir(parents=True, exist_ok=True)
    step("download_start")
    snapshot_download("m-a-p/YuE2-3B", local_dir=str(FILES / "YuE2-3B"))
    step("download_yue2_3b")
    snapshot_download("m-a-p/YuE2-Vae", local_dir=str(FILES / "YuE2-Vae"))
    step("download_vae")
    snapshot_download(
        "m-a-p/MERT-v2-FullSong",
        revision="d8ba1c745e733b3908ce6ad16ebeb17ac7600a42",
        local_dir=str(FILES / "MERT-v2-FullSong"),
    )
    step("download_mert")
    snapshot_download(
        "m-a-p/SheetSage2",
        revision="eab522a8168e8b8b8c4856bf8609cd86198f01fe",
        local_dir=str(FILES / "SheetSage2"),
    )
    step("download_sheetsage")
    HEAD_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("tokenizer_head_joint_v9.safetensors", "nar_lora_joint_v9.safetensors"):
        hf_hub_download(
            "Mothersuperior/yue2-mothersuperior-realaudio-tokenizer-v4",
            name,
            local_dir=str(HEAD_DIR),
        )
        step(f"download_{name}")
    step("download_done")


def generate():
    audio = OUT / "audio.flac"
    if audio.is_file() and audio.stat().st_size > 0:
        step(f"generate_skip {audio}")
        return audio
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PYTHONUNBUFFERED"] = "1"
    step("generate_start")
    subprocess.check_call(
        [
            sys.executable,
            str(ROOT / "examples" / "generate.py"),
            "--model",
            str(FILES / "YuE2-3B"),
            "--vae",
            str(FILES / "YuE2-Vae"),
            "--output",
            str(OUT),
            "--device",
            "cuda",
        ],
        cwd=ROOT,
        env=env,
    )
    step(f"generate_done {audio}")
    return audio


def to_mp3(audio):
    mp3 = OUT / "audio.mp3"
    if shutil.which("ffmpeg") is None:
        step("mp3_skip no ffmpeg")
        return
    subprocess.check_call(
        ["ffmpeg", "-y", "-i", str(audio), "-codec:a", "libmp3lame", "-q:a", "4", str(mp3)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    step(f"mp3_done {mp3}")


def transcribe(audio):
    target = OUT / "sheetsage.abc"
    if target.is_file() and target.stat().st_size > 0:
        step(f"transcribe_skip {target}")
        return target
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from transformers import AutoModel

    step("transcribe_start")
    model = AutoModel.from_pretrained(
        str(FILES / "SheetSage2"),
        trust_remote_code=True,
        local_files_only=True,
        base_model_path=str(FILES / "MERT-v2-FullSong"),
    ).eval().cuda()
    scratch = OUT / "score_tmp"
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    result = model.transcribe(str(audio), output_dir=str(scratch), dtype="fp32")
    score = scratch / "score.abc"
    if not score.is_file() or score.stat().st_size == 0:
        raise RuntimeError(f"abc_error={result.get('abc_error')}")
    score.replace(target)
    shutil.rmtree(scratch, ignore_errors=True)
    step(f"transcribe_done bytes={target.stat().st_size}")
    return target


def semantic(audio):
    codes_path = OUT / "semantic_v9.npy"
    latent_path = OUT / "latent_v9.npy"
    if codes_path.is_file() and latent_path.is_file():
        step("semantic_skip")
        return
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT / "public"))
    import numpy as np
    import soundfile as sf
    import torch
    import suno12w_semantic as sem
    import suno12w_v9_one as v9
    from yue2.modeling_vae import YuE2VAE

    mert = str(FILES / "MERT-v2-FullSong")
    head = HEAD_DIR / "tokenizer_head_joint_v9.safetensors"
    vae_dir = str(FILES / "YuE2-Vae")
    v9.MERT = mert
    v9.HEAD = head
    v9.VAE = vae_dir
    sem.MERT = mert
    sem.HEAD = head
    sem.VAE = vae_dir
    step("semantic_start")
    data, rate = sf.read(str(audio), always_2d=True, dtype="float32")
    wave = torch.from_numpy(np.ascontiguousarray(data.T))
    mono = wave.mean(dim=0)
    if rate != 24000:
        new_len = max(1, int(round(mono.shape[-1] * 24000 / rate)))
        mono = torch.nn.functional.interpolate(
            mono.view(1, 1, -1), size=new_len, mode="linear", align_corners=False,
        )[0, 0]
    processor, model = sem.load_mert()
    head_model = v9.SemanticHead()
    head_model.load(head)
    codes = head_model.codes(sem.song_features(processor, model, mono.cpu()))
    np.save(codes_path, codes.astype("int32"))
    del model
    torch.cuda.empty_cache()
    vae = YuE2VAE.from_pretrained(vae_dir, decoder_only=False, device="cuda", local_files_only=True)
    stereo = wave.float()
    if rate != 48000:
        new_len = max(1, int(round(stereo.shape[-1] * 48000 / rate)))
        stereo = torch.nn.functional.interpolate(
            stereo.unsqueeze(0), size=new_len, mode="linear", align_corners=False,
        )[0]
    latent = sem.encode_latent(vae, stereo)
    np.save(latent_path, latent.numpy().astype("float32"))
    step(f"semantic_done frames={int(codes.shape[0])} latent={tuple(latent.shape)}")


def main():
    os.environ["HF_HUB_OFFLINE"] = "0"
    os.environ["TRANSFORMERS_OFFLINE"] = "0"
    os.environ.setdefault("HF_HOME", str(DATA / "hf-home"))
    ffmpeg_bin = str(DATA / "bin")
    os.environ["PATH"] = ffmpeg_bin + os.pathsep + os.environ.get("PATH", "")
    download()
    audio = generate()
    to_mp3(audio)
    transcribe(audio)
    semantic(audio)
    step("h200_demo_done")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
