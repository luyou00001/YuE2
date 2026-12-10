等第 1000 步出現 `saved_step step=1000` 再停。這次正在跑的程式是在 500 的倍數存檔，所以會有 `adapter_step000500.pt` 和 `adapter_step001000.pt`。

停掉之後拉代碼，讓面板重開（訓練還在跑時面板不會自己重開）。然後：

- 「檢視訓練 run」用時間目錄切換，例如 `full-20261209-183358`，曲線和權重跟著換。
- 推理 GPU 可以多選。批量時各個 step 平分到這些卡，第一張卡另外推合併 L2 基模。
- 「幾首」填要推幾首。prompts 填歌的 id，逗號分隔。空著就從 `/cache/yue2_retrain` 的留出裡自動挑。
- 按「批量推理全部 step + 基模」。完成後，曲線下面的對聽頁會並排播放基模和每個 step。

訓練還佔著卡時按鈕會拒絕。

本次更新的文件：
- `public/train_step_listen.py`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `public/panelapp/static/panel.css`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
