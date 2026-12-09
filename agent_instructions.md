目前的批次是按歌算的。一次更新權重前，把 8 首歌的梯度加總，這就是畫面上的「累積步數」。沒有另外的 token batch。歌再按卡分：8 張卡時每張卡只算 1 首，所以顯存停在一首歌，大約 13GB。單卡也是一首一首算，顯存一樣。每首歌最長 14336 token，損失每 1024 token 算一塊。留出固定前 100 首。有 ABC 的大約 100339 首，拿掉留出後每輪約 12530 步。

這次改完的預設：

- 模式是正式，10 輪
- 每步 16 首。8 張卡時每張卡 2 首；單卡就是這 16 首都在那張卡上
- 每次前向 2 首，兩首墊成一個 batch 一起算，顯存會從一首的 13GB 往上走。兩首都很長、日誌出現記憶體不夠時，把這個數字改回 1
- 每隔 1000 步才算一次留出。填 0 就只在結束時算。留出損失會記在同一條曲線上，之後可以直接比
- 「留出變好才存檔」預設不勾。勾了才寫 `adapter_best.pt`，而且連續 5 次沒變好會停下
- 每一步日誌都有 `step_s`（這一步幾秒）和 `avg_s`（平均）。進度條上也有「本步 N 秒」

若現在那次還在跑，它仍是舊的每步 8 首。先停止，拉到這次提交，面板重開，再按開始。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `tests/retrain/test_batch_mask.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
