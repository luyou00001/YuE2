# 一首 v9 往返可以跑了

全量 SheetSage 還沒開。任務欄在三份對聽後面加了第 9 步「一首 v9 往返」，旁邊有執行。它只處理 `suno_cn_013117` 的 track 0。

這一步會做四件事：

1. 若 `/cache/suno_12w` 裡已經有這個 mp3，就直接用。否則先把 OBS 上的檔名索引寫到 `/cache/yue2_outputs/suno12w_index/paths.tsv`，再 `mox.file.copy` 這一個檔。索引會留著，下次不用重列。
2. 用已下載的 `tokenizer_head_joint_v9.safetensors` 和本機 MERT-v2-FullSong，寫出 25 Hz 語義碼。
3. 同一份 mp3 轉 SheetSage。轉譜失敗會印 `sheetsage_error`，往返仍繼續。
4. 把 `nar_lora_joint_v9.safetensors` 加到 YuE2-3B 的 NAR 上，用這組碼解回音頻。不改基模目錄，權重只活在這次行程裡。

輸出在 `/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/`：

- `source.mp3`：這一首原曲，留著對聽
- `semantic.npy`：v9 語義碼
- `score/score.abc`：SheetSage
- `latent.npy`、`audio.flac`、`audio.mp3`：往返結果

完成後頁面的對聽區會多出「013117 原曲」和「013117 v9 往返」。日誌裡看到 `v9_one_done` 就是跑完。

同步到 V100 之後，在任務欄按「一首 v9 往返」的執行。也可以在倉庫目錄執行：

```
PYTHONPATH=src python public/suno12w_v9_one.py
```

第一次會先列 OBS 建索引，這段還沒用到 GPU。不要為了這個腳本升級 torch，也不要把 560 GB 整包拉下來。中文歌才會在 style 前補 `Mandarin, `。

本次更新的文件：`public/suno12w_v9_one.py`、`public/v100_panel.py`、`public/panel_flow.json`、`public/panel_state.json`
