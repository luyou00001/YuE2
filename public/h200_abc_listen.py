#!/usr/bin/env python3
"""a/b/c listening set on prompts that were not in the 10k retrain.

a  open YuE2 codes, decoded with YuE2's own decoder
b  those same codes, decoded with the open v9 decoder
c  L2 (the 10k self-distill) codes, decoded with the open v9 decoder

Songs come from /public/sun/yue2_llm_valid and are skipped when they also sit in the
retrain tree. Two Chinese and two English. Audio goes to <data>/yue2_listen/abc
and is played at /abc. GPU is YUE2_ABC_GPU (this run uses 7).
"""
from __future__ import annotations

import hashlib
import json
import os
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
OUT = DATA / "yue2_listen" / "abc"
L2 = DATA / "yue2_ckpts" / "llm-v9code-l2" / "adapter_best.pt"
PER_LANGUAGE = int(os.environ.get("YUE2_ABC_N", "2"))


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


def retrain_ids(tree):
    audio = Path(tree) / "audio"
    if not audio.is_dir():
        return set()
    return {marker.name[:-3] for marker in audio.rglob("*.ok")}


def pick_songs(valid, skip, per_language):
    """Two languages, prompts that have a score and a request and were not trained."""
    chosen = {"cn": [], "en": []}
    root = Path(valid)
    names = sorted((item.name for item in root.iterdir() if item.is_dir()),
                   key=lambda ident: hashlib.sha256(ident.encode("utf-8")).hexdigest())
    for ident in names:
        if ident in skip:
            continue
        folder = root / ident
        if not (folder / "score.abc").is_file() or not (folder / "request.json").is_file():
            continue
        language = "cn" if "_cn_" in ident else "en" if "_en_" in ident else ""
        if language in chosen and len(chosen[language]) < per_language:
            chosen[language].append(ident)
        if len(chosen["cn"]) >= per_language and len(chosen["en"]) >= per_language:
            break
    return chosen["cn"] + chosen["en"]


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


def write_audio(pipe, nar, semantic, folder, key, decoder):
    import soundfile as sf
    nar.use(decoder)
    try:
        audio = pipe.decode(pipe.synthesize(semantic))
    finally:
        nar.use("official")
    flac = folder / f"{key}.flac"
    sf.write(flac, audio, 48000, subtype="PCM_24")
    if not S.P.to_mp3(flac, folder / f"{key}.mp3"):
        raise RuntimeError("ffmpeg could not write the mp3")
    flac.unlink(missing_ok=True)
    return audio


def main():
    if not VALID.is_dir():
        raise SystemExit(f"找不到訓練集以外的 prompt：{VALID}")
    if not L2.is_file():
        raise SystemExit(f"找不到 L2 權重：{L2}")
    songs = pick_songs(VALID, retrain_ids(TREE), PER_LANGUAGE)
    if len(songs) < 2:
        raise SystemExit(f"訓練集以外的 prompt 不夠，只有 {songs}")
    OUT.mkdir(parents=True, exist_ok=True)
    manifest_songs = []
    for order, ident in enumerate(songs, start=1):
        request = read_json(VALID / ident / "request.json")
        manifest_songs.append({"order": order, "id": ident, "style": str(request.get("style") or "")[:160]})
        say(f"song {order} {ident}")
    write_json(OUT / "manifest.json", {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tracks": ["a", "b", "c"],
        "songs": manifest_songs,
        "models": [
            {"key": "a", "name": "a 開源碼 + 開源 decoder", "note": "開源 YuE2 出碼，YuE2 自己的 decoder"},
            {"key": "b", "name": "b 開源碼 + v9 decoder", "note": "和 a 同一串碼，改用開源 v9 decoder"},
            {"key": "c", "name": "c L2 碼 + v9 decoder", "note": "1 萬首自蒸餾的 L2 出碼，開源 v9 decoder"},
        ],
    })
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    pipe = S.make_pipe()
    model = pipe._load_model()
    nar = S.Nar(model)
    adapter = S.Trained(model, L2)
    for song in manifest_songs:
        ident = song["id"]
        folder = OUT / f"{song['order']:02d}_{ident}"
        folder.mkdir(parents=True, exist_ok=True)
        if all((folder / f"{key}.mp3").is_file() for key in ("a", "b", "c")):
            say(f"skip {ident}: done")
            continue
        request, plan = load_plan(pipe, ident)
        nar.use("official")
        say(f"generate open codes {ident}")
        semantic = pipe.generate_semantic(plan)
        np.save(folder / "open.semantic.npy", np.asarray(semantic.tokens, dtype=np.int32))
        for key, decoder in (("a", "official"), ("b", "v9")):
            if (folder / f"{key}.mp3").is_file():
                continue
            audio = write_audio(pipe, nar, semantic, folder, key, decoder)
            write_json(folder / f"{key}.json", {
                "id": ident, "key": key, "decoder": decoder, "tokens": len(semantic.tokens),
                "seconds": round(len(audio) / 48000, 1), "seed": request.seed,
            })
            say(f"done {song['order']}:{ident} {key} audio_s={len(audio) / 48000:.1f}")
        if not (folder / "c.mp3").is_file():
            nar.use("official")
            adapter.on()
            try:
                say(f"generate L2 codes {ident}")
                trained = pipe.generate_semantic(plan)
            finally:
                adapter.off()
            np.save(folder / "l2.semantic.npy", np.asarray(trained.tokens, dtype=np.int32))
            audio = write_audio(pipe, nar, trained, folder, "c", "v9")
            write_json(folder / "c.json", {
                "id": ident, "key": "c", "decoder": "v9", "tokens": len(trained.tokens),
                "seconds": round(len(audio) / 48000, 1), "seed": request.seed,
                "adapter": str(L2),
            })
            say(f"done {song['order']}:{ident} c audio_s={len(audio) / 48000:.1f}")
    say(f"abc listen files are in {OUT}")


if __name__ == "__main__":
    main()
