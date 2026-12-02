# 在 34178 抽整首語義碼和 latent

這台不重做轉譜，也不載入 YuE2-3B。8 張 GPU 各一個進程，抽整首 v9 語義碼和 VAE latent，寫完就上傳到 `suno_sem` 和 `suno_lat`，然後刪掉暫存的 mp3 和 npy。已經上傳過的歌會跳過。

等公司電腦把這次同步推到 34178 之後，在那台伺服器執行：

```
PYTHONPATH=src python public/suno12w_semantic.py
```

34456 繼續轉譜，不要在那台按「8 進程語義與 latent」的執行。

重整 `http://127.0.0.1:8765`。目前進度裡會同時有兩條：`轉譜` 是 34456，`語義` 是 34178。任務欄上方的 34178 會顯示「語義與 latent」。

本次更新的文件：`public/suno12w_semantic.py`、`public/v100_panel.py`、`public/panel_flow.json`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
