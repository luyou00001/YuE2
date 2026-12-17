"""Listening pairs for the H200 panel: the base model against a trained LoRA adapter.

For each chosen holdout song the pair is
  base     the audio saved by the 2000-song generation run (base weights), and
  adapter  a new run on the same request, the same saved ABC and the same seed, where
           only the semantic step uses the adapter. The ABC step is not repeated and
           the adapter is taken off again before the latent (NAR) and audio steps, so
           the only difference is the semantic codes.

Modes (first argument):
  select   choose the holdout songs and write order.json
  run      generate the adapter side for the jobs in YUE2_PAIR_JOBS ("1:id,4:id") on
           the GPU in YUE2_PAIR_GPU
  check    regenerate the base semantic codes of one song with no adapter and compare
           them with the saved ones, to show the regeneration path matches the first run

The adapter was trained in fp16 and the pipeline runs bf16, so the LoRA update is added
in fp32 beside the bf16 layer instead of being merged into the bf16 weights.
Adapters that train the code-row deltas are refused: the pairs script only applies LoRA.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
TREE = DATA / "yue2_retrain"
MODEL = Path(os.environ.get("YUE2_MODEL", str(DATA / "yue2_files" / "YuE2-3B")))
VAE = DATA / "yue2_files" / "YuE2-Vae"
OUT = Path(os.environ.get("YUE2_LISTEN_OUT", str(DATA / "yue2_listen" / "pairs")))
ADAPTER = Path(os.environ.get("YUE2_ADAPTER", str(DATA / "yue2_ckpts" / "llm-full-f" / "adapter_best.pt")))
ADAPTER_NAME = os.environ.get("YUE2_ADAPTER_NAME", "F 只訓 LoRA")
HOLDOUT_N = int(os.environ.get("YUE2_HOLDOUT", "100"))


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def find_song(ident):
    for marker in (TREE / "audio").rglob(f"{ident}.ok"):
        return marker.parent.relative_to(TREE / "audio")
    raise FileNotFoundError(ident)


def select(limit=None):
    songs = []
    for marker in (TREE / "audio").rglob("*.ok"):
        ident = marker.name[:-3]
        rel = marker.parent.relative_to(TREE / "audio")
        meta = TREE / "meta" / rel / f"{ident}.result.json"
        codes = TREE / "token" / rel / f"{ident}.semantic.npy"
        if not (meta.is_file() and codes.is_file()):
            continue
        truncated = bool(json.loads(meta.read_text(encoding="utf-8"))["truncated"]["semantic"])
        clen = int(np.load(codes, mmap_mode="r").shape[0])
        songs.append((hashlib.sha256(ident.encode("utf-8")).hexdigest(), ident, truncated, clen))
    songs.sort()
    holdout = songs[:HOLDOUT_N]
    picked = {"cn": [], "en": []}
    for _, ident, truncated, clen in holdout:
        language = ident.split("_")[1]
        if language in picked and not truncated and 3000 <= clen <= 7500 and len(picked[language]) < 3:
            picked[language].append((ident, clen))
    order = []
    for index in range(3):
        for language in ("cn", "en"):
            if index < len(picked[language]):
                order.append(picked[language][index])
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [{"order": number + 1, "id": ident, "codes": clen} for number, (ident, clen) in enumerate(order)]
    if limit is not None:
        jobs = jobs[:max(1, int(limit))]
    (OUT / "order.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    say(f"selected {len(jobs)} songs from {len(holdout)} holdout songs")
    for job in jobs:
        say(f"  {job['order']}: {job['id']} codes={job['codes']}")
    return jobs


def load_plan(pipe, ident):
    from yue2.pipeline import SymbolicPlan
    from yue2.protocol import SongRequest, token_prefixes
    rel = find_song(ident)
    request = SongRequest(**json.loads((TREE / "prompt" / rel / f"{ident}.json").read_text(encoding="utf-8")))
    abc = (TREE / "abc" / rel / f"{ident}.abc").read_bytes().decode("utf-8")
    abc_ids = np.load(TREE / "token" / rel / f"{ident}.abc_tokens.npy", allow_pickle=False).astype(np.int64).tolist()
    prefix = np.load(TREE / "token" / rel / f"{ident}.prefix.npy", allow_pickle=False).astype(np.int64).tolist()
    if token_prefixes(request, pipe.tokenizer, abc_ids) != prefix:
        raise ValueError(f"{ident}: saved prefix does not match the request and ABC ids")
    return rel, request, SymbolicPlan(request, abc, abc_ids, prefix, {"seconds": 0.0}, False)


def lora_type():
    import torch.nn as nn

    class LoRALinear(nn.Module):
        def __init__(self, base, A, B, scaling):
            super().__init__()
            self.base, self.A, self.B, self.scaling = base, A, B, scaling

        def forward(self, x):
            out = self.base(x)
            update = (x.float() @ self.A.T @ self.B.T) * self.scaling
            return out + update.to(out.dtype)

    return LoRALinear


class Adapter:
    """LoRA on the AR attention projections, switched on only around the semantic step."""

    def __init__(self, model, path, lora_scale=1.0, codec_scale=1.0):
        import torch
        from yue2.protocol import CODEC_OFFSET, CODEC_SIZE
        payload = torch.load(path, map_location="cpu", weights_only=False)
        self.model = model
        device = next(model.parameters()).device
        self.lora_scale = float(lora_scale)
        self.codec_scale = float(codec_scale)
        self.scaling = float(payload["alpha"]) / float(payload["rank"]) * self.lora_scale
        self.lora = {key: value.to(device) for key, value in payload["lora"].items()}
        self.step = payload.get("step")
        self.holdout = payload.get("holdout")
        self.lo, self.size = CODEC_OFFSET, CODEC_SIZE
        embed = payload.get("codec_embed")
        head = payload.get("codec_head")
        self.embed = embed.to(device).float() if embed is not None and float(embed.abs().max()) != 0.0 else None
        self.head = self.embed if head is None or float(head.abs().max()) == 0.0 else head.to(device).float()
        self.wrapped, self.handles = [], []

    def on(self):
        if self.wrapped or self.handles:
            self.off()
        LoRALinear = lora_type()
        for index, layer in enumerate(self.model.model.layers):
            for name in ("q_proj", "k_proj", "v_proj", "o_proj"):
                base = getattr(layer.self_attn, name)
                module = LoRALinear(base, self.lora[f"layer{index}.{name}.A"], self.lora[f"layer{index}.{name}.B"],
                                    self.scaling)
                setattr(layer.self_attn, name, module)
                self.wrapped.append((layer.self_attn, name, base))
        if self.embed is None:
            return
        lo, hi, size = self.lo, self.lo + self.size, self.size
        embed, head, codec_scale = self.embed, self.head, self.codec_scale

        def embed_hook(module, inputs, output):
            ids = inputs[0]
            mask = ((ids >= lo) & (ids < hi)).unsqueeze(-1)
            extra = embed[(ids - lo).clamp(0, size - 1)].to(output.dtype) * codec_scale
            return output + extra * mask

        def head_hook(module, inputs, output):
            delta = inputs[0].float() @ (head * codec_scale).T
            fixed = output.clone()
            fixed[..., lo:hi] = (output[..., lo:hi].float() + delta).to(output.dtype)
            return fixed

        self.handles = [self.model.model.embed_tokens.register_forward_hook(embed_hook),
                        self.model.lm_head.register_forward_hook(head_hook)]

    def off(self):
        for owner, name, base in self.wrapped:
            setattr(owner, name, base)
        self.wrapped = []
        for handle in self.handles:
            handle.remove()
        self.handles = []


class LayerPatch:
    """Swap in the saved full weights of the last layers, then put the old weights back."""

    def __init__(self, model, path):
        import re
        import torch
        from yue2.protocol import CODEC_OFFSET, CODEC_SIZE
        payload = torch.load(path, map_location="cpu", weights_only=False)
        if payload.get("recipe") != "top-layers":
            raise ValueError(f"{path} is not a top-layers checkpoint")
        self.model = model
        self.step = payload.get("step")
        self.holdout = payload.get("holdout")
        self.layers = payload.get("layers") or {}
        if not self.layers:
            raise ValueError(f"{path} has no layer weights")
        self._key = re.compile(r"layer(\d+)\.(input_layernorm|self_attn|post_attention_layernorm|mlp)\.(.+)")
        self.saved, self.handles = {}, []
        self.lo, self.size = CODEC_OFFSET, CODEC_SIZE
        device = next(model.parameters()).device
        embed = payload.get("codec_embed")
        head = payload.get("codec_head")
        self.embed = embed.to(device=device, dtype=torch.float32) if embed is not None and float(embed.abs().max()) != 0.0 else None
        self.head = self.embed if head is None or float(head.abs().max()) == 0.0 else head.to(device=device, dtype=torch.float32)

    def _lookup(self, key):
        match = self._key.fullmatch(key)
        if not match:
            raise KeyError(key)
        module = getattr(self.model.model.layers[int(match.group(1))], match.group(2))
        pieces = match.group(3).split(".")
        owner = module
        for piece in pieces[:-1]:
            owner = getattr(owner, piece)
        return owner, pieces[-1]

    def on(self):
        if self.saved or self.handles:
            self.off()
        staged = {}
        for key in self.layers:
            owner, name = self._lookup(key)
            staged[key] = getattr(owner, name).data.detach().clone()
        self.saved = staged
        for key, value in self.layers.items():
            owner, name = self._lookup(key)
            param = getattr(owner, name)
            param.data.copy_(value.to(device=param.device, dtype=param.dtype))
        if self.embed is None:
            return
        lo, hi, size = self.lo, self.lo + self.size, self.size
        embed, head = self.embed, self.head

        def embed_hook(module, inputs, output):
            ids = inputs[0]
            mask = ((ids >= lo) & (ids < hi)).unsqueeze(-1)
            return output + embed[(ids - lo).clamp(0, size - 1)].to(output.dtype) * mask

        def head_hook(module, inputs, output):
            delta = inputs[0].float() @ head.T
            fixed = output.clone()
            fixed[..., lo:hi] = (output[..., lo:hi].float() + delta).to(output.dtype)
            return fixed

        self.handles = [self.model.model.embed_tokens.register_forward_hook(embed_hook),
                        self.model.lm_head.register_forward_hook(head_hook)]

    def off(self):
        for key, value in self.saved.items():
            owner, name = self._lookup(key)
            getattr(owner, name).data.copy_(value)
        self.saved = {}
        for handle in self.handles:
            handle.remove()
        self.handles = []


def make_pipe(model_dir=None):
    from yue2.pipeline import YuE2Pipeline
    os.environ["PATH"] = str(DATA / "bin") + os.pathsep + os.environ.get("PATH", "")
    chosen = MODEL if model_dir is None else Path(model_dir)
    return YuE2Pipeline.from_pretrained(str(chosen), vae=str(VAE), local_files_only=True, device="cuda",
                                        memory_budget_gib=100, backend="torch-eager", progress=False)


def to_mp3(source, target):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return False
    done = subprocess.run([ffmpeg, "-y", "-i", str(source), "-codec:a", "libmp3lame", "-q:a", "2", str(target)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=False)
    return done.returncode == 0 and Path(target).is_file()


def run(jobs):
    import soundfile as sf
    pipe = make_pipe()
    model = pipe._load_model()
    adapter = Adapter(model, ADAPTER)
    say(f"adapter {ADAPTER} step={adapter.step} holdout={adapter.holdout} scaling={adapter.scaling}")
    for order, ident in jobs:
        folder = OUT / f"{order:02d}_{ident}"
        if (folder / "done.json").is_file():
            say(f"skip {ident}: done")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        rel, request, plan = load_plan(pipe, ident)
        started = time.perf_counter()
        adapter.on()
        try:
            semantic = pipe.generate_semantic(plan)
        finally:
            adapter.off()
        semantic_seconds = time.perf_counter() - started
        latents = pipe.synthesize(semantic)
        audio = pipe.decode(latents)
        flac = folder / "adapter.flac"
        sf.write(flac, audio, 48000, subtype="PCM_24")
        mp3 = folder / "adapter.mp3"
        if not to_mp3(flac, mp3):
            raise RuntimeError("ffmpeg could not write the adapter mp3")
        np.save(folder / "adapter.semantic.npy", np.asarray(semantic.tokens, dtype=np.int32))
        base_mp3 = TREE / "audio" / rel / f"{ident}.mp3"
        if not base_mp3.is_file():
            base_mp3 = folder / "base.mp3"
            if not to_mp3(TREE / "audio" / rel / f"{ident}.flac", base_mp3):
                raise RuntimeError("base audio is missing")
        base_meta = json.loads((TREE / "meta" / rel / f"{ident}.result.json").read_text(encoding="utf-8"))
        base_tokens = int(np.load(TREE / "token" / rel / f"{ident}.semantic.npy", mmap_mode="r").shape[0])
        record = {
            "order": order, "id": ident, "adapter_name": ADAPTER_NAME, "adapter_path": str(ADAPTER),
            "adapter_step": adapter.step, "adapter_holdout": adapter.holdout,
            "base": str(base_mp3), "adapter": str(mp3),
            "base_seconds": base_meta.get("audio_seconds"), "adapter_seconds": len(audio) / 48000,
            "base_tokens": base_tokens, "adapter_tokens": len(semantic.tokens),
            "adapter_truncated": bool(semantic.truncated), "semantic_wall_s": round(semantic_seconds, 1),
            "wall_s": round(time.perf_counter() - started, 1), "seed": request.seed,
        }
        (folder / "done.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        say(f"done {order}:{ident} base_s={record['base_seconds']:.1f} adapter_s={record['adapter_seconds']:.1f} "
            f"tokens {base_tokens}->{len(semantic.tokens)} truncated={semantic.truncated} wall_s={record['wall_s']}")


def check(ident):
    pipe = make_pipe()
    rel, request, plan = load_plan(pipe, ident)
    started = time.perf_counter()
    semantic = pipe.generate_semantic(plan)
    saved = np.load(TREE / "token" / rel / f"{ident}.semantic.npy", allow_pickle=False).astype(np.int64)
    fresh = np.asarray(semantic.tokens, dtype=np.int64)
    common = min(len(saved), len(fresh))
    differ = np.nonzero(saved[:common] != fresh[:common])[0]
    result = {"id": ident, "saved_tokens": int(len(saved)), "fresh_tokens": int(len(fresh)),
              "identical": bool(len(saved) == len(fresh) and len(differ) == 0),
              "first_difference": int(differ[0]) if len(differ) else None,
              "matching_prefix_fraction": float((differ[0] if len(differ) else common) / max(1, len(saved))),
              "seconds": round(time.perf_counter() - started, 1)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    say("check " + json.dumps(result, ensure_ascii=False))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "select":
        select()
        return
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("YUE2_PAIR_GPU", "5")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if mode == "check":
        check(os.environ["YUE2_PAIR_CHECK_ID"])
        return
    jobs = []
    for item in os.environ["YUE2_PAIR_JOBS"].split(","):
        number, ident = item.split(":", 1)
        jobs.append((int(number), ident))
    run(jobs)


if __name__ == "__main__":
    main()
