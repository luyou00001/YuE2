#!/usr/bin/env python3
"""Decode one saved semantic.npy with several bases. Does not draw new codes.

Track Y uses the same codes three times: the merged checkpoint, the source
base named in merge_info.json, and the original YuE2-3B. Pass --run only on a
GPU machine. Without --run this prints the plan and checks the files.

  python public/listen_redecode.py --codes /path/m00.semantic.npy \
      --request public/listen_fixed/wsb_000.json \
      --out /cache/yue2_inference_outputs/track_y \
      --model merged=/cache/yue2_ckpts/.../merged-step005501 \
      --model l2=/cache/yue2_ckpts/llm-v9code-l2-merged \
      --model yue=/cache/yue2_files/YuE2-3B
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--codes", required=True)
    parser.add_argument("--request", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--model", action="append", default=[], help="name=directory, repeat for each base")
    parser.add_argument("--decoder", default="v9", choices=("v9", "official"))
    parser.add_argument("--run", action="store_true")
    return parser.parse_args(argv)


def load_request(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    abc = payload.get("abc")
    if not isinstance(abc, str) or not abc.strip():
        abc = None
    return {"id": str(payload["id"]), "tags": str(payload["tags"]), "lyrics": str(payload["lyrics"]),
            "seed": int(payload.get("seed") or 831001), "abc": abc}


def split_model(text):
    name, sep, directory = str(text).partition("=")
    if not sep or not name or not directory:
        raise SystemExit(f"model must be name=directory, got {text}")
    return name, Path(directory)


def check(args):
    codes = Path(args.codes)
    if not codes.is_file():
        raise SystemExit(f"codes missing: {codes}")
    request = load_request(args.request)
    models = [split_model(item) for item in args.model]
    if len(models) < 2:
        raise SystemExit("pass at least two --model name=directory rows")
    print(f"codes {codes} request {request['id']} seed {request['seed']} abc {'yes' if request['abc'] else 'no'}")
    print(f"decoder {args.decoder} out {args.out}")
    for name, directory in models:
        info = directory / "merge_info.json"
        source = ""
        if info.is_file():
            try:
                source = json.loads(info.read_text(encoding="utf-8")).get("source_model") or ""
            except json.JSONDecodeError:
                source = ""
        print(f"model {name} {directory} exists {directory.is_dir()} source {source or '-'}")
    if not args.run:
        print("dry plan only; pass --run on the GPU machine to decode")
    return request, models


def decode(args, request, models):
    import numpy as np
    import soundfile as sf
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    import h200_listen_pairs as pairs
    import train_step_listen as listen
    from yue2.pipeline import SemanticResult
    codes = np.load(args.codes).astype(np.int64).reshape(-1)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, directory in models:
        if not directory.is_dir():
            raise SystemExit(f"model directory missing: {directory}")
        pipe = pairs.make_pipe(directory)
        model = pipe._load_model()
        plan = pipe.plan(request=listen.song_request(request))
        semantic = SemanticResult(plan, codes.tolist(), {}, False)
        if args.decoder == "v9":
            import h200_listen_sets as sets
            nar = sets.Nar(model)
            nar.use("v9")
        audio = pipe.decode(pipe.synthesize(semantic))
        dest = out / name
        dest.mkdir(parents=True, exist_ok=True)
        wav = dest / "audio.wav"
        sf.write(wav, audio, 48000)
        np.save(dest / "semantic.npy", codes.astype(np.int32))
        print(f"wrote {wav} seconds {len(audio) / 48000:.1f}")


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    request, models = check(args)
    if args.run:
        decode(args, request, models)
    return 0


if __name__ == "__main__":
    main()
