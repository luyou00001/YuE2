留出可以改，320 就是這次 V100 在用的數字。命令列加 `--holdout=320`。腳本現在也接受 `--micro`、`--eval_every`、`--save_every`、`--warmup`。

你現在的命令改成：

```bash
export USER=ma-user;
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:/usr/local/cuda/extras/CUPTI/lib64:/usr/local/nvidia/lib:/usr/local/nvidia/lib64:/usr/lib/x86_64-linux-gnu/
export LD_LIBRARY_PATH=/usr/local/openmpi/lib:$LD_LIBRARY_PATH;
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True;

cd /home/ma-user/modelarts/user-job-dir/20261210_v1;
source ~/anaconda3/etc/profile.d/conda.sh
conda activate PyTorch-2.0.0

bash public/run_yue2_train.sh \
  --suno \
  --epochs=10 \
  --accum=64 \
  --micro=1 \
  --holdout=320 \
  --eval_every=500 \
  --save_every=500 \
  --warmup=20 \
  --rank=8 \
  --alpha=16 \
  --lr_lora=0.0001 \
  --lr_codec=0.0005 \
  --max_len=14336
```

64 卡用 `--micro=1`。8 卡那種一次前向 4 首不要帶到 64 卡上。`--suno` 會先找表單掛上來的 train_data 裡的 `suno_12w.jsonl`，沒有才用 `/cache/suno_12w/suno_12w.jsonl`。權重如果掛上來的目錄裡有 `llm-v9code-l2-merged/config.json`，就用那份合併 L2，不用再寫 `--model`。

表單參數名請保持 `weights_root`、`train_data`、`train_output_dir`。腳本是認掛載後的目錄名 `weights_root*`、`train_data*`、`train_output_dir*`。可以加欄位，這三個名字不要改。`songbench_files` 可以留著，訓練不讀。路徑仍只填在表單，命令裡不要寫 `/ttsingsh`。

這支腳本還是只在 node 0 起一個行程。64 張卡的任務交上去仍只有一張卡在算。

本次更新的文件：
- `public/run_yue2_train.sh`
- `tests/retrain/test_train_launch.py`
