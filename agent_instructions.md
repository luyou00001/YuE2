FLOPs 那一行現在和舊網頁任務是同一句，時間也是同一種寫法：

`[2026-12-10 10:09:00] throughput per GPU (TFLOP/s/GPU): 12.50`

舊腳本裡的 `195` 是另一個模型寫死的每步計算量。這邊改成按 YuE2 這一步實際的 token 算出來，再除以這張卡的計算時間，所以數字不一樣，格式一樣。正在跑的這次要下一輪才會印出這一行。

面板的 YuE2 訓練區塊下面可以選 step 權重。留出最低的那個會標「最佳 best」。可以只推選中的那一個，也可以一次把全部 step 各推 2 首。推完打開「對聽頁」，同一首歌會並排播放合併 L2 和各個 step。訓練還佔著 8 張卡時按鈕會拒絕，避免搶顯存。拉代碼、面板重開後就能看到。這次訓練不用停。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/h200_listen_pairs.py`
- `public/train_step_listen.py`
- `public/panelapp/jobs.py`
- `public/panelapp/listen.py`
- `public/panelapp/machines.py`
- `public/panelapp/procs.py`
- `public/panelapp/progress.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `public/panelapp/static/panel.css`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `tests/retrain/test_batch_mask.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
