可以。現在這條訓練不讀 mp3，把根目錄的 `suno_wav/batch_xxxxx/...mp3` 移走再開始沒問題。

雲道本機讀取只開三樣：`suno_12w.jsonl`、`suno_abc/suno_wav/batch_xxxxx/batch_xxxxx/歌名.abc`、`suno_sem/suno_wav/batch_xxxxx/batch_xxxxx/歌名.sem.npy`。V100 的 mox 也只拷 abc 和 sem.npy。歌詞和 style 在 jsonl 裡。

不要動 `suno_abc/suno_wav/` 和 `suno_sem/suno_wav/`。這兩個資料夾名字裡有 suno_wav，但檔案是 `.abc` 和 `.sem.npy`，訓練要讀它們。移走的是和 `suno_abc`、`suno_sem` 同一層的那個 `suno_wav`，裡面才是 mp3。

本次沒有更新任何文件。
