# 1000 首已落到 /public/sun/suno_12w

英文第一包 `en_part01_of_35.tar` 就是歌曲編號 `suno_en_000001` 到 `suno_en_001000`。音頻按 V100 的全局序放進 `suno_wav/batch_*/batch_*/`，jsonl 只用清洗後的四個欄位：`song_id`、`track_index`、`style`、`sections[{section, text}]`。全空歌詞的 track 已剔除，和正式版 116,122 行的規則相同。

這 1000 個編號裡留下 983 首、1934 條音軌。其餘 17 首在原始 jsonl 裡沒有可用歌詞，所以沒有進這份目錄。磁碟上這批約 15GB。路徑例如 `/public/sun/suno_12w/suno_wav/batch_40000/batch_49600/suno_en_000054_0.mp3`。jsonl 在 `/public/sun/suno_12w/suno_12w.jsonl`。

耗時：這 11GB 的包上次從 Hugging Face 下載大約 17 秒。這次從包裡拆出文件並寫 jsonl 用了 53 秒，其中拆文件 47 秒。

全部 12 萬按同樣方式：英文 35 個包、中文 25 個包，合計大約 625GB。按剛才的速度，下載大約 16 分鐘。60 個包都拆開，再加約 45 分鐘。下載和下一個包的拆開可以重疊，全部落到 `/public/sun/suno_12w` 大約一小時。網速掉下來的話，時間按比例變長。

本次沒有更新任何文件。
