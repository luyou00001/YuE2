step 5515 的 loss 是好的，壞的是那一步的梯度。舊程式看到 NaN 就整趟退出。GradScaler 其實已經拒絕把這一步寫進權重，所以權重沒有被 NaN 弄壞。

現在改成：這一步不更新權重，把 fp16 的 scale 減半，日誌印 `skip_not_finite`，然後繼續。下一筆正常的梯度會照常更新。連續 8 步都不是有限數才停，避免真的壞掉時一直空轉。

磁碟上最後一份還是 `adapter_step005501.pt`。5502 到 5514 只存在當時的顯存裡，行程停了就沒了。用同一個輸出目錄重開，命令加上：

`YUE2_RESUME=adapter_step005501.pt`

下一更新是第 5502 步。先把這次代碼同步到任務用的那份代碼再啟動。Adam 的動量不在這份權重裡，續訓後會重新累積。

本次更新的文件：
- `public/h200_llm_train.py`
- `tests/retrain/test_grad_skip.py`
