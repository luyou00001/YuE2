#!/usr/bin/env python3
"""Copy this repo to the North China OBS code prefix, under a new timestamp.

  python public/sync_code_north.py
  python public/sync_code_north.py 20261211_172033
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "s3://bucket-1857/z60109380/sun_data_processing/yue2_code"


def main():
    stamp = sys.argv[1] if len(sys.argv) > 1 else datetime.now().strftime("%Y%m%d_%H%M%S")
    if not stamp or "/" in stamp or stamp in (".", ".."):
        raise SystemExit("timestamp must be a single path segment")
    dest = f"{BUCKET}/{stamp}"
    print(f"copy {ROOT} -> {dest}", flush=True)
    import moxing
    moxing.file.copy_parallel(str(ROOT), dest)
    print(f"sync_code_done {dest}", flush=True)


if __name__ == "__main__":
    main()
