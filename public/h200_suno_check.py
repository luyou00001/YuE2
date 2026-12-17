"""Check whether L2 is a better start than the base model on real Suno songs.

The songs are the local Suno originals in /public/sunchoi/yue2_llm_valid (style, lyrics, ABC, v9 codes).
Songs that also appear in the YuE2 retrain tree are left out, so these prompts were not in L1–L4.

  prepare   pick the loss songs and the 6 listening songs, copy the Suno mp3s, write the manifest
  loss      teacher-forced loss of the base model and of L2 on the Suno v9 codes (GPU in YUE2_SUNO_GPU)
  gen       make suno_v9, base_v9 and l2_v9 for shard YUE2_SUNO_SHARD ("0/2") on YUE2_SUNO_GPU

Listening audio goes to <data>/yue2_listen/suno_check and is played at /suno-check.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import h200_listen_sets as S  # noqa: E402

DATA = S.DATA
VALID = DATA / "yue2_llm_valid"
TREE = S.TREE
SUNO_JSONL = DATA / "suno_12w" / "suno_12w.jsonl"
OUT = DATA / "yue2_listen" / "suno_check"
L2 = DATA / "yue2_ckpts" / "llm-v9code-l2" / "adapter_best.pt"
MAX_LEN = 14336
LOSS_PER_LANGUAGE = 400
LISTEN_PER_LANGUAGE = 3


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def seed_for(ident):
    digest = hashlib.sha256(ident.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little") % (2**31)


def retrain_ids():
    return {marker.name[:-3] for marker in (TREE / "audio").rglob("*.ok")}


def eligible():
    skip = retrain_ids()
    songs = []
    for folder in VALID.iterdir():
        if not folder.is_dir():
            continue
        ident = folder.name
        if ident in skip:
            continue
        if not (folder / "semantic_v9.npy").is_file():
            continue
        if not (folder / "score.abc").is_file() or not (folder / "request.json").is_file():
            continue
        songs.append(ident)
    songs.sort(key=lambda ident: hashlib.sha256(ident.encode("utf-8")).hexdigest())
    say(f"eligible={len(songs)} skipped_retrain_ids={len(skip)}")
    return songs


def take(songs, per_language):
    chosen = {"cn": [], "en": []}
    for ident in songs:
        language = "cn" if "_cn_" in ident else "en" if "_en_" in ident else ""
        if language in chosen and len(chosen[language]) < per_language:
            chosen[language].append(ident)
    return chosen["cn"] + chosen["en"]


def mp3_index(idents):
    wanted = {}
    for ident in idents:
        song_id, _, track = ident.rpartition("_")
        wanted.setdefault(song_id, []).append((ident, track))
    found = {}
    with SUNO_JSONL.open(encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            row = json.loads(line)
            pairs = wanted.get(row.get("song_id"))
            if not pairs:
                continue
            top, sub = (index // 10000) * 10000, (index // 100) * 100
            for ident, track in pairs:
                path = (DATA / "suno_12w" / "suno_wav" / f"batch_{top:05d}" / f"batch_{sub:05d}"
                        / f"{row['song_id']}_{track}.mp3")
                if path.is_file():
                    found[ident] = path
            if len(found) == len(idents):
                break
    return found


def song_record(ident):
    request = read_json(VALID / ident / "request.json")
    return {"id": ident, "style": str(request.get("style") or "")[:160]}


def prepare():
    songs = eligible()
    loss_ids = take(songs, LOSS_PER_LANGUAGE)
    candidates = take(songs, 40)
    found = mp3_index(candidates)
    listen = []
    for language in ("cn", "en"):
        have = [ident for ident in candidates if f"_{language}_" in ident and ident in found]
        listen.extend(have[:LISTEN_PER_LANGUAGE])
    if len(listen) < 6:
        listen.extend([ident for ident in candidates if ident in found and ident not in listen][:6 - len(listen)])
    OUT.mkdir(parents=True, exist_ok=True)
    write_json(OUT / "loss_ids.json", loss_ids)
    write_json(OUT / "listen_ids.json", listen)
    manifest_songs = []
    for order, ident in enumerate(listen, start=1):
        folder = OUT / f"{order:02d}_{ident}"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "suno.mp3"
        if not target.is_file():
            shutil.copyfile(found[ident], target)
        record = song_record(ident)
        record["order"] = order
        manifest_songs.append(record)
        say(f"listen {order} {ident}")
    write_json(OUT / "manifest.json", {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tracks": ["suno", "suno_v9", "base_v9", "l2_v9"],
        "songs": manifest_songs, "models": [],
    })
    say(f"loss_songs={len(loss_ids)} listen_songs={len(listen)}")


def load_plan(pipe, ident):
    from yue2.pipeline import SymbolicPlan
    from yue2.protocol import SongRequest, token_prefixes
    folder = VALID / ident
    data = read_json(folder / "request.json")
    abc = (folder / "score.abc").read_text(encoding="utf-8")
    request = SongRequest(style=str(data.get("style") or ""), lyrics=str(data.get("lyrics") or ""),
                          abc=abc, cot="full", seed=seed_for(ident), id=ident)
    abc_ids = pipe.tokenizer.encode(abc)
    prefix = token_prefixes(request, pipe.tokenizer, abc_ids)
    return request, SymbolicPlan(request, abc, abc_ids, prefix, {"seconds": 0.0}, False)


def loss_one(pipe, model, ident):
    import torch
    import torch.nn.functional as F
    from yue2.protocol import CODEC_OFFSET, CODEC_SIZE, MUSIC_END
    _request, plan = load_plan(pipe, ident)
    codes = np.load(VALID / ident / "semantic_v9.npy", allow_pickle=False).astype(np.int64)
    if codes.ndim != 1 or codes.size < 32 or int(codes.min()) < 0 or int(codes.max()) >= CODEC_SIZE:
        return None
    count = int(codes.shape[0])
    room = MAX_LEN - len(plan.prefix)
    if room < 32:
        return None
    count = min(count, room)
    prefix = np.asarray(plan.prefix, dtype=np.int64)
    full = torch.from_numpy(np.concatenate([prefix, codes[:count] + CODEC_OFFSET]))[None].cuda()
    target = torch.from_numpy(codes[:count].astype(np.int64)).cuda()
    pos = len(prefix) - 1
    total = 0.0
    with torch.no_grad():
        positions = torch.arange(full.shape[1], device="cuda")[None]
        hidden, _ = model.model(input_ids=full, position_ids=positions, use_cache=False)
        hidden = hidden[0, pos:pos + target.shape[0]]
        for start in range(0, hidden.shape[0], 1024):
            logits = model.lm_head(hidden[start:start + 1024]).float()
            cols = torch.cat([logits[:, CODEC_OFFSET:CODEC_OFFSET + CODEC_SIZE],
                              logits[:, MUSIC_END:MUSIC_END + 1]], 1)
            total += float(F.cross_entropy(cols, target[start:start + 1024], reduction="sum"))
    return total, count


def average(pipe, model, ids, label):
    total = count = used = 0
    for ident in ids:
        try:
            result = loss_one(pipe, model, ident)
        except Exception as error:
            say(f"skip {ident}: {error!r}")
            result = None
        if result is None:
            continue
        value, n = result
        total += value
        count += n
        used += 1
    mean = total / max(1, count)
    say(f"{label}: loss={mean:.4f} songs={used} tokens={count}")
    return {"loss": mean, "songs": used, "tokens": count}


def run_loss():
    ids = read_json(OUT / "loss_ids.json")
    pipe = S.make_pipe()
    model = pipe._load_model()
    base = average(pipe, model, ids, "base")
    adapter = S.Trained(model, L2)
    adapter.on()
    try:
        trained = average(pipe, model, ids, "l2")
    finally:
        adapter.off()
    payload = {"songs": base["songs"], "tokens": base["tokens"], "base": base["loss"], "l2": trained["loss"],
               "l2_songs": trained["songs"], "l2_tokens": trained["tokens"],
               "adapter": str(L2), "finished": time.strftime("%Y-%m-%d %H:%M:%S")}
    write_json(OUT / "loss.json", payload)
    say("loss_done " + json.dumps(payload))


def run_gen(shard):
    from yue2.pipeline import SemanticResult
    import soundfile as sf
    index, count = (int(part) for part in shard.split("/"))
    manifest = read_json(OUT / "manifest.json")
    mine = [song for number, song in enumerate(manifest["songs"]) if number % count == index]
    pipe = S.make_pipe()
    model = pipe._load_model()
    nar = S.Nar(model)
    adapter = None
    say(f"shard {shard}: {len(mine)} songs")
    for song in mine:
        ident = song["id"]
        folder = OUT / f"{song['order']:02d}_{ident}"
        try:
            request, plan = load_plan(pipe, ident)
        except Exception as error:
            say(f"FAILED plan {ident}: {error!r}")
            continue
        jobs = [("suno_v9", None), ("base_v9", "base"), ("l2_v9", "l2")]
        for key, kind in jobs:
            meta_path = folder / f"{key}.json"
            if meta_path.is_file() and (folder / f"{key}.mp3").is_file():
                say(f"skip {ident} {key}")
                continue
            started = time.perf_counter()
            try:
                if kind is None:
                    codes = np.load(VALID / ident / "semantic_v9.npy").astype(np.int64)
                    semantic = SemanticResult(plan, codes.tolist(), {}, False)
                else:
                    nar.use("official")
                    if kind == "l2":
                        if adapter is None:
                            adapter = S.Trained(model, L2)
                        adapter.on()
                    try:
                        semantic = pipe.generate_semantic(plan)
                    finally:
                        if kind == "l2":
                            adapter.off()
                nar.use("v9")
                try:
                    audio = pipe.decode(pipe.synthesize(semantic))
                finally:
                    nar.use("official")
            except Exception as error:
                nar.use("official")
                say(f"FAILED {ident} {key}: {error!r}")
                continue
            flac = folder / f"{key}.flac"
            sf.write(flac, audio, 48000, subtype="PCM_24")
            if not S.P.to_mp3(flac, folder / f"{key}.mp3"):
                say(f"FAILED mp3 {ident} {key}")
                continue
            flac.unlink()
            np.save(folder / f"{key}.semantic.npy", np.asarray(semantic.tokens, dtype=np.int32))
            write_json(meta_path, {"id": ident, "key": key, "tokens": len(semantic.tokens),
                                   "seconds": round(len(audio) / 48000, 1),
                                   "wall_s": round(time.perf_counter() - started, 1), "seed": request.seed})
            say(f"done {song['order']}:{ident} {key} tokens={len(semantic.tokens)} "
                f"audio_s={len(audio) / 48000:.1f}")
    say("shard finished")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "prepare"
    if mode == "prepare":
        prepare()
        return
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("YUE2_SUNO_GPU", "6")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if mode == "loss":
        run_loss()
        return
    if mode == "gen":
        run_gen(os.environ["YUE2_SUNO_SHARD"])
        return
    raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
