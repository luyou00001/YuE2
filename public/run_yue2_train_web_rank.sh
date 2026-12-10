#!/bin/bash
# One rank started by torchrun. Maps the platform variables onto this trainer.
set -u
export YUE2_DIST_RANK="${RANK}"
export YUE2_WORLD="${WORLD_SIZE}"
export YUE2_TRAIN_GPU="${LOCAL_RANK}"
export YUE2_MASTER_ADDR="${MASTER_ADDR}"
export YUE2_MASTER_PORT="${MASTER_PORT}"
exec "${PY:-python}" public/h200_llm_train.py
