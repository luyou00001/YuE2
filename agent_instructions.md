對聽頁每首歌改成基模在最上面，下面按 step 由小到大。step 1000 會排在 step 500 下面。以前用文字排序，`s1000` 會排到 `s500` 前面。

訓練曲線改成一行兩張，左右各一半，每張高度都是 160px。

這次只動到兩張卡，是因為工作是按權重檔分的。日誌裡 GPU 0 拿了基模加 `adapter_step000500.pt`，另一張卡拿另一個 step。其餘勾選的卡沒有權重檔可推，所以空著。一首約 8 分鐘，兩首歌再乘上基模和 step，就全部堆在這兩張卡上。

現在改成一段是「一首歌 × 一個權重」。兩首歌、基模加兩個 step，一共 6 段，會分到 6 張卡同時推，每張卡一個行程組。段數少於勾選的卡時，多出來的卡仍然空著，因為一段不能再拆給兩張卡。推理按鈕下面會顯示每張卡做到哪一段，以及總進度。

正在跑的這次還是舊程式，不會自己改分卡。請先停掉對聽，拉代碼，重開面板，再按一次批量推理。

本次更新的文件：
- `public/train_step_listen.py`
- `public/h200_listen_pairs.py`
- `public/panelapp/jobs.py`
- `public/panelapp/listen.py`
- `public/panelapp/progress.py`
- `public/panelapp/status.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
