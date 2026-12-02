# GPU 行距收緊，日誌底部對齊

利用率和顯存改成跟 GPU 名稱兩行一樣的行高，並且上下對齊，中間不再多留一截空隙。8 張 GPU 佔的高度會短一點。

日誌黑底的底部對齊最後一張 GPU。上面那行「只顯示最後 200 行」仍留在黑底外面。

網頁圖標改成 `public/website_pic.png`。瀏覽器分頁和 `/favicon.ico` 都會用這張圖。

公司電腦同步後，重跑 `.\open_panel_tunnel.ps1` 才看得到。這只重開面板。瀏覽器仍是 `http://127.0.0.1:8765`。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
