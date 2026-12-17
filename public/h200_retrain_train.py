"""Wait until the H200 songs are generated, then train the LM on the whole songs.

Training itself lives in h200_llm_train.py. It reads the generation tree directly,
so nothing is packed or truncated here.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("YUE2_DATA", "/public/sunchoi"))
OUT = DATA / "yue2_retrain"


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


def main():
    if not wait_for_generation():
        raise SystemExit("generation did not finish")
    os.environ.setdefault("YUE2_TRAIN_GPU", "0")
    sys.path.insert(0, str(ROOT / "public"))
    import h200_llm_train
    h200_llm_train.train()


if __name__ == "__main__":
    main()
