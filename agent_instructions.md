沒選中的分頁是白字，因為按鈕的預設字色是白，分頁自己沒改字色。現在沒選中是白底深字，選中是淺藍底深藍色字。

本地 8 卡要跑的是左邊的「最後 8 層全參數」，不是「rank-8 LoRA」。rank-8 LoRA 是現在這次只動注意力的訓練。最後 8 層全參數才是凍結前 20 層、打開第 20–27 層的那一輪。

基模選單會列出 `yue2_ckpts` 裡帶 `merge_info.json` 的目錄。拉這版、重整面板後，在「最後 8 層全參數」的基模裡選：

`llm-suno12w/20261210_v4_copy_1/merged-step005501`

服務器選本機，8 張卡保持全選，micro-batch 維持 2，輸出路徑用新的 `top8-日期時間`，不要填回合併目錄。然後按開始訓練。

若選單裡沒有這一條，表示那個目錄裡沒有 `merge_info.json` 或 `config.json`，合併還沒完成。

本次更新的文件：
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `tests/panel/browser_check.py`
