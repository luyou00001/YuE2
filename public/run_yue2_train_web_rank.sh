#!/bin/bash
# One rank started by torchrun --no_python. torchrun would otherwise try to
# open this file with python. Maps the platform variables onto this trainer.
# RANK here is the process index. The LoRA rank stays in YUE2_RANK, which the
# parent shell exported before torchrun replaced RANK.
set -u
export YUE2_DIST_RANK="${RANK}"
export YUE2_WORLD="${WORLD_SIZE}"
export YUE2_TRAIN_GPU="${LOCAL_RANK}"
export YUE2_MASTER_ADDR="${MASTER_ADDR}"
export YUE2_MASTER_PORT="${MASTER_PORT}"
exec "${PY:-python}" public/h200_llm_train.py
