基模選單現在除了原版和合併 L2，會列出每次訓練存下的 step 權重，例如 `step 1000　full-20261209-183358`。

選中一個 step 之後，模式、輸出路徑和下面的參數會填成那一次訓練的數值並鎖住，不能改。開始按鈕的文字改成「從 step 1000 續訓」。選回合併 L2 或原版，參數解鎖，按鈕回到「開始訓練」，輸出路徑也回到一條新的時間目錄。

單獨的「從這個 step 續訓」按鈕已拿掉。推理用的權重選單還在曲線下面，那個只負責對聽。

拉代碼並重開面板後才看得到這些選項。現在跑到 1016 的行程要先停掉，再從基模選 step 1000 續訓。

本次更新的文件：
- `public/panelapp/progress.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
