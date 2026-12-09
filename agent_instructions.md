報錯是 PyTorch 讀到了 `/usr/local/cuda/compat` 裡的舊 `libcuda`，所以它認為驅動是 11.4（版本號 11040），載入模型後拒絕進 GPU。和基模、資料無關。啟動訓練時現在會拿掉 compat 路徑，改預載系統上的 `/usr/lib64/libcuda.so.1`，和之前抽 v9 的做法一樣。

任務區收成一塊。每個參數旁邊就是現在要用的數字，改完再按開始：

- 服務器：清單裡的任何一台。遠端的會在約 10 秒內在那台啟動
- 模式：短試（6 首，2 步）或正式（有 ABC 的約 10 萬首）
- 基模：合併 L2 的路徑，或原版 YuE2-3B 的路徑
- 輪數 2、LoRA rank 8、alpha 16、LoRA 學習率 0.0001、碼表學習率 0.0005、最長 token 14336、累積步數 8、暖身步數 20
- GPU 0 到 7，有「全選 GPU」。一張卡一個行程，多張卡各寫一份權重

進度仍在按鈕下面，會跟著你選的那台服務器更新。拉到這次提交、面板重開後再按一次短試。

本次更新的文件：
- `public/panelapp/jobs.py`
- `public/panelapp/fleet.py`
- `public/panelapp/machines.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/run_yue2_train.sh`
- `tests/panel/test_train_button.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
