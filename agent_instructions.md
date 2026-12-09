輸出路徑現在帶啟動時間。沒改過這一欄時，正式訓練是 `/cache/yue2_ckpts/llm-suno12w/full-YYYYMMDD-HHMMSS`，短試是 `smoke-YYYYMMDD-HHMMSS`。按開始的那一刻才取時間，所以每次開始都是新目錄。

自己改過路徑的話，就用改過的，不再加時間。

這次正在跑的訓練仍寫在原來的目錄。拉代碼、面板重開後，下一次開始才會用帶時間的路徑。

本次更新的文件：
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
