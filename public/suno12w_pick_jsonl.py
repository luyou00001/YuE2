#!/usr/bin/env python3
"""Keep the first 10000 lines of suno_12w.jsonl.

Those lines are batch_00000. Training uses the line number as the OBS path,
so this file must stay in the original order. The fields are unchanged.

    python public/suno12w_pick_jsonl.py \
        --src /cache/suno_12w/suno_12w.jsonl \
        --dst /cache/suno_12w_picked/suno_12w.jsonl
"""
from __future__ import annotations

import argparse
from pathlib import Path


def copy_lines(src, dst, limit):
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        raise SystemExit(f"找不到 {src}")
    if limit < 1:
        raise SystemExit("行數要大於 0")
    dst.parent.mkdir(parents=True, exist_ok=True)
    kept = 0
    with src.open(encoding="utf-8") as incoming, dst.open("w", encoding="utf-8") as outgoing:
        for line in incoming:
            if not line.strip():
                continue
            if kept >= limit:
                break
            outgoing.write(line if line.endswith("\n") else line + "\n")
            kept += 1
    if kept != limit:
        raise SystemExit(f"只有 {kept} 行，不到 {limit}")
    return kept


def main():
    parser = argparse.ArgumentParser(description="Copy the first lines of suno_12w.jsonl")
    parser.add_argument("--src", required=True)
    parser.add_argument("--dst", required=True)
    parser.add_argument("--lines", type=int, default=10000)
    args = parser.parse_args()
    kept = copy_lines(args.src, args.dst, args.lines)
    print(f"wrote {kept} lines to {args.dst}")


if __name__ == "__main__":
    main()
