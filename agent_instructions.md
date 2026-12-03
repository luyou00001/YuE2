# 已刪掉上次的生成，並用 GPU 0-3 從頭開始

上次寫完的歌，連同沒寫完的暫存，一共刪了 19 個目錄。進度從 0 / 2064 重新計。

現在 GPU 0、1、2、3 各有 15 個生成行程，同一張卡放在同一個行程組裡。四張卡目前各約 100GB / 144GB。生成日誌裡印 `worker_done` 之後，等待行程會立刻開始訓練，用的是 GPU 0。

失敗會寫進 `/public/sun/yue2_llm_valid/failures.tsv`。TensorBoard 在 `/public/sun/yue2_llm_valid/tb`，最新數字同時寫在 `tb_latest.json`。生成和訓練的牆鐘時間寫在進度裡。H200 面板左邊「H200 2000 首驗證」會跟著變，請重新整理一次。

更新的文件：

- `/home/sun/work/YuE2/public/h200_llm_prep.py`
- `/home/sun/work/YuE2/public/h200_llm_overfit.py`
- `/home/sun/work/YuE2/public/v100_panel.py`
