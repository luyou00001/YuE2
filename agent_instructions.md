# 已經在跑

日誌開頭是 `semantic_12w_start gpus=8 workers=8`。8 張卡各 1 個進程，每張卡大約 14515 首。後面一直是 `done=... fail=0`，例如 GPU 3 已經到 `done=38`，沒有失敗。那些 transformer 和 weight_norm 的警告可以忽略。

現在單卡是 1 個 worker。你看到的峰值約 10GB，32GB 的卡再開 1 個還有餘量。我改成每卡 2 個進程，一共 16 個。不開到 3 個，因為現在的歌還短，後面較長的歌峰值可能高過 10GB，3 個會貼近 32GB。

正在跑的這 8 個進程不會自己變成 16 個。等同步完成後，在面板上對 34178 按重跑。已經上傳的歌會跳過。

本次更新的文件：`public/suno12w_semantic.py`、`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
