「檢視訓練 run」補上了和其他欄位一樣的左右內距，文字和選單不再貼著卡片左邊。

左邊的「進度」區塊刪掉了。批量推理的進度條改放在任務欄裡生成任務卡的「生成進度」下面，數字和剩餘時間還是同一條。

拉代碼後重整瀏覽器即可。正在跑的訓練不用停，面板也不用重開。

本次更新的文件：
- `public/panelapp/views.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/test_jobs.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
