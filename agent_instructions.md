全部服務器停在「還沒有日誌」，是因為每一輪狀態刷新都會去畫推理的對聽選單，而那個函數在改四欄時被刪掉了。一拋錯，後面幫每台填日誌的程式就沒跑到，畫面一直留著最初的「還沒有日誌」。函數已經補回，而且推理畫面如果再出錯，也不會再擋掉各台日誌。

hk-rl-develop-00 上的推理進度和對聽輸出沒出現，是因為這兩項之前只讀正在開面板的那台磁碟。任務在 rl-00 上跑，進度檔和輸出目錄都在那邊。現在每台會把自己的推理進度和輸出資料夾名放進回報，推理區跟你選的服務器走。

rl-00 要先跑到這次的面板，進度和選單才會出現，大概在它寫出 progress.json 之後十幾秒。對聽頁仍然讀目前這台面板的磁碟，rl-00 上的 mp3 要在那台自己的面板打開。

本次更新的文件：
- `public/panelapp/static/panel.js`
- `public/panelapp/static/panel.html`
- `public/panelapp/fleet.py`
- `public/panelapp/machines.py`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
