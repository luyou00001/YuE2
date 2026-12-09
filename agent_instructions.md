一個腳本：`public/run_yue2_train.sh`。V100 用 `/cache` 參數跑，網頁端把同一份貼進執行命令。腳本不會去開 `/ttsingsh`。

V100：

```
bash public/run_yue2_train.sh \
  --weights_root=/cache/yue2_files \
  --train_data=/cache/yue2_retrain \
  --train_output_dir=/cache/yue2_ckpts/llm-full-v100
```

網頁端執行命令貼這個檔的全文，或在任務代碼已經是這份倉庫時寫 `bash public/run_yue2_train.sh`。表單另填 OBS 路徑，平台下載後腳本讀掛載目錄：

- `weights_root`：`/ttsingsh/sun_data_processing/yue2_files/`
- `train_data`：`/ttsingsh/sun_data_processing/yue2_retrain/`
- `train_output_dir`：你要回傳的輸出路徑

`weights_root` 要指到含 `YuE2-3B` 的目錄，不是舊任務的 `jukebox_files`。`songbench_files` 是舊的 GRPO 用的，這個 LM 訓練不讀它；表單裡還留著的話，日誌會註明未使用。命令列如果寫了 `/ttsingsh`，腳本會直接停，避免在 V100 上把 OBS 路徑當本地路徑。

輸出寫在 `train_output_dir/llm-full-v100`。只在 node 0、一張卡上跑 `public/h200_llm_train.py`（fp16，一次一首）。其它節點直接退出。

資料還沒齊，現在按下去訓練本體會停。預設要 `token/*.v9.npy`。5 萬首生成樹目前是 `semantic.npy`，要先跑那批取樣碼時加 `--codes=sampled`。12 萬首 Suno 還要先打成 `prefix.npy` 再配上 v9，這個腳本不負責那一步。

本次更新的文件：
- `public/run_yue2_train.sh`
- `tests/retrain/test_train_launch.py`
