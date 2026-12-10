舊的 `train_0831_v2_4b_roma.sh` 沒有去抄 `modelarts/lib`。它做兩件事：把 `LD_LIBRARY_PATH` 設成 `/usr/local/cuda/lib64`、`/usr/local/nvidia/lib64` 和系統庫，再用 `torchrun` 按 `VC_WORKER_NUM`、`VC_TASK_INDEX`、`VC_WORKER_HOSTS` 拉起，每台 `--nproc_per_node 8`。

雲道腳本現在跟這兩件事對齊。本機 V100 那支仍舊拿掉 compat，沒有套用這份路徑。沒有 `conda activate muse`，也沒有安裝 av、pypinyin、encodec 那些 NAR 套件，那些不屬於這次的 YuE2 訓練。

執行命令還是：

```bash
bash public/run_yue2_train_web.sh --suno \
  --epochs=10 --accum=64 --micro=1 --holdout=320 \
  --eval_every=500 --save_every=500 --warmup=20 \
  --rank=8 --alpha=16 --lr_lora=0.0001 --lr_codec=0.0005 --max_len=14336
```

bash 前面不要再加 `cp`。作業包換成這次的代碼再提交。

本次更新的文件：
- `public/run_yue2_train_web.sh`
- `public/run_yue2_train_web_launch.sh`
- `public/run_yue2_train_web_rank.sh`
- `tests/retrain/test_train_launch.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
