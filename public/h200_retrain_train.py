"""Wait until the 2,000 H200 songs are generated, then train on them."""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("YUE2_DATA", "/public/sun"))
OUT = DATA / "yue2_retrain"
PACK = OUT / "train_pack"
PROGRESS = OUT / "progress.json"


def step(text):
    print(text, flush=True)


def pid_alive(path):
    try:
        os.kill(int(path.read_text(encoding="utf-8").strip()), 0)
    except (OSError, ValueError):
        return False
    return True


def wait_for_generation():
    step("wait_generation")
    names = (OUT / "logs" / "workers.txt").read_text(encoding="utf-8").split()
    while True:
        texts = []
        for name in names:
            log = OUT / "logs" / name
            texts.append(log.read_text(encoding="utf-8", errors="replace") if log.is_file() else "")
        if texts and all("worker_done" in text for text in texts):
            step("generation_done")
            return True
        group_alive = any(pid_alive(OUT / "logs" / f"gpu{gpu}_group.pid") for gpu in range(8))
        if not group_alive and texts and all(text.strip() for text in texts):
            if all(any(mark in text for mark in ("worker_done", "Traceback", "gpu_guard", "weights barrier")) for text in texts):
                step("generation_stopped")
                return False
        time.sleep(20)


def pack_examples():
    if PACK.exists():
        shutil.rmtree(PACK)
    PACK.mkdir(parents=True)
    holdout = set((OUT / "holdout.txt").read_text(encoding="utf-8").split()) if (OUT / "holdout.txt").is_file() else set()
    kept = []
    for marker in (OUT / "audio").rglob("*.ok"):
        ident = marker.name[:-3]
        rel = marker.parent.relative_to(OUT / "audio")
        prompt = OUT / "prompt" / rel / f"{ident}.json"
        abc = OUT / "abc" / rel / f"{ident}.abc"
        codes = OUT / "token" / rel / f"{ident}.semantic.npy"
        if not (prompt.is_file() and abc.is_file() and codes.is_file()):
            continue
        request = json.loads(prompt.read_text(encoding="utf-8"))
        request["id"] = ident
        request["abc"] = abc.read_text(encoding="utf-8")
        folder = PACK / ident
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "request.json").write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        shutil.copyfile(codes, folder / "semantic_v9.npy")
        kept.append(ident)
    held = [ident for ident in kept if ident in holdout]
    (PACK / "holdout.txt").write_text("\n".join(held) + "\n", encoding="utf-8")
    step(f"packed={len(kept)} holdout={len(held)}")


def main():
    if not wait_for_generation():
        raise SystemExit("generation did not finish")
    pack_examples()
    os.environ["YUE2_PILOT"] = str(PACK)
    os.environ["YUE2_CKPT"] = str(DATA / "yue2_ckpts" / "llm-v9-retrain")
    os.environ["YUE2_GPUS"] = "0"
    os.environ["YUE2_PROGRESS"] = str(PROGRESS)
    os.environ["CUDA_VISIBLE_DEVICES"] = "0"
    sys.path.insert(0, str(ROOT / "public"))
    import h200_llm_overfit
    h200_llm_overfit.train()


if __name__ == "__main__":
    main()
