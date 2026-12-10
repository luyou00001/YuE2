這次 Suno 訓練不再讀 `/cache/yue2_files`。分詞表 `qwen.tiktoken` 已經在合併 L2 目錄裡。VAE、原版 YuE2-3B、`bin` 都不參加這次 LM 訓練。網頁端不要再加一個 `yue2_files` 欄位。

表單只留這三個，名字不要改：

- `weights_root`：OBS 上含有 `llm-v9code-l2-merged/config.json` 和 `qwen.tiktoken` 的那一層。腳本會用這個子目錄，不會用裡面的 `YuE2-3B`。
- `train_data`：裡面要有 `suno_12w.jsonl`，或 `suno_12w/suno_12w.jsonl`。mp3、abc、v9 不放這裡，訓練時用 moxing 從 `s3://bucket-1857/z60109380/sun_data_processing/suno_12w` 逐首讀。
- `train_output_dir`：新的輸出路徑。不要指到合併 L2 那個目錄。

`songbench_files` 可以刪掉。這次不讀。

命令行維持上一則，並帶著 `--holdout=320 --micro=1`。路徑不要寫進命令。

本次沒有更新任何文件。
