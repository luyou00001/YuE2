這次不是 64 卡聯機。`train_start rank=0 world=1` 表示只起了一個行程。本機腳本 `public/run_yue2_train.sh` 會讓 node 0 以外的機器直接退出，而且從不設定 `YUE2_WORLD`，所以預設就是 1。留出是按 `歌曲序號 % world` 分的，world 為 1 時 rank 0 的 `mine=320`，64 張卡都沒有參加。

Torch 和 Cuda 那行，是本機為了 V100 改過的路徑。同一支腳本會拿掉 `LD_LIBRARY_PATH` 裡的 `/usr/local/cuda/lib64` 和 compat，再 `LD_PRELOAD` 系統的 `libcuda.so.1`，並且如果家目錄有 `PyTorch-2.0.0` 就啟動它。雲道鏡像裡的 torch 和 cuda 本來是配好的，這樣改會被平台判成版本不一致。本機這段保持不動。雲道改用新腳本 `public/run_yue2_train_web.sh`，它不改這兩個路徑，也不進那個 conda。

日誌第一行 `cp: cannot create regular file '/home/ma-user/modelarts/lib/'` 出現在我們的 banner 之前，不是訓練腳本印的。如果命令前面還有一段把檔案 cp 到那個路徑，請拿掉。

新腳本在每台機器上為每張卡各起一個行程組。rank 是 `節點編號 × 這台卡數 + 卡號`，master 用 `VC_WORKER_HOSTS` 的第一台。8 台、每台 8 卡時 world=64，320 首留出每張卡 5 首，日誌應出現 `mine=5`。沒有 `VC_WORKER_NUM` 時直接失敗，不會再悄悄變成 world=1。

另外這次留出跑完 320 首之後印了 `no usable songs`：每一首的 ABC 或 v9 都沒從 OBS 讀到，所以留出沒有分數，行程就退出了。下一輪若再遇到，日誌會寫出前幾個被跳過的 id。

雲道命令換成：

```bash
bash public/run_yue2_train_web.sh --suno \
  --epochs=10 --accum=64 --micro=1 --holdout=320 \
  --eval_every=500 --save_every=500 --warmup=20 \
  --rank=8 --alpha=16 --lr_lora=0.0001 --lr_codec=0.0005 --max_len=14336
```

不要在前面加本機的 conda activate 或 LD_LIBRARY_PATH。表單仍填 weights_root、train_data、train_output_dir。作業包要先換成含這個新腳本的代碼。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/run_yue2_train.sh`
- `public/run_yue2_train_web.sh`
- `public/run_yue2_train_web_launch.sh`
- `tests/retrain/test_train_launch.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
