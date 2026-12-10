選了某個 step 之後，輸出路徑下面會寫「這是續訓工作，使用當前鎖定的參數。」

輸出路徑旁邊有兩個按鈕。「最新時間」把路徑改成一條新的時間目錄，權重從選中的 step 接著訓，不改舊目錄裡的曲線和檔案。「沿用舊路徑」只在續訓時出現，把路徑設回原來那次訓練的目錄。

如果選的是較低的 step，而同一個目錄裡還有更高的 step（例如選 500，但已有 1000），又按了沿用舊路徑，提示會寫明：用同一條輸出路徑會刪掉曲線裡比這個 step 大的點，之後存檔也可能蓋掉更高 step 的權重。改成最新時間就不會動那些舊檔。

拉代碼並重開面板後才看得到。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/panelapp/jobs.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
