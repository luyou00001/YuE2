# OBS 上的 5 萬首是齊的

這份輸出是齊的。計畫 50000 首，檔案齊全 50000 首，缺檔 0，放錯 batch 資料夾 0，名單以外的檔 0。

六個資料夾的檔案數正好對上每首 9 個檔：

| 資料夾 | 檔案數 | 對應 |
| --- | --- | --- |
| audio | 100000 | 每首 mp3 + flac |
| prompt | 50000 | 每首 1 個 json |
| abc | 50000 | 每首 1 個 abc |
| token | 150000 | 每首 semantic、abc_tokens、prefix |
| latent | 50000 | 每首 1 個 npy |
| meta | 50000 | 每首 1 個 result.json |

500 個 `batch_YYYYY` 子目錄，每個 100 首，也是 50000。第一首是 `suno_cn_000110_0`，最後一首是 `suno_en_014497_0`。

jsonl 已寫到 `/cache/yue2_retrain/yue2_retrain.jsonl`（50000 行），並上傳到 `s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain/yue2_retrain.jsonl`。

本次沒有更新任何文件。
