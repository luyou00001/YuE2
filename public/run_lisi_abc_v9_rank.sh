#!/bin/bash
# One rank started by torchrun --no_python. Each rank sees one GPU.
set -u
export CUDA_VISIBLE_DEVICES="${LOCAL_RANK}"
export YUE2_DIST_RANK="${RANK}"
export YUE2_WORLD="${WORLD_SIZE}"
cd "${ROOT}"
exec "${PY:-python}" public/lisi_abc_v9.py
