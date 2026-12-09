卡住是因為多張卡用 NCCL 互等，連線沒有完成之前日誌不會再印東西，面板就一直停在「正在啟動」。那個等待最長會掛兩小時。

現在改成：

- 一開始就寫進度：先顯示「正在連接 N 張卡」，接著「正在統計有 ABC 的歌」
- 每張卡的日誌立刻有 `train_start`，連上後有 `train_connected`
- 卡和卡之間改走本機的 gloo，不再用 NCCL。三分鐘連不上就在日誌裡寫 `train_connect_failed`，不會再空等

先在面板上按「停止訓練」，把現在卡住的行程停掉，拉到這次提交、面板重開，再按一次開始。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/panelapp/progress.py`
- `public/panelapp/static/panel.js`
