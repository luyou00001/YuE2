# 日誌只看末尾；這一週先不要再抽別的

畫面和每 2 秒的狀態輪詢現在只讀日誌檔尾 64KB，再留下最後 200 行。超過時會寫「只顯示最後 200 行，全文 N MB」。複製按鈕複製的是這一段，完整檔仍在 `/cache/yue2_panel/logs/`。重整後才會生效。

SheetSage 這一週產出的是 ABC。歌詞和 style 已經在 `suno_12w.jsonl`，不用再抽。MERT 的連續特徵不要整批存：一首大約 3 分鐘的歌，第 20 層特徵就有約 9MB，11 萬首會到 1TB 這個量級，而且轉譜時 MERT 算完就丟掉了。

轉譜結束後，下一輪對同一首 mp3 只留兩樣，算完就上傳並刪掉 mp3：

- v9 語義碼，每秒 25 個整數。這是自回歸後段的標籤。
- YuE2-Vae 的 25 Hz、64 維 latent。這是 NAR 的目標。

這兩樣都要再讀一次音頻。現在 8 張卡各有 4 個轉譜進程，不要同時再跑這一步。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
