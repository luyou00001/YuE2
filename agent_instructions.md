舊任務的設定檔用的是本機路徑，不是訓練中途去拉 S3。這次仍不改代碼。

`sun_0831_v2_4b.yaml` 裡的資料和權重都是 `/cache/...`：`audio_config_dir`、`train_manifest`、`val_manifest`、`mucodec_ckpt_path` 都是。平台先把表單上的路徑下到機器，訓練再讀這些目錄。

`io.py` 有兩段和 mox 有關。檔案一開頭如果裝了 moxing，會做 `mox.file.shift('os', 'mox')`，讓 `os` 的讀寫可以認 `s3://`。`s3_process` 則是路徑以 `s3://` 開頭才 `mox.file.copy` 到 `/cache/auds{本機卡號}/`，讀完就刪。yaml 裡的路徑是 `/cache`，不會走進這段。所以舊任務的正常路徑是本機檔；mox 只是路徑還寫著 s3 時的後備。

YuE2 這次按你的限制來，確認後才改：

- 表單仍只有現在的 `train_data`，不加 `abc_root`、`sem_root`。
- 訓練在這個掛載目錄裡按它已有的層級讀。jsonl 還是 `{train_data}/suno_12w.jsonl`。abc 是 `{train_data}/suno_abc/suno_wav/batch_XXXXX/batch_YYYYY/歌名.abc`，v9 是 `{train_data}/suno_sem/suno_wav/batch_XXXXX/batch_YYYYY/歌名.sem.npy`。行號對 batch 的算法不變。沒有檔就跳過，並印出這個本機路徑。
- 這條路徑不再 `import mox`，也不做 `mox.file.shift`。
- 沒有 `--suno` 的 V100 本機訓練仍讀 `/cache/yue2_retrain` 的生成樹，不碰這段。

現在 log 裡的 `train_data_1` 只有 `suno_12w.jsonl`。欄位名稱不用改，但這個欄位指到的 OBS 目錄必須同時有 jsonl、`suno_abc`、`suno_sem`。指到整棵 `suno_12w` 的話，平台會把 mp3 也先下載下來。那 1 萬行 jsonl 仍必須是原始檔的前 1 萬行，batch 編號才對得上。

本次沒有更新任何文件。
