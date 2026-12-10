`public/old_scripts/train_fsdp.py` 沒有對 `/home/ma-user/modelarts/lib` 做 cp。舊任務用的是鏡像裡的 torch，以及平台設好的 RANK 和 WORLD_SIZE。`cp ... modelarts/lib/: Not a directory` 是有人把一個 .so 抄到了名叫 `lib` 的檔案上，下一行又當成目錄來抄，所以失敗。這一行在我們的 banner 前面，是執行命令裡 bash 之前的內容，或平台自己先跑的那段。

雲道腳本現在在啟動 Python 之前處理這件事：若 `lib` 或它的上一層是檔案，就刪掉，再 `mkdir -p` 建成目錄。本機 V100 那套拿掉 compat、預載 libcuda 的做法沒有加回去。

請把網頁執行命令收成只有這一行和參數，bash 前面不要再留 `cp`：

```bash
bash public/run_yue2_train_web.sh --suno \
  --epochs=10 --accum=64 --micro=1 --holdout=320 \
  --eval_every=500 --save_every=500 --warmup=20 \
  --rank=8 --alpha=16 --lr_lora=0.0001 --lr_codec=0.0005 --max_len=14336
```

這次 64 卡已經連上，模型也載入了。行程是因為 320 首留出全部沒讀到 ABC 或 v9 才退出。平台把 8 個節點都標成 Torch 和 Cuda 不匹配，那是非零退出後的標籤。lib 改回目錄之後，OBS 的函式庫才有機會載入。若下一輪仍是 `skipped=320 of 320`，那就是資料路徑，不是顯卡。

本次更新的文件：
- `public/run_yue2_train.sh`
- `public/run_yue2_train_web.sh`
- `public/run_yue2_train_web_launch.sh`
- `tests/retrain/test_train_launch.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
