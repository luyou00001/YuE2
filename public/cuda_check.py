"""Show which CUDA driver library this Python process actually loads.

nvitop and nvidia-smi report the kernel driver. PyTorch uses libcuda.so.1
from the dynamic linker, which can be an older compatibility library.
Run this on 34178 with the same interpreter that starts the panel job:

    python public/cuda_check.py
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path


def run(command):
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, check=False, timeout=8)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{type(exc).__name__}: {exc}"
    return completed.stdout.strip() or f"exit {completed.returncode}"


def driver_version(library):
    try:
        lib = ctypes.CDLL(library)
        version = ctypes.c_int()
        status = lib.cuDriverGetVersion(ctypes.byref(version))
        return f"status={status} version={version.value}"
    except OSError as exc:
        return f"{type(exc).__name__}: {exc}"


def main():
    print(f"executable={sys.executable}", flush=True)
    print(f"CUDA_VISIBLE_DEVICES={os.environ.get('CUDA_VISIBLE_DEVICES', '')}", flush=True)
    print(f"LD_LIBRARY_PATH={os.environ.get('LD_LIBRARY_PATH', '')}", flush=True)
    print("--- nvidia-smi ---", flush=True)
    print(run(["nvidia-smi", "--query-gpu=index,name,driver_version", "--format=csv"]), flush=True)
    header = run(["nvidia-smi"])
    print("\n".join(header.splitlines()[:8]), flush=True)
    print("--- linker libcuda ---", flush=True)
    linker = run(["ldconfig", "-p"])
    cuda_lines = [line for line in linker.splitlines() if "libcuda" in line]
    print("\n".join(cuda_lines) or linker[:500], flush=True)
    print("--- libcuda files ---", flush=True)
    roots = [
        "/usr/lib64",
        "/usr/lib/x86_64-linux-gnu",
        "/usr/local/cuda/compat",
        "/usr/local/cuda/lib64",
        str(Path(sys.prefix) / "lib"),
    ]
    for root in roots:
        folder = Path(root)
        if not folder.is_dir():
            print(f"missing {root}", flush=True)
            continue
        for path in sorted(folder.glob("libcuda.so*")):
            print(f"{path} {driver_version(str(path))}", flush=True)
    print("--- default libcuda ---", flush=True)
    print(driver_version("libcuda.so.1"), flush=True)
    print("--- torch ---", flush=True)
    import torch
    print(f"torch={torch.__version__} torch_cuda={torch.version.cuda}", flush=True)
    print(f"cuda_available={torch.cuda.is_available()} device_count={torch.cuda.device_count()}", flush=True)
    maps = Path("/proc/self/maps")
    if maps.is_file():
        loaded = sorted({line.split()[-1] for line in maps.read_text(encoding="utf-8", errors="replace").splitlines() if "libcuda" in line})
        print("loaded_libcuda=" + (", ".join(loaded) or "none"), flush=True)
    print("cuda_check_done", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
