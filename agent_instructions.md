任務欄改成左邊直排、點了才換右邊的內容。三頁是：

- 批量推理：原來的六台 5 萬首和收集 id
- YuE2 訓練：原來的 LoRA 表單、開始、停止、檢視 run、曲線和推理
- 最後 8 層：同一套表單。預設最後 8 層全參數、層學習率 2e-5、碼表學習率 8e-5、暖身 500、micro-batch 2、holdout 320、save best 勾上，輸出路徑以 `top8` 開頭

基模選單仍是合併 L2 和原版。最後 8 層這一輪的起點要先合併成 `merged-step005501`，再用命令或把輸出以外的基模指到那個目錄。不要只把 top layers 改成 8、基模還留在舊的合併 L2 就開始。

服務器標題下面，「全部複製 yue2_files」旁邊多了「同步代碼到華北一」。點下去會在這台機器跑 `public/sync_code_north.py`，把目前倉庫複製到：

`s3://bucket-1857/z60109380/sun_data_processing/yue2_code/YYYYmmdd_HHMMSS`

時間是按下按鈕的那一刻，不用再手改 `20261210_v4`。進度在這台的日誌裡，最後一行是 `sync_code_done` 和完整路徑。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/server.py`
- `public/panelapp/jobs.py`
- `public/panelapp/config.py`
- `public/panelapp/procs.py`
- `public/sync_code_north.py`
- `tests/panel/browser_check.py`
