雲道訓練改為直接讀 `train_data` 裡的本機檔。V100 單機的 `--suno` 仍用 mox。沒有 `--suno` 的生成樹訓練沒有改。

雲道啟動時多設 `YUE2_SUNO_LOCAL`，就是 jsonl 所在的那個目錄，並清掉 `YUE2_SUNO_CACHE`。訓練行程看到這個目錄就不再 `import mox`，也不再把歌拷到 `/cache` 或輸出目錄的 `suno_cache`。讀的路徑是：

- `{train_data}/suno_12w.jsonl`
- `{train_data}/suno_abc/suno_wav/batch_XXXXX/batch_YYYYY/歌名.abc`
- `{train_data}/suno_sem/suno_wav/batch_XXXXX/batch_YYYYY/歌名.sem.npy`

中間那層 `suno_wav` 保留。沒有檔就跳過，log 印出這個本機路徑。

本機啟動沒有 `YUE2_LAUNCH_MODE=web`，所以 `--suno` 仍是原來的 `mox.file.copy`。面板上的 V100 Suno 訓練也是這條。生成樹訓練不設 `YUE2_SUNO_JSONL`，繼續讀 `/cache/yue2_retrain`。

`train_data` 這個欄位的 OBS 目錄要同時有 jsonl、`suno_abc`、`suno_sem`。現在那次 log 的目錄只有 jsonl。作業目錄要換成這一版再跑。

本次更新的文件：
- `public/suno12w_train_data.py`
- `public/h200_llm_train.py`
- `public/run_yue2_train.sh`
- `public/run_yue2_train_web_launch.sh`
- `tests/retrain/test_suno_train_data.py`
- `tests/retrain/test_train_launch.py`
