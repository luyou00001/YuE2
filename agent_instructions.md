# 現在轉的是 SheetSage，不是開源 tokenizer

批量任務跑的是 SheetSage2，把混音轉成 ABC。開源 v9 tokenizer 只對 `suno_cn_013117` track 0 做過一次編碼和往返，沒有拿來轉這 12 萬首。

004 的原曲、基模、新權重三份對聽已從頁面拿掉，瀏覽器不會再去解那三條音頻。013117 的原曲和 v9 往返還留在對聽區，用來判斷這組語義碼能不能用。

面板重開後如果轉譜進程還在，下一步會顯示正在進行，只留「殺死進程」和「重跑」，不再出現「執行」。這要等面板載入這份程式之後才看得到。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
