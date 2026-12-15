"""Fetch one Suno track, encode it with the v9 semantic head, and round-trip it.

Also transcribes that same file with SheetSage2. Does not upgrade torch, does
not download the 560 GB set, and does not print lyrics or style text.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OBS = "s3://bucket-1857/z60109380/sun_data_processing/suno_12w"
INDEX_DIR = Path("/cache/yue2_outputs/suno12w_index")
OUT_ROOT = Path("/cache/yue2_outputs/suno12w_one")
LOCAL_TREE = Path("/cache/suno_12w")
HEAD = Path("/cache/yue2_files/yue2-mothersuperior-realaudio-tokenizer-v4/tokenizer_head_joint_v9.safetensors")
LORA = Path("/cache/yue2_files/yue2-mothersuperior-realaudio-tokenizer-v4/nar_lora_joint_v9.safetensors")
MERT = Path("/cache/yue2_files/MERT-v2-FullSong")
SHEET = Path("/cache/yue2_files/SheetSage2")
MODEL = Path("/cache/yue2_files/YuE2-3B")
VAE = Path("/cache/yue2_files/YuE2-Vae")
WINDOW = 512
VOCAB = 32768
TAGS = {
    "intro": "Intro",
    "verse": "Verse",
    "pre chorus": "Pre-Chorus",
    "chorus": "Chorus",
    "bridge": "Bridge",
    "outro": "Outro",
    "interlude": "Interlude",
    "instrumental": "Instrumental",
    "hook": "Chorus",
    "refrain": "Chorus",
}


def window_starts(length, window=WINDOW):
    hop = window // 2
    starts = list(range(0, max(1, length - window + 1), hop))
    if starts[-1] + window < length:
        starts.append(max(0, length - window))
    return starts


def kept_span(start, count, length, window=WINDOW):
    quarter = window // 4
    lo = start if start == 0 else start + quarter
    hi = start + count - (0 if start + count >= length else quarter)
    return lo, hi


def section_tag(name):
    folded = name.lower()
    folded = re.sub(r"\([^)]*\)", " ", folded)
    folded = re.sub(r"[0-9]+", " ", folded)
    folded = folded.replace("_", " ").replace("-", " ")
    folded = " ".join(folded.split())
    return TAGS.get(folded, "Verse")


def lyrics_from_sections(sections):
    blocks = []
    for section in sections:
        tag = section_tag(str(section.get("section") or "Verse"))
        text = str(section.get("text") or "").strip()
        blocks.append(f"[{tag}]\n{text}" if text else f"[{tag}]")
    lyrics = "\n\n".join(blocks).strip()
    if not lyrics:
        raise SystemExit("track has no lyric sections")
    return lyrics + "\n"


def style_text(song_id, value):
    style = str(value or "").strip()
    if not style:
        raise SystemExit("track has no style")
    if song_id.startswith("suno_cn"):
        lowered = style.lower()
        if "mandarin" not in lowered and "chinese" not in lowered:
            style = "Mandarin, " + style
    return style


def read_row(path, song_id, track):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if str(row.get("song_id")) == song_id and int(row.get("track_index", -1)) == track:
                return row
    raise SystemExit(f"jsonl has no row for {song_id} track {track}")


def obs_copy(remote, local):
    import moxing as mox
    local.parent.mkdir(parents=True, exist_ok=True)
    if not local.is_file() or local.stat().st_size == 0:
        mox.file.copy(remote, str(local))
    if not local.is_file() or local.stat().st_size == 0:
        raise SystemExit(f"copy failed for {local.name}")
    return local


def ensure_jsonl():
    local = INDEX_DIR / "suno_12w.jsonl"
    cached = LOCAL_TREE / "suno_12w.jsonl"
    if local.is_file() and local.stat().st_size > 0:
        return local
    if cached.is_file() and cached.stat().st_size > 0:
        return cached
    print("jsonl_copy_start", flush=True)
    obs_copy(f"{OBS}/suno_12w.jsonl", local)
    print(f"jsonl_bytes={local.stat().st_size}", flush=True)
    return local


def parse_stem(name):
    stem = name[:-4]
    song_id, track = stem.rsplit("_", 1)
    return song_id, int(track), stem


def index_local_tree():
    found = {}
    if not LOCAL_TREE.is_dir():
        return found
    for path in LOCAL_TREE.rglob("*.mp3"):
        song_id, track, stem = parse_stem(path.name)
        rel = path.relative_to(LOCAL_TREE).as_posix()
        found[stem] = (song_id, track, rel, path)
    return found


def entry_name(item):
    text = item.decode("utf-8") if isinstance(item, bytes) else str(item)
    return text.strip().rstrip("/").split("/")[-1]


def index_obs(target):
    import moxing as mox
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tsv.partial")
    count = 0
    with temp.open("w", encoding="utf-8") as handle:
        top = f"{OBS}/suno_wav"
        for batch in sorted(entry_name(item) for item in mox.file.list_directory(top)):
            batch_uri = f"{top}/{batch}"
            if not mox.file.is_directory(batch_uri):
                continue
            for sub in sorted(entry_name(item) for item in mox.file.list_directory(batch_uri)):
                sub_uri = f"{batch_uri}/{sub}"
                if not mox.file.is_directory(sub_uri):
                    continue
                for name in sorted(entry_name(item) for item in mox.file.list_directory(sub_uri)):
                    if not name.endswith(".mp3"):
                        continue
                    song_id, track, stem = parse_stem(name)
                    rel = f"suno_wav/{batch}/{sub}/{name}"
                    handle.write(f"{stem}\t{song_id}\t{track}\t{rel}\n")
                    count += 1
                    if count % 5000 == 0:
                        print(f"indexed={count}", flush=True)
    temp.replace(target)
    print(f"index_rows={count}", flush=True)
    return count


def lookup_rel(song_id, track):
    stem = f"{song_id}_{track}"
    local = index_local_tree()
    if stem in local:
        print("source=local_tree", flush=True)
        return local[stem][2], local[stem][3]
    table = INDEX_DIR / "paths.tsv"
    if not table.is_file():
        print("index_start", flush=True)
        index_obs(table)
    with table.open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 4 and parts[0] == stem:
                return parts[3], None
    raise SystemExit(f"index has no mp3 for {stem}")


def fetch_audio(song_id, track, dest):
    if dest.is_file() and dest.stat().st_size > 0:
        print(f"source_kept={dest}", flush=True)
        return dest
    rel, local = lookup_rel(song_id, track)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if local is not None:
        shutil.copyfile(local, dest)
    else:
        print("audio_copy_start", flush=True)
        obs_copy(f"{OBS}/{rel}", dest)
    print(f"source_kept={dest} bytes={dest.stat().st_size}", flush=True)
    return dest


def load_mono(path, rate):
    import torch
    import torchaudio
    wav, source_rate = torchaudio.load(str(path))
    wav = wav.float().mean(dim=0)
    if source_rate != rate:
        wav = torchaudio.functional.resample(wav, source_rate, rate)
    return wav.cpu()


def mert_features(mono):
    import torch
    from transformers import AutoFeatureExtractor, AutoModel
    processor = AutoFeatureExtractor.from_pretrained(MERT, trust_remote_code=True, local_files_only=True)
    model = AutoModel.from_pretrained(MERT, trust_remote_code=True, local_files_only=True).eval().cuda()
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
    with torch.inference_mode():
        for group in groups:
            batch = processor(group, sampling_rate=24000, return_tensors="pt")
            batch = {key: value.cuda() for key, value in batch.items()}
            with torch.autocast("cuda", dtype=torch.bfloat16):
                hidden = model(**batch, output_hidden_states=True).hidden_states[20]
            pieces.append(hidden.reshape(-1, 1024).float())
    del model
    torch.cuda.empty_cache()
    frames = torch.cat(pieces, dim=0)
    target = int(round(len(samples) / 24000 * 25))
    resampled = torch.nn.functional.interpolate(
        frames.T.unsqueeze(0), size=target, mode="linear", align_corners=False)[0].T
    array = resampled.cpu().numpy().astype("float32")
    mean = array.mean(axis=0, keepdims=True)
    std = array.std(axis=0, keepdims=True)
    return (array - mean) / (std + 1e-5)


class SemanticHead:
    def __init__(self):
        import torch
        from torch import nn
        self.torch = torch
        self.nn = nn
        layer = nn.TransformerEncoderLayer(
            512, 8, 2048, dropout=0.1, batch_first=True, norm_first=True, activation="gelu")
        self.model = nn.Module()
        self.model.inp = nn.Linear(1024, 512)
        self.model.pos = nn.Parameter(torch.zeros(1, WINDOW, 512))
        self.model.enc = nn.TransformerEncoder(layer, 8)
        self.model.norm = nn.LayerNorm(512)
        self.model.head = nn.Linear(512, VOCAB)

    def load(self, path):
        from safetensors.torch import load_file
        weights = load_file(str(path), device="cpu")
        self.model.load_state_dict(weights, strict=True)
        self.model.eval().cuda()

    def codes(self, features, dtype=None):
        torch = self.torch
        cast = torch.bfloat16 if dtype is None else dtype
        length = len(features)
        output = torch.empty(length, dtype=torch.int64)
        with torch.inference_mode():
            for start in window_starts(length):
                count = min(WINDOW, length - start)
                window = torch.zeros(1, WINDOW, 1024, device="cuda")
                window[0, :count] = torch.tensor(features[start:start + count], device="cuda")
                with torch.autocast("cuda", dtype=cast):
                    hidden = self.model.inp(window) + self.model.pos
                    logits = self.model.head(self.model.norm(self.model.enc(hidden)))
                pred = logits[0, :count].float().argmax(dim=-1).cpu()
                lo, hi = kept_span(start, count, length)
                output[lo:hi] = pred[lo - start:hi - start]
        return output.numpy()


def encode(audio, dest):
    import numpy as np
    print("encode_start", flush=True)
    features = mert_features(load_mono(audio, 24000))
    head = SemanticHead()
    head.load(HEAD)
    codes = head.codes(features)
    del head
    import torch
    torch.cuda.empty_cache()
    if codes.min() < 0 or codes.max() >= VOCAB:
        raise SystemExit("semantic codes are outside 0..32767")
    np.save(dest, codes.astype("int32"))
    print(f"semantic_frames={len(codes)} semantic={dest}", flush=True)
    return codes


def transcribe(audio, dest):
    import torch
    from transformers import AutoModel
    print("sheetsage_start", flush=True)
    dest.mkdir(parents=True, exist_ok=True)
    model = AutoModel.from_pretrained(
        SHEET, trust_remote_code=True, local_files_only=True, base_model_path=str(MERT)
    ).eval().cuda()
    result = model.transcribe(str(audio), output_dir=str(dest), dtype="fp32")
    del model
    torch.cuda.empty_cache()
    score = dest / "score.abc"
    print(f"score_exists={score.is_file()} score_chars={score.stat().st_size if score.is_file() else 0}", flush=True)
    print(f"abc_error={result.get('abc_error')}", flush=True)


def apply_lora(model, path):
    import torch
    from safetensors.torch import load_file
    weights = load_file(str(path), device="cpu")
    blocks = [("nar_self_attn", name) for name in ("q_proj", "k_proj", "v_proj", "o_proj")]
    blocks += [("nar_mlp", name) for name in ("gate_proj", "up_proj", "down_proj")]
    with torch.no_grad():
        for index, layer in enumerate(model.model.layers):
            for block, name in blocks:
                left = weights[f"layers.{index}.{block}.{name}.lora_A"]
                right = weights[f"layers.{index}.{block}.{name}.lora_B"]
                linear = getattr(getattr(layer, block), name)
                delta = (right.float() @ left.float()).to(device=linear.weight.device, dtype=linear.weight.dtype)
                linear.weight.add_(delta)
        for name in ("vae2llm", "llm2vae"):
            module = getattr(model, name)
            module.load_state_dict({
                "weight": weights[f"{name}.weight"].to(dtype=module.weight.dtype, device=module.weight.device),
                "bias": weights[f"{name}.bias"].to(dtype=module.bias.dtype, device=module.bias.device),
            })


def roundtrip(codes, lyrics, style, song_id, track, dest):
    import numpy as np
    import soundfile as sf
    import torch
    from yue2.modeling_vae import YuE2VAE
    from yue2.modeling_yue2 import YuE2ForCausalLM
    from yue2.nar import synthesize
    from yue2.protocol import SongRequest, token_prefixes
    from yue2.tokenization_yue2 import YuE2TextTokenizer
    print("roundtrip_start", flush=True)
    tokenizer = YuE2TextTokenizer(MODEL / "qwen.tiktoken")
    request = SongRequest(style=style, lyrics=lyrics, cot="off", seed=831001, id=f"{song_id}_{track}")
    prefix = token_prefixes(request, tokenizer)
    model = YuE2ForCausalLM.from_pretrained(
        MODEL, torch_dtype=torch.bfloat16, low_cpu_mem_usage=True, local_files_only=True
    ).cuda().eval()
    apply_lora(model, LORA)
    latent = synthesize(model, prefix, [int(value) for value in codes], request.seed, steps=32)
    del model
    torch.cuda.empty_cache()
    latent = latent.detach().float().cpu()
    np.save(dest / "latent.npy", latent.numpy().astype("float32"))
    vae = YuE2VAE.from_pretrained(VAE, decoder_only=True, device="cuda", local_files_only=True)
    audio = vae.decode_tiled(latent.T.unsqueeze(0).contiguous(), core_frames=1024, halo_frames=16, output_device="cpu")
    del vae
    torch.cuda.empty_cache()
    wave = audio[0].float().clamp(-1, 1).T.numpy()
    flac = dest / "audio.flac"
    sf.write(flac, wave, 48000, subtype="PCM_24")
    mp3 = dest / "audio.mp3"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is not None:
        subprocess.run(
            [ffmpeg, "-y", "-i", str(flac), "-codec:a", "libmp3lame", "-q:a", "2", str(mp3)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    seconds = wave.shape[0] / 48000
    print(f"roundtrip_seconds={seconds:.1f} audio={mp3 if mp3.is_file() else flac}", flush=True)


def check_windows():
    for length in (1, 100, 512, 513, 1000, 4000):
        covered = set()
        for start in window_starts(length):
            count = min(WINDOW, length - start)
            lo, hi = kept_span(start, count, length)
            if not 0 <= lo < hi <= length:
                raise RuntimeError(f"bad span {length} {lo} {hi}")
            covered.update(range(lo, hi))
        if covered != set(range(length)):
            raise RuntimeError(f"uncovered frames at length {length}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--song-id", default="suno_cn_013117")
    parser.add_argument("--track", type=int, default=0)
    args = parser.parse_args()
    check_windows()
    import torch
    if not torch.cuda.is_available():
        raise SystemExit("CUDA is not available")
    for path in (HEAD, LORA, MERT, SHEET, MODEL, VAE):
        if not path.exists():
            raise SystemExit(f"missing {path}")
    torch.set_num_threads(4)
    folder = OUT_ROOT / f"{args.song_id}_{args.track}"
    folder.mkdir(parents=True, exist_ok=True)
    row = read_row(ensure_jsonl(), args.song_id, args.track)
    lyrics = lyrics_from_sections(row["sections"])
    style = style_text(args.song_id, row["style"])
    audio = fetch_audio(args.song_id, args.track, folder / "source.mp3")
    codes = encode(audio, folder / "semantic.npy")
    try:
        transcribe(audio, folder / "score")
    except Exception as exc:
        print(f"sheetsage_error={type(exc).__name__}: {exc}", flush=True)
    roundtrip(codes, lyrics, style, args.song_id, args.track, folder)
    peak = torch.cuda.max_memory_allocated() / 2**30
    print(f"peak_gib={peak:.2f}", flush=True)
    print("v9_one_done", flush=True)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
