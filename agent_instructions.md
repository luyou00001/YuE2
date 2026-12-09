不能直接開始。訓練迴圈在 V100 上已經試過，不用改精度。要改的是它讀哪裡的資料。

`h200_llm_train.py` 的 `list_songs()` 只認本地生成樹：`audio/*.ok`、`token/*.prefix.npy`、`token/*.v9.npy`、`meta/*.result.json`。Suno 12 萬首在 OBS 上是另一套：jsonl 裡的風格和歌詞、`suno_abc/.../*.abc`、`suno_sem/.../*.sem.npy`。V100 的 `/cache` 裡沒有這批 npy，上傳後就刪了。照現在的腳本跑，會因為找不到 `.v9.npy` 停掉。

要改的是資料這一段，訓練步本身不動：

- 用 `suno_12w.jsonl` 當清單。每一首用和 `suno12w_obs_check.py` 一樣的位址，用 moxing 讀 ABC 原文和 `.sem.npy`，不下載 mp3。
- 沒有 ABC 的歌跳過，跟舊腳本讀失敗就換下一首一樣。
- 風格、歌詞、ABC 用現成的 `make_request` 和 `token_prefixes` 打成 prefix。`.sem.npy` 就是語意碼，對上 `build()` 要的 0 到 32767。
- `run_yue2_train.sh` 的 `train_data` 要指向這份 jsonl 和 OBS 根目錄，不再指向 `/cache/yue2_retrain`。

`pack_suno_one.py` 已經能把本地的一首 ABC 打成 prefix，但它不讀 OBS，也不帶 v9。舊的 `online_data.py` 只說明可以按首讀 S3，它的線上編碼和 bfloat16 不搬過來。

這段接上之前，V100 上還不能開 12 萬首的訓練。

本次沒有更新任何文件。
