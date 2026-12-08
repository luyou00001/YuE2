"""Listening sets for the H200 panel: original Suno, base YuE2 and every trained v9-code model on the same songs.

Per holdout song the folder holds one mp3 per track:
  suno     the original Suno audio the request was made from (track 0 of the song)
  base     the saved audio of the base YuE2-3B generation run (official codes, official NAR)
  target   the v9 codes of the base YuE2 audio, decoded with the v9 NAR. Training learns these
           codes. They are not a re-encode of the original Suno audio.
  <key>    a trained adapter (LoRA plus the codec-row deltas), same request, same saved ABC, same seed.
           Only the semantic step uses the adapter; it is taken off again before the NAR step.
           The codes are decoded with the v9 NAR (nar_lora_joint_v9), the NAR those codes were made for.
  l1_offnar  L1 again, decoded with the official NAR, to hear what the v9 NAR contributes.

Modes (first argument):
  prepare  pick the songs, snapshot the adapters and write manifest.json
  check    teacher-forced holdout loss through this script's hooks, compared with the training log
  run      make the tracks of shard YUE2_SET_SHARD ("0/4") on the GPU in YUE2_SET_GPU

The trainer's tricks are repeated here: LoRA in fp32 beside the bf16 layers, a forward hook on the
embedding that adds the codec-row deltas, and a forward hook on lm_head that adds them to the 32768
codec columns (not to MUSIC_END). bf16 here, fp16 in training, so a small loss gap is normal.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import h200_listen_pairs as P  # noqa: E402  (defines only; its main() is guarded)

DATA = P.DATA
TREE = P.TREE
OUT = Path(os.environ.get("YUE2_SET_OUT", str(DATA / "yue2_listen" / "sets")))
CKPTS = DATA / "yue2_ckpts"
NAR_LORA = DATA / "yue2_files" / "yue2-mothersuperior-realaudio-tokenizer-v4" / "nar_lora_joint_v9.safetensors"
SUNO = DATA / "suno_12w"
HOLDOUT = TREE / "holdout_v9_100.txt"
MAX_LEN = 14336
BUDGET = int(os.environ.get("YUE2_SET_BUDGET", "45"))
EPOCH = os.environ.get("YUE2_SET_EPOCH", "04")

MODELS = [
    ("l1", "L1", CKPTS / "llm-v9code-l1" / f"adapter_epoch{EPOCH}.pt", "llm-v9code-l1"),
    ("l2", "L2", CKPTS / "llm-v9code-l2" / f"adapter_epoch{EPOCH}.pt", "llm-v9code-l2"),
    ("l3", "L3", CKPTS / "llm-v9code-l3" / f"adapter_epoch{EPOCH}.pt", "llm-v9code-l3"),
    ("l4", "L4", CKPTS / "llm-v9code-l4" / f"adapter_epoch{EPOCH}.pt", "llm-v9code-l4"),
    ("w2", "W2", CKPTS / "llm-v9code-w2" / "adapter_best.pt", "llm-v9code-w2"),
]
TRACKS = ["suno", "base", "target", "l1", "l2", "l3", "l4", "w2", "l1_offnar"]
GENERATED = ["target", "l1", "l2", "l3", "l4", "w2", "l1_offnar"]


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def folder_of(job):
    return OUT / f"{job['order']:02d}_{job['id']}"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def suno_mp3(ident):
    """The original Suno track-0 mp3 of a song: files sit in batches numbered by the row index of the jsonl."""
    with open(SUNO / "suno_12w.jsonl", encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            if f'"{ident[:-2]}"' in line and json.loads(line)["song_id"] == ident[:-2]:
                top, sub = (index // 10000) * 10000, (index // 100) * 100
                track = ident[-1]
                path = SUNO / "suno_wav" / f"batch_{top:05d}" / f"batch_{sub:05d}" / f"{ident[:-2]}_{track}.mp3"
                if path.is_file():
                    return path
    return None


def model_note(key, name, path, run):
    config = {}
    try:
        config = read_json(DATA / "yue2_retrain" / "tb_full" / run / "train_config.json")
    except (OSError, ValueError):
        pass
    import torch
    payload = torch.load(path, map_location="cpu", weights_only=False)
    holdout = (payload.get("holdout") or {}).get("all")
    parts = []
    if config:
        parts.append(f"rank {config.get('RANK')}")
        parts.append(f"每步 {config.get('ACCUM')} 首")
        parts.append(f"LoRA lr {config.get('LR_LORA')}")
        parts.append(f"訓練 {config.get('train_songs')} 首")
    return {"key": key, "name": name, "step": payload.get("step"), "holdout": holdout,
            "baseline": payload.get("holdout_baseline"), "epochs": config.get("EPOCHS"),
            "note": " · ".join(parts)}


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "adapters").mkdir(exist_ok=True)
    order = read_json(DATA / "yue2_listen" / "pairs" / "order.json")
    holdout = {line.strip() for line in HOLDOUT.read_text(encoding="utf-8").splitlines() if line.strip()}
    songs = []
    for item in order:
        if item["id"] not in holdout:
            raise SystemExit(f"{item['id']} is not in the v9 holdout")
        songs.append({"order": item["order"], "id": item["id"], "codes": item["codes"]})
    models = []
    for key, name, source, run in MODELS:
        target = OUT / "adapters" / f"{key}.pt"
        if not target.is_file():
            say(f"copy {source} -> {target}")
            shutil.copyfile(source, str(target) + ".tmp")
            os.replace(str(target) + ".tmp", target)
        info = model_note(key, name, target, run)
        info["source"] = str(source)
        models.append(info)
        say(f"{key}: step={info['step']} holdout={info['holdout']} {info['note']}")
    for job in songs:
        folder = folder_of(job)
        folder.mkdir(parents=True, exist_ok=True)
        rel = P.find_song(job["id"])
        base = TREE / "audio" / rel / f"{job['id']}.mp3"
        if not base.is_file() and not (folder / "base.mp3").is_file():
            P.to_mp3(TREE / "audio" / rel / f"{job['id']}.flac", folder / "base.mp3")
        elif not (folder / "base.mp3").is_file():
            shutil.copyfile(base, folder / "base.mp3")
        if not (folder / "suno.mp3").is_file():
            original = suno_mp3(job["id"])
            if original is None:
                say(f"no original Suno mp3 for {job['id']}")
            else:
                shutil.copyfile(original, folder / "suno.mp3")
        request = read_json(TREE / "prompt" / rel / f"{job['id']}.json")
        job["style"] = str(request.get("style") or "")[:160]
        say(f"song {job['order']} {job['id']} style={job['style'][:60]!r} "
            f"suno={'yes' if (folder / 'suno.mp3').is_file() else 'no'} base={'yes' if (folder / 'base.mp3').is_file() else 'no'}")
    write_json(OUT / "manifest.json", {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "songs": songs,
                                       "models": models, "tracks": TRACKS, "epoch": EPOCH})


# ---------------------------------------------------------------- model side

class Trained:
    """LoRA (q/k/v/o) plus the codec-row deltas of one adapter, switched on only around the semantic step."""

    def __init__(self, model, path, device="cuda"):
        # The pipeline may have moved the model to the CPU after the NAR step; it is back on the GPU
        # by the time the semantic step runs, so the adapter tensors go to the GPU explicitly.
        import torch
        from yue2.protocol import CODEC_OFFSET, CODEC_SIZE
        payload = torch.load(path, map_location="cpu", weights_only=False)
        self.model = model
        self.scaling = float(payload["alpha"]) / float(payload["rank"])
        self.lora = {key: value.to(device) for key, value in payload["lora"].items()}
        self.embed = payload["codec_embed"].to(device).float()
        head = payload.get("codec_head")
        self.head = self.embed if head is None else head.to(device).float()
        self.step, self.holdout = payload.get("step"), payload.get("holdout")
        self.lo, self.size = CODEC_OFFSET, CODEC_SIZE
        self.wrapped, self.handles = [], []

    def on(self):
        LoRALinear = P.lora_type()
        lo, hi, size = self.lo, self.lo + self.size, self.size
        for index, layer in enumerate(self.model.model.layers):
            for name in ("q_proj", "k_proj", "v_proj", "o_proj"):
                base = getattr(layer.self_attn, name)
                setattr(layer.self_attn, name, LoRALinear(base, self.lora[f"layer{index}.{name}.A"],
                                                          self.lora[f"layer{index}.{name}.B"], self.scaling))
                self.wrapped.append((layer.self_attn, name, base))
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
        for owner, name, base in self.wrapped:
            setattr(owner, name, base)
        self.wrapped = []
        for handle in self.handles:
            handle.remove()
        self.handles = []


class Nar:
    """Switches the NAR parts of the model between the official weights and the v9 LoRA version."""

    BLOCKS = [("nar_self_attn", n) for n in ("q_proj", "k_proj", "v_proj", "o_proj")] + \
             [("nar_mlp", n) for n in ("gate_proj", "up_proj", "down_proj")]

    def __init__(self, model):
        import torch
        from safetensors.torch import load_file
        self.model = model
        weights = load_file(str(NAR_LORA), device="cpu")
        self.official, self.v9 = {}, {}
        with torch.no_grad():
            for index, layer in enumerate(model.model.layers):
                for block, name in self.BLOCKS:
                    linear = getattr(getattr(layer, block), name)
                    left = weights[f"layers.{index}.{block}.{name}.lora_A"]
                    right = weights[f"layers.{index}.{block}.{name}.lora_B"]
                    delta = (right.float() @ left.float()).to(device=linear.weight.device, dtype=linear.weight.dtype)
                    key = (index, block, name)
                    self.official[key] = linear.weight.detach().clone()
                    self.v9[key] = linear.weight.detach().clone().add_(delta)
            for name in ("vae2llm", "llm2vae"):
                module = getattr(model, name)
                self.official[name] = {k: v.detach().clone() for k, v in module.state_dict().items()}
                self.v9[name] = {
                    "weight": weights[f"{name}.weight"].to(dtype=module.weight.dtype, device=module.weight.device),
                    "bias": weights[f"{name}.bias"].to(dtype=module.bias.dtype, device=module.bias.device)}
        self.state = "official"

    def use(self, which):
        import torch
        if which == self.state:
            return
        source = self.v9 if which == "v9" else self.official
        with torch.no_grad():
            for index, layer in enumerate(self.model.model.layers):
                for block, name in self.BLOCKS:
                    getattr(getattr(layer, block), name).weight.copy_(source[(index, block, name)])
            for name in ("vae2llm", "llm2vae"):
                getattr(self.model, name).load_state_dict(source[name])
        self.state = which


def make_pipe():
    from yue2.pipeline import YuE2Pipeline
    os.environ["PATH"] = str(DATA / "bin") + os.pathsep + os.environ.get("PATH", "")
    return YuE2Pipeline.from_pretrained(str(P.MODEL), vae=str(P.VAE), local_files_only=True, device="cuda",
                                        memory_budget_gib=BUDGET, backend="torch-eager", progress=False)


def jobs_for(manifest):
    jobs = []
    for song in manifest["songs"]:
        for key in GENERATED:
            jobs.append((song, key))
    return jobs


def make_track(pipe, model, nar, adapters, song, key):
    import soundfile as sf
    from yue2.pipeline import SemanticResult
    folder = folder_of(song)
    meta_path = folder / f"{key}.json"
    if meta_path.is_file():
        say(f"skip {song['id']} {key}: done")
        return
    rel, request, plan = P.load_plan(pipe, song["id"])
    started = time.perf_counter()
    decoder = "official" if key.endswith("_offnar") else "v9"
    adapter_key = key.split("_")[0]
    semantic_file = folder / f"{key.split('_')[0]}.semantic.npy"
    record = {"id": song["id"], "key": key, "decoder": decoder}
    if key == "target":
        codes = np.load(TREE / "token" / rel / f"{song['id']}.v9.npy", allow_pickle=False).astype(np.int64)
        semantic = SemanticResult(plan, codes.tolist(), {}, False)
    elif semantic_file.is_file():
        semantic = SemanticResult(plan, np.load(semantic_file).astype(np.int64).tolist(), {}, False)
        record["reused_codes"] = True
    else:
        if adapter_key not in adapters:
            adapters[adapter_key] = Trained(model, OUT / "adapters" / f"{adapter_key}.pt")
        adapter = adapters[adapter_key]
        nar.use("official")
        adapter.on()
        try:
            semantic = pipe.generate_semantic(plan)
        finally:
            adapter.off()
        partial = folder / f"{adapter_key}.partial.npy"
        np.save(partial, np.asarray(semantic.tokens, dtype=np.int32))
        partial.replace(semantic_file)
        record.update(adapter_step=adapter.step, truncated=bool(semantic.truncated))
    semantic_s = time.perf_counter() - started
    if key == "target":
        np.save(folder / "target.semantic.npy", np.asarray(semantic.tokens, dtype=np.int32))
    nar.use(decoder)
    try:
        latents = pipe.synthesize(semantic)
        audio = pipe.decode(latents)
    finally:
        nar.use("official")
    flac = folder / f"{key}.flac"
    sf.write(flac, audio, 48000, subtype="PCM_24")
    if not P.to_mp3(flac, folder / f"{key}.mp3"):
        raise RuntimeError("ffmpeg could not write the mp3")
    flac.unlink()
    record.update(tokens=len(semantic.tokens), seconds=round(len(audio) / 48000, 1),
                  semantic_wall_s=round(semantic_s, 1), wall_s=round(time.perf_counter() - started, 1),
                  seed=request.seed)
    write_json(meta_path, record)
    say(f"done {song['order']}:{song['id']} {key} tokens={record['tokens']} audio_s={record['seconds']} "
        f"wall_s={record['wall_s']}")


def run(shard):
    index, count = (int(part) for part in shard.split("/"))
    manifest = read_json(OUT / "manifest.json")
    pipe = make_pipe()
    model = pipe._load_model()
    nar = Nar(model)
    adapters = {}
    mine = [item for number, item in enumerate(jobs_for(manifest)) if number % count == index]
    say(f"shard {shard}: {len(mine)} jobs")
    for song, key in mine:
        try:
            make_track(pipe, model, nar, adapters, song, key)
        except Exception as error:  # keep going: one bad track must not stop the shard
            import traceback
            traceback.print_exc()
            say(f"FAILED {song['id']} {key}: {error!r}")
            nar.use("official")
    say("shard finished")


# ---------------------------------------------------------------- check

def check(sample):
    """Holdout loss through the pipeline's bf16 model with the hooks, base and adapter, next to the training log."""
    import torch
    import torch.nn.functional as F
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE, MUSIC_END
    manifest = read_json(OUT / "manifest.json")
    ids = [line.strip() for line in HOLDOUT.read_text(encoding="utf-8").splitlines() if line.strip()][:sample]
    where = {}
    for marker in (TREE / "audio").rglob("*.ok"):
        where[marker.name[:-3]] = marker.parent.relative_to(TREE / "audio")
    pipe = make_pipe()
    model = pipe._load_model()
    results = {}

    def song_loss(ident):
        rel = where[ident]
        prefix = np.load(TREE / "token" / rel / f"{ident}.prefix.npy").astype(np.int64)
        codes = np.load(TREE / "token" / rel / f"{ident}.v9.npy").astype(np.int64)
        truncated = bool(read_json(TREE / "meta" / rel / f"{ident}.result.json")["truncated"]["semantic"])
        count, ended = int(codes.shape[0]), not truncated
        if len(prefix) + count > MAX_LEN:
            count, ended = MAX_LEN - len(prefix), False
        full = torch.from_numpy(np.concatenate([prefix, codes[:count] + CODEC_OFFSET]))[None].cuda()
        target = codes[:count]
        if ended:
            target = np.append(target, CODEC_SIZE)
        target = torch.from_numpy(target.astype(np.int64)).cuda()
        pos = len(prefix) - 1
        with torch.no_grad():
            positions = torch.arange(full.shape[1], device="cuda")[None]
            hidden, _ = model.model(input_ids=full, position_ids=positions, use_cache=False)
            hidden = hidden[0, pos:pos + target.shape[0]]
            total = 0.0
            for start in range(0, hidden.shape[0], 1024):
                logits = model.lm_head(hidden[start:start + 1024]).float()
                cols = torch.cat([logits[:, CODEC_OFFSET:CODEC_OFFSET + CODEC_SIZE], logits[:, MUSIC_END:MUSIC_END + 1]], 1)
                total += float(F.cross_entropy(cols, target[start:start + 1024], reduction="sum"))
        return total, int(target.shape[0])

    def average(label):
        total = count = 0
        for ident in ids:
            value, n = song_loss(ident)
            total, count = total + value, count + n
        results[label] = total / count
        say(f"{label}: loss={results[label]:.4f} over {len(ids)} songs, {count} tokens")

    average("base")
    for item in manifest["models"]:
        if item["key"] not in os.environ.get("YUE2_SET_CHECK", "l2").split(","):
            continue
        adapter = Trained(model, OUT / "adapters" / f"{item['key']}.pt")
        adapter.on()
        try:
            average(item["key"])
        finally:
            adapter.off()
        say(f"  training log says holdout all={item['holdout']} baseline={item['baseline']}")
    write_json(OUT / "check.json", {"songs": len(ids), "results": results,
                                    "log": {m["key"]: {"holdout": m["holdout"], "baseline": m["baseline"]}
                                            for m in manifest["models"]}})


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "prepare":
        prepare()
        return
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("YUE2_SET_GPU", "0")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if mode == "check":
        check(int(os.environ.get("YUE2_SET_CHECK_SONGS", "100")))
        return
    run(os.environ["YUE2_SET_SHARD"])


if __name__ == "__main__":
    main()
