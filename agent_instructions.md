這次 64 卡的 12 萬首 rank-8 LoRA 已經停了。停在 step 5515 / 15630，時間是 2026-12-12 16:49。

停的原因是梯度，不是 loss。那一步印出來的 loss 還是 3.3664，學習率 7.52e-05，每步大約 13.3 秒。梯度範數是 `gnorm=nan`。程式只要 loss 或梯度有一個不是有限數就會退出，所以後面那句 “training loss is not finite” 指的是這次檢查，實際壞掉的是梯度。8 張卡一起退出，torchrun 再報 `bash FAILED`，那是包裝行程跟著結束，不是又把 bash 當成 python 檔。

最後一份存下來的權重是 step 5501 的 `adapter_step005501.pt`，在 16:46:40 寫完。往前一步的留出是 step 5500：holdout 3.4146，起步時是 3.9323。這次 `save_best=0`，所以沒有另寫 `adapter_best.pt`，5501 就是這段日誌裡最後的完整檔。5515 這一步沒有存。

這份檔中間被截掉了，只留著 step 1–43 和 5354–5515。看得見的後半段 loss 停在 3.33–3.41，梯度多在 0.11–0.16，顯存大約 12.1 GB，沒有更早的 NaN。開頭那行 `cp: cannot create regular file '/home/ma-user/modelarts/lib/'` 是路徑不是目錄，訓練還是照常啟動了，不是這次停機的原因。

本次沒有更新任何文件。
