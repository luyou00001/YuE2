這次啟動是過的。`--no_python` 生效了，node 0 的 8 張卡都印了 `train_start` 和 `train_connected`，world=64。模型兩個 shard 也載入了。

死在訓練開始前的留出評測，不是 CUDA。清單是 1 萬行的 jsonl：可用 9692 首，308 首沒有 ABC，留出 320，訓練 9372。64 張卡把這 320 首拆開之後，每一首都被跳過，然後退出：

`no usable songs in this eval set; skipped=320 of 320`

跳過的意思是這首歌的 `.abc` 或 `.sem.npy` 沒有從 OBS 拷下來。程式之前把原因吃掉，log 裡只剩歌名，所以看不出是 `exists` 回了 False，還是拷貝拋了錯。12 月 9 日在 V100 上用同一套路徑抽查時，音訊和 v9 是在的，前 6000 首 ABC 只缺大約 3%。320 首全部失敗，不像是剛好都缺檔。

最後一行「Torch和Cuda版本不匹配」是平台看到退出碼 1 之後加的標籤。真正的退出是上面那句 no usable songs。log 第一行的 `cp ... modelarts/lib` 仍在命令框裡，這次沒有讓作業停。`save_best=1` 也不是這次退出的原因。`code_tokens_per_epoch=0` 是因為 OBS 的歌要等檔案拷下來才知道長度，這一步還沒拷到。

已經改了讀檔：`exists` 即使回報沒有這個物件，也會再試一次 `mox.file.copy`。前幾首失敗會印出完整 URI 和錯誤，例如 `eval_skip rank=0 id=suno_cn_004803_1 s3://... exists=False FileNotFoundError: ...`。作業目錄 `20261210_v3` 要換成這一版再重跑，否則還是舊的靜默跳過。命令本身不用改。

本次更新的文件：
- `public/suno12w_train_data.py`
- `public/h200_llm_train.py`
- `tests/retrain/test_suno_train_data.py`
