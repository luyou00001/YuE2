查完還不能開始練 12 萬首。OBS 檢查只回答三個檔在不在，不產生訓練樣本。

`public/h200_llm_train.py` 不讀 `suno_wav`、`suno_abc`、`suno_sem`，也不讀 `suno12w_obs_missing.tsv`。它只認生成樹裡、同一首歌都齊的這四樣：

- `audio/<batch>/<id>.ok`
- `token/<batch>/<id>.prefix.npy`（風格、歌詞、ABC 已經編成的前綴，結尾是 ABC_END 和 MUSIC_START）
- `token/<batch>/<id>.v9.npy`
- `meta/<batch>/<id>.result.json`，而且裡面有 `truncated.semantic`

缺任何一樣，這首歌直接不進清單。沒有「看到沒有 ABC 就排除」這一步。日誌裡的 `skipped` 是 GradScaler 把一步丟掉的次數，不是缺檔的歌數。

所以缺 ABC 的歌不會被自動排除。它們現在根本進不了訓練：OBS 上的 ABC 是樂譜原文，v9 是 `.sem.npy`，都還沒編成 `prefix.npy` 和 `.v9.npy`。要練 Suno，得先把有 ABC 的歌打成這種前綴，再把 `.sem.npy` 放到訓練腳本找得到的位置。沒有 ABC 的歌就在那一步不打包。這段還沒寫。

腳本可以在 V100 上跑。權重是 fp16，損失和優化器是 fp32，有 GradScaler，長歌開 gradient checkpointing，按 32GB 設計。在 V100 上對應的是：

```
YUE2_DATA=/cache YUE2_TREE=/cache/yue2_retrain python public/h200_llm_train.py
```

它載入的是 `/cache/yue2_files/YuE2-3B`，另存一份新的 LoRA，不改基模，也不讀已經合併的 L2。5 萬首生成寫的是 `semantic.npy` 和 `prefix.npy`，沒有 `.v9.npy`。用預設的 `YUE2_CODES=v9` 去掃這棵樹，歌會因為沒有 v9 檔被跳過，最後因為歌太少而停。12 萬首 Suno 還差打包，5 萬首 YuE2 還差把生成音訊編成 v9。兩條都還沒到能按下去訓練的時候。

本次沒有更新任何文件。
