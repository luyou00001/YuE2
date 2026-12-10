對，Suno 這條不再把檔寫到 `/cache`，也不寫到輸出目錄。平台已經把 `train_data` 下到本機，訓練直接開那裡的檔。這次還不改代碼。

現在的雲道作業會把每首歌拷到輸出目錄的 `suno_cache`。沒設這個目錄、而且機器上有 `/cache` 時，才落到 `/cache/yue2_outputs/suno12w_train`。舊的 `s3_process` 則寫到 `/cache/auds{卡號}/` 再刪掉。這三處暫存都不要。

確定後的改法：

- 表單仍是現在的 `train_data`，不加新欄位。
- jsonl：`{train_data}/suno_12w.jsonl`
- abc：`{train_data}/suno_abc/suno_wav/batch_XXXXX/batch_YYYYY/歌名.abc`
- v9：`{train_data}/suno_sem/suno_wav/batch_XXXXX/batch_YYYYY/歌名.sem.npy`
- 中間那層 `suno_wav` 保留。行號對 batch 的算法不變。沒有檔就跳過，並印出這個本機路徑。
- 訓練行程不再 `import mox`，不做 `mox.file.shift`，也不再 `mox.file.copy`。
- 沒有 `--suno` 的 V100 本機訓練仍讀 `/cache/yue2_retrain` 的生成樹，不讀 Suno 的 abc，也不寫 `suno_cache`。

`train_data` 這個欄位指到的 OBS 目錄要同時有 jsonl、`suno_abc`、`suno_sem`。現在 log 裡那個目錄只有 jsonl。指到整棵 `suno_12w` 會把 mp3 也先下載下來。那 1 萬行 jsonl 仍要是原始檔的前 1 萬行。

本次沒有更新任何文件。
