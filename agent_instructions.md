損失圖補上了縱軸數值、橫軸 step 和網格。標題上會寫目前的數字。另外分開畫這幾條：留出分段 holdout by length、梯度 grad norm、學習率 learning rate、每步秒數 step time、每步 token 數 labelled tokens。某一條還沒有資料就先不畫。

欄位改成中英對照：

- 服務器 server
- 模式 mode：正式 full、短試 smoke
- 基模 base model：合併 L2 merged、原版 base
- 輸出路徑 output
- 輪數 epochs
- LoRA rank、LoRA alpha
- LoRA 學習率 lr、碼表學習率 codec lr
- 最長 token max length
- 每步幾首 songs / step：一次更新權重前加總的歌數
- 每次前向幾首 micro-batch：一張卡一次前向一起算的歌數
- 留出間隔 eval every
- 暖身步數 warmup
- 留出變好才存檔 save best

輸出路徑顯示在進度條下面，也有一欄可以改。下一次開始訓練會用這欄。路徑要在 `yue2_ckpts` 裡面，不能指到基模目錄。預設是 `/cache/yue2_ckpts/llm-suno12w/full`。

這次正在跑的訓練不用停。拉代碼、面板重開後，圖和欄位就會更新。改輸出路徑要等下次按開始才生效。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/progress.py`
- `public/panelapp/jobs.py`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `tests/panel/test_jobs.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
