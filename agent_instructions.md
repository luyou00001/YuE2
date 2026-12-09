可以。六台都先手動停，再各自把已完成的歌上傳。不要按重跑，也不要加 `--fresh`，那會刪掉本機已生成的歌。正在寫、還沒有 `.ok` 的那一首不會上傳，停掉之後會由後面的機器重做。

## 1. 停掉，再按 batch 上傳到 OBS

在你打開的面板上，六台都按「殺死進程」。停穩之後，每台各跑一次（這一步不用 GPU）：

```
cd /home/ma-user/work/YuE2
python public/yue2_retrain.py --upload-only --machine 0
```

`--machine` 只寫進日誌，方便你分辨是哪一台。hk-train-02 用 0，hk-sun-dev-01 用 1，兩台 jukebox 用 2 和 3，hk-jukebox-qwen-03 用 4，hk-rl-develop-01 用 5。

上傳會保住兩層 batch。本機 `/cache/yue2_retrain/audio/batch_XXXXX/batch_YYYYY/<id>.ok` 對應到：

`s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain/audio/batch_XXXXX/batch_YYYYY/<id>.mp3`

prompt、abc、token、latent、meta 用同一個 batch 資料夾。`meta/<id>.result.json` 最後才傳，OBS 上有這個檔就表示這首歌的其他檔都在。已上傳過的記在該機 `/cache/yue2_retrain/uploaded.txt`，中斷再跑會接著傳。

## 2. 五台繼續推理、不重複

每台上傳完，在那台把已完成的 id 列出來：

```
find /cache/yue2_retrain/audio -name '*.ok' | sed 's|.*/||;s/\.ok$//' | sort -u
```

六份合在一起，加進 `public/retrain_done_ids.txt`（原來那 591 首留著），提交並推上 git。五台都先 `git pull` 到同一份清單，再開始。清單不一致就會兩台做同一首。

不要按面板上的「執行」。那個按鈕仍會把六台都叫起來，編號還是 0 到 5。hk-train-02 空出來之後，其餘五台要改成 5 台一組，手動開：

| 機器 | 指令 |
| --- | --- |
| hk-sun-dev-01 | `python public/yue2_retrain.py --machine 0 --machines 5` |
| hk-jukebox-qwen-01 | `python public/yue2_retrain.py --machine 1 --machines 5` |
| hk-jukebox-qwen-02 | `python public/yue2_retrain.py --machine 2 --machines 5` |
| hk-jukebox-qwen-03 | `python public/yue2_retrain.py --machine 3 --machines 5` |
| hk-rl-develop-01 | `python public/yue2_retrain.py --machine 4 --machines 5` |

這樣剩下的歌會在 40 張卡上重分，清單裡的歌不會再分出去。

## 3. hk-train-02 要從 H200 拿什麼，以及 OBS 檢查

代碼用 git pull 即可，不必從 H200 拷腳本。要另外拷的只有合併後的權重，大約 6.8GB：

`/public/sun/yue2_ckpts/llm-v9code-l2-merged`

放到 hk-train-02 的 `/cache/yue2_ckpts/llm-v9code-l2-merged`。YuE2-3B、VAE、MERT、SheetSage 這台應該已經在 `/cache/yue2_files`。561GB 的 mp3 不用拷，音頻在 OBS。

現在的 `h200_llm_train.py` 讀的是 YuE2 生成樹（`prefix.npy` 加 `.v9.npy`），還不認 OBS 上的 Suno 目錄。權重拷過去之後，還要改訓練讀檔，才能直接吃 12 萬首。這一步等你確認再做。

OBS 齊不齊，在 hk-train-02 上跑：

```
python public/suno12w_obs_check.py --sample 500
python public/suno12w_obs_check.py
```

它對 jsonl 每一條查三個位址：音頻 `suno_wav/...mp3`、樂譜 `suno_abc/suno_wav/...abc`、v9 `suno_sem/suno_wav/...sem.npy`。缺的寫進 `suno12w_obs_missing.tsv`。先抽查 500 條，再跑全部。H200 正在寫的本機 `suno_abc` 和 `suno_v9` 還沒上傳，這支腳本不會把它們算進去。

本次更新的文件：
- `public/suno12w_obs_check.py`（新）
- `tests/retrain/test_obs_check.py`（新）
