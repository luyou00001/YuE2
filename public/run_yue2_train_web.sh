#!/bin/bash
# 雲道多機多卡。動態庫路徑和 torchrun 跟 public/old_scripts/train_0831_v2_4b_roma.sh 一樣。
# 不啟動 muse，也不裝那份 NAR 的 pip 套件。不進本機的 PyTorch-2.0.0。
# 命令只留 bash 這一行和訓練參數。不要在它前面再加 cp。
#
#   bash public/run_yue2_train_web.sh --suno \
#     --epochs=10 --accum=64 --micro=1 --holdout=320 \
#     --eval_every=500 --save_every=500 --warmup=500 \
#     --rank=8 --alpha=16 --lr_lora=0.0001 --lr_codec=0.00008 --max_len=14336
#
# 表單仍填 weights_root、train_data、train_output_dir。OBS 路徑不要寫進這條命令。
export YUE2_LAUNCH_MODE=web
here=$(cd "$(dirname "$0")" && pwd)
exec bash "$here/run_yue2_train.sh" "$@"
