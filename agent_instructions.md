hk-train-02 已標成不參與同步。推送、面板重開和狀態列都會跳過它，連不上就不會讓整次同步失敗、然後一直重試。公司電腦先拉到這次提交，正在跑的 `.\watch_sync_to_linux.ps1` 要重開一次。

合併在還有這兩個目錄的機器上跑，不用 GPU。基模不要改，結果寫到新目錄：

```
python public/suno12w_merge_adapter.py \
  --base=/cache/yue2_ckpts/llm-v9code-l2-merged \
  --adapter=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/llm-full-v100/adapter_step005501.pt \
  --dest=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/merged-step005501
```

腳本會核對這份權重是第 5501 步。完成後把 `merged-step005501` 整個目錄傳到訓練機。網頁表單的權重請指到這個目錄本身，它裡面要有 `config.json`。如果上層目錄裡還有 `llm-v9code-l2-merged`，啟動腳本會優先用那一份，top-8 就不會從 5501 開始。

這輪沒有 LoRA，所以 rank、alpha、lr_lora 拿掉。暖身改 500，碼表學習率改 0.00008，並寫下最佳檔。top 模式不會因為留出變差而提早停。

```
export USER=ma-user;
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:/usr/local/cuda/extras/CUPTI/lib64:/usr/local/nvidia/lib:/usr/local/nvidia/lib64:/usr/lib/x86_64-linux-gnu/
export LD_LIBRARY_PATH=/usr/local/openmpi/lib:$LD_LIBRARY_PATH;
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True;
cd /home/ma-user/modelarts/user-job-dir/20261210_v4;
source ~/anaconda3/etc/profile.d/conda.sh
conda activate PyTorch-2.0.0
YUE2_SAVE_BEST=1 bash public/run_yue2_train_web.sh \
  --suno \
  --epochs=10 \
  --accum=64 \
  --micro=1 \
  --holdout=320 \
  --eval_every=500 \
  --save_every=500 \
  --warmup=500 \
  --top-layers=8 \
  --lr-layers=2e-5 \
  --lr_codec=0.00008 \
  --max_len=14336
```

輸出請用表單上的新目錄，不要指回合併目錄。

本次更新的文件：
- `public/v100_servers.json`
- `v100_servers.ps1`
- `sync_to_linux.ps1`
- `open_panel_tunnel.ps1`
- `docs/v100_servers.md`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
