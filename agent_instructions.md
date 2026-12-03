# 公開目錄只准 /public/sun

這條已經寫進 `.cursorrules`，之後都會遵守：`/public` 底下只使用 `/public/sun`。venv、權重、輸出和面板日誌都只能放在那裡。不能寫到 `/public` 的其他子目錄。

先前誤放在 `/public/liubo/sun` 的內容已經整份刪掉，包括 venv、權重、ffmpeg 和面板日誌。`/public/liubo` 裡原有的其他目錄沒有動。用那個路徑開的面板已經停掉。

代碼裡不再把別的 `/public` 目錄當成後備。H200 的資料路徑改回 `/public/sun`。

現在這個帳號仍然不能建立 `/public/sun`，`mkdir` 會得到 Permission denied，而且不在 sudoers 裡。請用有權限的帳號執行：

```bash
mkdir -p /public/sun
chown sun:sun /public/sun
```

目錄建好並能寫入之後告訴我，我會只在 `/public/sun` 底下重建 venv、下載權重，再繼續推理、轉譜和語義。

本次更新的文件：`.cursorrules`、`public/v100_panel.py`、`public/h200_demo.py`、`public/h200_server.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
