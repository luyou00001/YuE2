"""Extract full-song v9 semantic codes and VAE latents on one 8-GPU server.

Two processes share each GPU. Does not load YuE2-3B and does not transcribe ABC.
Each finished song is uploaded, then the local mp3 and npy files are deleted.
`--machine` and `--machines` split the index across servers. A song already on
OBS is skipped, so another server does not encode it again.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

from suno12w_v9_one import HEAD, INDEX_DIR, MERT, OBS, VAE, SemanticHead, index_obs

OUT = Path("/cache/yue2_outputs/suno12w_semlat")
TMP = Path("/cache/yue2_outputs/suno12w_semlat_tmp")
INDEX = INDEX_DIR / "paths.tsv"
FAILURES = OUT / "failures.tsv"
OBS_SEM = "s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_sem"
OBS_LAT = "s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_lat"
RATIO = 1920
CORE_FRAMES = 750
HALO_FRAMES = 16
PER_GPU = 2
DRIVER_LIBCUDA = (
    "/usr/lib/x86_64-linux-gnu/libcuda.so.1",
    "/usr/lib64/libcuda.so.1",
)


def driver_libcuda():
    for path in DRIVER_LIBCUDA:
        if Path(path).is_file():
            return path
    return ""


def cuda_env(base):
    env = dict(base)
    library = driver_libcuda()
    parts = []
    for item in env.get("LD_LIBRARY_PATH", "").split(":"):
        if item and "/compat" not in item:
            parts.append(item)
    if library:
        parts.insert(0, str(Path(library).parent))
        preload = env.get("LD_PRELOAD", "")
        env["LD_PRELOAD"] = library if not preload else library + " " + preload
    env["LD_LIBRARY_PATH"] = ":".join(parts)
    return env


def gpu_count():
    try:
        text = subprocess.check_output(["nvidia-smi", "-L"], text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return 1
    return max(1, len([line for line in text.splitlines() if line.strip()]))


def load_rows():
    if not INDEX.is_file():
        print("index_start", flush=True)
        index_obs(INDEX)
    rows = []
    with INDEX.open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 4 and parts[3].endswith(".mp3"):
                rows.append(parts[3])
    if not rows:
        raise SystemExit("path index is empty")
    return rows


def record_failure(rel, message):
    text = " ".join(str(message).split())
    line = f"{Path(rel).stem}\t{rel}\t{text}\n"
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    with (OUT / "failures.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with FAILURES.open("a", encoding="utf-8") as handle:
            handle.write(line)
        fcntl.flock(lock, fcntl.LOCK_UN)


def sem_path(rel):
    return OUT / Path(rel).with_suffix(".sem.npy")


def lat_path(rel):
    return OUT / Path(rel).with_suffix(".lat.npy")


def obs_file_exists(mox, uri):
    for name in ("exists", "file_exists"):
        probe = getattr(mox.file, name, None)
        if probe is None:
            continue
        try:
            return bool(probe(uri))
        except Exception:
            return False
    return False


def pair_on_obs(rel):
    try:
        import moxing as mox
    except Exception:
        return False
    sem_rel = Path(rel).with_suffix(".sem.npy").as_posix()
    lat_rel = Path(rel).with_suffix(".lat.npy").as_posix()
    return obs_file_exists(mox, f"{OBS_SEM}/{sem_rel}") and obs_file_exists(mox, f"{OBS_LAT}/{lat_rel}")


def upload_pair(sem, lat):
    import moxing as mox
    sem_rel = sem.relative_to(OUT).as_posix()
    lat_rel = lat.relative_to(OUT).as_posix()
    mox.file.copy(str(sem), f"{OBS_SEM}/{sem_rel}")
    mox.file.copy(str(lat), f"{OBS_LAT}/{lat_rel}")
    Path(str(sem) + ".obs").write_text("ok\n", encoding="utf-8")
    Path(str(lat) + ".obs").write_text("ok\n", encoding="utf-8")


def copy_audio(rel, dest):
    import moxing as mox
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    mox.file.copy(f"{OBS}/{rel}", str(dest))
    if not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError("copy produced an empty file")


def load_mert():
    from transformers import AutoFeatureExtractor, AutoModel
    processor = AutoFeatureExtractor.from_pretrained(MERT, trust_remote_code=True, local_files_only=True)
    model = AutoModel.from_pretrained(MERT, trust_remote_code=True, local_files_only=True).eval().cuda()
    return processor, model


def song_features(processor, model, mono, dtype=None):
    import torch
    cast = torch.bfloat16 if dtype is None else dtype
    samples = mono.numpy()
    chunk = 24000 * 30
    pieces = []
    groups = []
    full = []
    for start in range(0, len(samples), chunk):
        piece = samples[start:start + chunk]
        if len(piece) < 24000:
            continue
        if len(piece) == chunk:
            full.append(piece)
        else:
            groups.append([piece])
    if full:
        groups.insert(0, full)
    if not groups:
        raise RuntimeError("audio is shorter than 1 second")
    with torch.inference_mode():
        for group in groups:
            batch = processor(group, sampling_rate=24000, return_tensors="pt")
            batch = {key: value.cuda() for key, value in batch.items()}
            with torch.autocast("cuda", dtype=cast):
                hidden = model(**batch, output_hidden_states=True).hidden_states[20]
            pieces.append(hidden.reshape(-1, 1024).float())
    frames = torch.cat(pieces, dim=0)
    target = int(round(len(samples) / 24000 * 25))
    resampled = torch.nn.functional.interpolate(
        frames.T.unsqueeze(0), size=max(1, target), mode="linear", align_corners=False)[0].T
    array = resampled.cpu().numpy().astype("float32")
    mean = array.mean(axis=0, keepdims=True)
    std = array.std(axis=0, keepdims=True)
    return (array - mean) / (std + 1e-5)


def encode_latent(vae, stereo):
    import torch
    if stereo.shape[0] == 1:
        stereo = stereo.repeat(2, 1)
    stereo = stereo[:2].float().cpu()
    pad = (RATIO - stereo.shape[-1] % RATIO) % RATIO
    if pad:
        stereo = torch.nn.functional.pad(stereo, (0, pad))
    frames = stereo.shape[-1] // RATIO
    if frames < 1:
        raise RuntimeError("audio is shorter than one latent frame")
    pieces = []
    start = 0
    while start < frames:
        core_end = min(start + CORE_FRAMES, frames)
        left = max(0, start - HALO_FRAMES)
        right = min(frames, core_end + HALO_FRAMES)
        chunk = stereo[:, left * RATIO:right * RATIO].unsqueeze(0).contiguous()
        latent = vae.encode(chunk)
        drop = start - left
        keep = core_end - start
        pieces.append(latent[:, :, drop:drop + keep].detach().float().cpu())
        start = core_end
    return torch.cat(pieces, dim=-1)


def encode_shard(worker, workers, gpu, machine, machines):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    import numpy as np
    import torch
    import torchaudio
    from yue2.modeling_vae import YuE2VAE
    if not torch.cuda.is_available():
        raise SystemExit(
            f"worker {worker} has no CUDA device. "
            f"LD_LIBRARY_PATH={os.environ.get('LD_LIBRARY_PATH', '')}"
        )
    torch.set_num_threads(1)
    rows = [rel for index, rel in enumerate(load_rows()) if index % machines == machine]
    rows = [rel for index, rel in enumerate(rows) if index % workers == worker]
    print(f"worker={worker} gpu={gpu} machine={machine}/{machines} assigned={len(rows)}", flush=True)
    processor, mert = load_mert()
    head = SemanticHead()
    head.load(HEAD)
    vae = YuE2VAE.from_pretrained(VAE, decoder_only=False, device="cuda", local_files_only=True)
    done = skip = fail = 0
    audio = TMP / f"worker{worker}.mp3"
    for rel in rows:
        sem = sem_path(rel)
        lat = lat_path(rel)
        sem_mark = Path(str(sem) + ".obs")
        lat_mark = Path(str(lat) + ".obs")
        try:
            if sem_mark.is_file() and lat_mark.is_file():
                skip += 1
                continue
            if pair_on_obs(rel):
                skip += 1
                continue
            if not (sem.is_file() and lat.is_file()):
                copy_audio(rel, audio)
                wave, rate = torchaudio.load(str(audio))
                mono = wave.float().mean(dim=0)
                if rate != 24000:
                    mono = torchaudio.functional.resample(mono, rate, 24000)
                codes = head.codes(song_features(processor, mert, mono.cpu()))
                if int(codes.min()) < 0 or int(codes.max()) >= 32768:
                    raise RuntimeError("semantic codes are outside 0..32767")
                sem.parent.mkdir(parents=True, exist_ok=True)
                np.save(sem, codes.astype("int32"))
                stereo = wave.float()
                if rate != 48000:
                    stereo = torchaudio.functional.resample(stereo, rate, 48000)
                latent = encode_latent(vae, stereo)
                np.save(lat, latent.numpy().astype("float32"))
            upload_pair(sem, lat)
            sem.unlink(missing_ok=True)
            lat.unlink(missing_ok=True)
            done += 1
            print(
                f"worker={worker} gpu={gpu} done={done} skip={skip} fail={fail} song={Path(rel).stem}",
                flush=True)
        except Exception as exc:
            fail += 1
            record_failure(rel, f"{type(exc).__name__}: {exc}")
            print(
                f"worker={worker} gpu={gpu} done={done} skip={skip} fail={fail} song={Path(rel).stem} "
                f"error={type(exc).__name__}: {exc}",
                flush=True)
        finally:
            audio.unlink(missing_ok=True)
            torch.cuda.empty_cache()
    print(f"worker={worker} worker_done done={done} skip={skip} fail={fail}", flush=True)


def launch(gpus, machine, machines):
    if machine < 0 or machine >= machines:
        raise SystemExit(f"machine {machine} is outside 0..{machines - 1}")
    if not HEAD.is_file() or not Path(MERT).is_dir() or not Path(VAE).is_dir():
        raise SystemExit("missing v9 head, MERT-v2-FullSong, or YuE2-Vae")
    load_rows()
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    workers = gpus * PER_GPU
    print(
        f"semantic_12w_start gpus={gpus} workers={workers} per_gpu={PER_GPU} machine={machine} machines={machines}",
        flush=True)
    processes = []
    for worker in range(workers):
        gpu = worker // PER_GPU
        env = cuda_env(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
        processes.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()),
             "--worker", str(worker), "--workers", str(workers), "--gpu", str(gpu),
             "--machine", str(machine), "--machines", str(machines)],
            cwd=ROOT, env=env))
    codes = [process.wait() for process in processes]
    if any(code != 0 for code in codes):
        print(f"semantic_12w_failed exits={codes}", flush=True)
        raise SystemExit(1)
    (OUT / "batch_done.txt").write_text(
        f"gpus={gpus}\nmachine={machine}\nmachines={machines}\n", encoding="utf-8")
    print(f"semantic_12w_done gpus={gpus} machine={machine} machines={machines}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=int, default=-1)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--gpu", type=int, default=-1)
    parser.add_argument("--gpus", type=int, default=0)
    parser.add_argument("--machine", type=int, default=0)
    parser.add_argument("--machines", type=int, default=1)
    args = parser.parse_args()
    gpus = args.gpus or min(8, gpu_count())
    if args.worker >= 0:
        gpu = args.gpu if args.gpu >= 0 else args.worker // PER_GPU
        encode_shard(args.worker, args.workers or gpus, gpu, args.machine, args.machines)
        return
    launch(gpus, args.machine, args.machines)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
