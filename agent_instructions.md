標題上的「狀態不是有效資料，HTTP 200」是因為訓練 loss 是 nan。狀態接口仍回 200，但內容裡寫了 `NaN`，瀏覽器不把它當 JSON。

現在兩層都處理了：伺服器把 nan 改成 null；頁面就算還收到舊的 `NaN` 也能讀。拉代碼後重整畫面即可，面板程序若沒自己重開，重整也夠，因為頁面是每次從檔案讀的。

這次訓練本身仍是 nan，進度會顯示 loss 為空。要正常的 loss，還是先停止，再用上一版修好拼批的代碼重新開始。

本次更新的文件：
- `public/panelapp/server.py`
- `public/panelapp/progress.py`
- `public/panelapp/static/panel.js`
- `tests/panel/test_status_and_page.py`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
