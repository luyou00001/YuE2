推理上面的標題改成「服務器及輸出路徑」。服務器選單和輸出路徑（含最新時間）並排，各佔一半。對聽輸出也是服務器加輸出資料夾並排，各佔一半。上面那組決定這次在哪台、寫到哪個新目錄。下面那組用來查看：換服務器就列出那台回報的輸出資料夾，換資料夾就顯示那一份的生成進度。進度放在對聽輸出下面。

遠端那台生成完成後，會出現「同步到本機」。它請對方把該資料夾打包，再拉回這台面板的 /cache/yue2_inference_outputs/同一個名字，之後就可以在這裡打開對聽。本機的輸出不用同步。對方要先跑到這次的面板，打包才會開始。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/progress.py`
- `public/panelapp/jobs.py`
- `public/panelapp/status.py`
- `public/panelapp/server.py`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
