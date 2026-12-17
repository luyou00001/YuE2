## GPU 進度

右邊點「看進度」後，每張 GPU 同時寫完成數、這張卡的總數和百分比，例如 `GPU 0　提取 6 / 10　60.0%`。上面那一行也是 `提取 12 / 19　63.2%`。字太長會換行，不再被裁掉。

正在跑的舊進程如果檔裡還沒有總數，會先顯示 `完成 / 0　0.0%`。公司電腦拉代碼、同步、重跑提取之後，才有這張卡真正的總數。

## 對聽批量下載

推理對聽頁以前沒有這個按鈕，只有訓練對聽頁有一行小字，所以在推理頁找不到。現在五個對聽頁的頁首，緊挨着「返回面板」，都有藍色按鈕「批量下載全部 mp3」：

- `/infer-listen` 推理對聽
- `/train-listen` 訓練權重對聽
- `/listen`
- `/abc`
- `/suno-check`

頁面上至少有一個 mp3 才會出現。點下去下載這個輸出裡全部音軌的 zip。

公司電腦先 pull，再跑同步，然後重整。從推理區「打開這個輸出的對聽」進去，按鈕在頁首。

本次更新的文件：

- `public/panelapp/gpuview.py`
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.css`
- `tests/panel/test_jobs.py`
- `tests/panel/test_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
