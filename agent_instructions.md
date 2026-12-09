兩次都沒有查到 OBS。日誌只有這一句：

```
suno_12w.jsonl not found; pass --jsonl
```

腳本先在本機找清單，只看 `/cache/suno_12w/suno_12w.jsonl` 和 `/public/sun/suno_12w/suno_12w.jsonl`。hk-train-02 上這兩個都不在，所以 `--sample 500` 和後面的全量檢查都在連 OBS 之前就退出了。

截圖的最外層和預期一致。`s3://bucket-1857/z60109380/sun_data_processing/suno_12w/` 底下是：

- `suno_wav`、`suno_abc`、`suno_sem`、`suno_lat` 四個資料夾
- `suno_12w.jsonl`，258.79 MB，2026-11-30 16:58

清單就在這四個資料夾旁邊。`suno_lat` 是 latent，這次檢查不開它。這張圖沒有點進資料夾，所以還看不出 abc 和 sem 裡面是不是 `suno_wav/batch_XXXXX/batch_YYYYY/`。那要等抽查跑起來才知道。

腳本已改成：本機沒有清單時，從 OBS 的 `suno_12w/suno_12w.jsonl` 拷到 `/cache/suno_12w/suno_12w.jsonl`（約 259 MB），再開始對檔。hk-train-02 拉到這次提交後，指令框還是貼原來兩行：

```
python public/suno12w_obs_check.py --sample 500
python public/suno12w_obs_check.py
```

日誌會先出現 `jsonl_copy_start` 和 `jsonl_bytes`，然後才是 `checked=`。抽查大約 230 條。這台還在跑的時候不要按上傳或推理。

本次更新的文件：
- `public/suno12w_obs_check.py`
- `tests/retrain/test_obs_check.py`
