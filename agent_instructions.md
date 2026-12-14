合併 L2 就是 `llm-v9code-l2-merged`，同一個目錄。先前清單把它列了兩次：一次是固定名稱「合併 L2」，一次是掃到 `merge_info.json` 後用資料夾名再列一次。現在只留一顆「合併 L2」。

另外兩顆不是它。`.../merged-step...` 是 5501 合併出來的另一個目錄。`llm-full-v100` 是訓練輸出，裡面有 LoRA 的 step，不是基模本身。

a b c 那一排已拿掉。

歌曲下面加了一行：固定全部 seed（旁邊的數字會寫進每一首），或全部隨機 seed（每首各一個）。載入歌詞、加一首、切換選項，以及按「自動填充」，都會照目前的選法寫進 seed。

本輪選擇一開始就顯示置中的「還沒有組合」。刪到沒有的時候也是這句，位置一樣。

任務和服務器標題列的倒三角補回來了。收起時卡片縮成標題，不再留半頁空白。按「展開」時，另一格會讓出來，這一格填滿整欄。服務器清單之前被同一個版面規則壓成高度 0，所以整塊空白；現在內容區會撐開並在裡面捲動。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `public/panelapp/progress.py`
- `tests/panel/test_train_button.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
