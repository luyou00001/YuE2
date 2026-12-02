# 為什麼 nvitop 是 12.2，進程卻說 11.4

nvitop 讀的是核心驅動，所以顯示 CUDA 12.2。那 8 個進程印出的 `found version 11040` 是它們透過動態連結載入的 `libcuda.so.1` 回報的版本，11040 就是 CUDA 11.4。驅動是 12.2 時，Python 仍然可能先載到一份舊的相容函式庫，cu121 的 torch 就會認為驅動太舊，8 張卡全部變成沒有 CUDA 裝置。

在 34178 上，用和面板相同的 Python 執行：

```
python public/cuda_check.py
```

它會印出 nvidia-smi 的驅動版本、`LD_LIBRARY_PATH`、系統裡每一份 `libcuda.so` 的版本，以及 torch 最後實際載入的是哪一個檔案。把這份輸出貼回來。如果預設那份是 11040，而 `/usr/lib64/libcuda.so.1` 是 12020 左右，下一步就是讓提取進程改載那份 12.2 的函式庫，不必換 torch。

本次更新的文件：`public/cuda_check.py`、`public/panel_state.json`
