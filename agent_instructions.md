## 隨機 seed

推理區預設改成「每個組合隨機 seed」。你加入的每一個權重組合，抽碼時各用一個新的隨機 seed，不再跟別的組合共用。同一首歌的樂譜仍只寫一次，用歌上的那個 seed，所以段落還對得起來，抽出來的碼不會因為 seed 相同而一樣。

每條軌的 json 會寫下實際用的 `seed`。選回「固定全部 seed」時，所有組合都用歌上的那一個數字。

公司電腦先 pull，再跑同步，然後重整。

本次更新的文件：

- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `public/panelapp/jobs.py`
- `public/train_step_listen.py`
- `tests/panel/test_custom_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
