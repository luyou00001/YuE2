# 任務可以殺掉再重跑，轉譜改成 32 個進程

每個可執行的任務都有「重跑」。正在跑的任務另外有「殺死進程」，任務欄上方也有這兩個按鈕。殺死會停掉整個行程群組，包含轉譜拉起的子行程。重跑是先殺再啟動同一個任務。

轉譜改成 8 張 V100 各 4 個進程，一共 32 個。每寫完一首 ABC 就上傳到 `s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_abc`，然後刪掉 `/cache` 裡的 mp3。失敗仍寫進 `failures.tsv`，沒有 abc 的歌下次會再轉。已經上傳過的檔會跳過。

現在伺服器上跑的還是舊的 8 個進程。這台 Mac 連不上那台機器，停不了它們，新的按鈕也要等面板重開才會出現。請在 V100 上執行：

```
pkill -f suno12w_sheetsage.py
```

面板發現任務停了、代碼也更新了，會自己重啟。然後按「32 進程批量轉譜」的重跑。已轉好的 ABC 不會重轉，沒上傳的會補傳。

面板以後的改動寫在 `.cursor/skills/yue2-v100-panel/SKILL.md`。

本次更新的文件：`public/v100_panel.py`、`public/suno12w_sheetsage.py`、`public/panel_state.json`、`public/panel_flow.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
