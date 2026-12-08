H200 面板的「H200 推理與訓練」最上方現在有 11.6 萬首轉 ABC 和 v9 的進度。每張卡一行，和 V100 的每卡進度條一樣，並有剩餘時間。

剛打開時的數字是：ABC 229 / 116122，v9 236 / 116122，每首大約 228 秒，剩餘約 4 天 18 小時。這是現在 64 個 worker 擠在 4 張卡上的速度，後面每首如果變快或變慢，剩餘時間會跟著改。

GPU 4 到 7 各顯示自己走到第幾首、百分比和失敗數。重整面板後就能看到。

本次更新的文件：
- `public/panelapp/h200.py`
- `public/panelapp/static/panel.js`
- `tests/panel/test_h200_runs.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
