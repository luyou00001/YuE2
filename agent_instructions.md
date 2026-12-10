切換「檢視訓練 run」之前，曲線和進度一直停在最新那一次。狀態輪詢沒有把選中的那次傳回去，所以畫面被最新的 1016 步蓋住。現在選單會帶上那次的名字，進度、曲線、權重清單和下面的說明都換成那一次。

之前不能續訓。再按開始會重新抽 LoRA，並從第 0 步寫一條新曲線。現在可以。在權重選單選 `adapter_step001000.pt`，按「從這個 step 續訓」。輸出路徑會固定成 `full-20261209-183358` 那個目錄，當時的參數全部填回並鎖住，然後按開始訓練。它載入第 1000 步的 LoRA 和碼表，歌曲順序先空跳 1000 步，下一筆更新記成第 1001 步。曲線裡比 1000 大的點（現在的 1001 到 1016）在啟動時刪掉，第 1000 步那個點留著。

warmup 也要鎖，不能留著改。暖身只有前 20 步。第 1000 步早過了。後面的學習率是用 warmup、總步數和兩個學習率一起算出來的餘弦，改 warmup 會把 1000 步之後的學習率整段算歪。

Adam 的動量沒有寫進 step 權重，續訓後要重新累積。權重和學習率位置是接上的，頭幾個更新的步長會和當時那一下不完全一樣。

現在跑到 1016 的那個行程要先停掉。拉代碼、重開面板後，再按續訓。不要在它還跑的時候開第二次。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/panelapp/jobs.py`
- `public/panelapp/progress.py`
- `public/panelapp/status.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/retrain/test_batch_mask.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
