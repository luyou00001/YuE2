# 檢查結果

這台機器的驅動是 535.183.01，nvidia-smi 的 CUDA 是 12.2。`/usr/lib/x86_64-linux-gnu/libcuda.so.1` 回報 12020。torch 2.3.1+cu121 在你這個 shell 裡 `cuda_available=True`，`device_count=8`。

先前 8 個進程失敗，是因為系統裡還有 `/usr/local/cuda/compat/libcuda.so.1`，版本是 11070，而且行程也載入了 `/usr/local/cuda-11.7/compat`。cu121 若先綁到這份舊相容庫，就會報驅動太舊。nvitop 讀的是 535 那份真正的驅動，所以兩邊數字不同。

提取進程現在會拿掉路徑裡的 `compat`，並預先載入 `/usr/lib/x86_64-linux-gnu/libcuda.so.1`。沒有改 torch。

等同步完成後，在面板上對 34178 按重跑。

本次更新的文件：`public/suno12w_semantic.py`、`public/panel_state.json`
