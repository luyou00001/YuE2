## 九個數據集對照

只寫這次摘要裡實際看到的欄位。沒打開的 json、沒掃完的目錄，不把路徑補成猜測。

## 1. pt_all.txt

`s3://ttsingnorth/lisi/datasets/multitask/data-cfgs-1208/pt_all.txt`

| 項目 | 內容 |
| --- | --- |
| 總數 | 2,388,259 行，全部是相對路徑 `.json` |
| 抽樣 | `wyy_json/wyy-….json`、`tidal_json/tidal-….json`、`suno_json/suno-….json` |
| 音頻 | 清單裡沒有 |
| ABC | 沒有 |
| v9 | 沒有 |
| prompt | 只指向 json。json 沒打開，不知道是歌詞、標籤，還是音頻路徑。桶前綴也沒寫 |

## 2. cot_abc

`s3://ttsingnorth/wdn967856/embeddings/cot/abc/`

| 項目 | 內容 |
| --- | --- |
| 總數 | 列到 80,000 個目錄就停，檔案數是 0。真正的檔在更裡面 |
| 音頻 | 沒看到 |
| ABC | 目錄名是 abc。文本還是向量，這次沒看到 |
| v9 | 沒看到 |
| prompt | 沒看到 |

## 3. 94 萬 parquet

`s3://ttsingnorth/s00959190/2026/song_process/canonical/data/94w_400s_structured.parquet`

檔案在，3.13 GB。列數沒印出來。檔名寫 94 萬，不是數過的總數。

| 項目 | 內容 |
| --- | --- |
| 音頻 | 你說有 `wav_path`。程式在歌詞欄就停了，填了多少沒數到 |
| ABC | 沒看到這個欄 |
| v9 | 沒看到這個欄 |
| prompt | 歌詞欄是 list，元素是 `beg`、`end`、`text`。帶時間的歌詞，不是一段字串。非空筆數沒數完 |

## 4. suno_10w

`s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/music_10w_duration_aq.parquet`

| 項目 | 內容 |
| --- | --- |
| 總數 | 104,363 列 |
| 音頻 | 欄位 `filepath`。內容這次沒印出來 |
| ABC | 沒有這個欄 |
| v9 | 沒有這個欄 |
| prompt | `input_tags` 104,363 筆都有。`full_caption_tags` 104,163 筆有。沒有歌詞欄 |

## 5. suno_134w

`s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/version/suno_134w.parquet`

| 項目 | 內容 |
| --- | --- |
| 總數 | 0。這個 key 不存在，回 404 |
| 音頻 | 沒有 |
| ABC | 沒有 |
| v9 | 沒有 |
| prompt | 沒有 |

## 6. 網易雲 tags

`s3://ttsingnorth/AI_Music_Data_vUltra/WYYSongs/feature_dev/tags_qwen_omini/`

| 項目 | 內容 |
| --- | --- |
| 總數 | 至少 80,000 個 json，列舉在這裡停了 |
| 音頻 | 抽到的 json 沒有 `wav_path` |
| ABC | 沒有 |
| v9 | 沒有 |
| prompt | `audio_id` 和 `tags`。tags 是聲線、曲風、心情、樂器 |

## 7. 網易雲 tags 補述

`s3://ttsingnorth/AI_Music_Data_vUltra/WYYSongs/feature_dev/append_tags_qwen_omini/`

| 項目 | 內容 |
| --- | --- |
| 總數 | 至少 80,000 個 json |
| 音頻 | 沒有 |
| ABC | 沒有 |
| v9 | 沒有 |
| prompt | `audio_id` 和 `audio_caption`。caption 是一句話，不是歌詞 |

## 8. Tidal tags

`s3://ttsingnorth/AI_Music_Data_vUltra/Tidal/features/tags_qwen_omini/`

| 項目 | 內容 |
| --- | --- |
| 總數 | 至少 80,000 個 json |
| 音頻 | 沒有 |
| ABC | 沒有 |
| v9 | 沒有 |
| prompt | `audio_id` 和 `tags`，格式和網易雲那份一樣 |

## 9. Tidal tags 補述

`s3://ttsingnorth/AI_Music_Data_vUltra/Tidal/features/append_tags_qwen_omini/`

| 項目 | 內容 |
| --- | --- |
| 總數 | 至少 80,000 個 json |
| 音頻 | 沒有 |
| ABC | 沒有 |
| v9 | 沒有 |
| prompt | `audio_id` 和 `audio_caption` |

## 實時提取

v9 和 ABC 文本在這 9 個來源裡都還沒看到。`cot_abc` 只證明有一棵很深的目錄。實時提取要先有讀得到的音頻。目前只有 suno_10w 的 `filepath` 確定是音頻欄。

## 還缺

- `pt_all` 每一行 json 的桶前綴，以及 json 裡有沒有音頻路徑、歌詞
- 94 萬 parquet 的實際列數、`wav_path` 非空數、歌詞非空數
- `suno_134w` 的正確路徑
- `cot_abc` 再往裡的檔名和格式
- 四個標籤目錄的真實檔數，以及 `audio_id` 接到哪一份音頻
- 全部來源都沒有現成 v9
- 全部來源都還沒確認有 ABC 文本
- suno_10w 和標籤 json 沒有歌詞。94 萬可能有，但是時間片段，這次沒數完

## 總數

不要把下面幾項加在一起。

- `pt_all`：2,388,259 行。裡面已經同時有 wyy、tidal、suno
- `suno_10w`：104,363 列
- 94 萬、134 萬、四個標籤目錄、`cot_abc`：都還沒有數完的歌曲數，和 `pt_all` 也會重疊

回答日期旁邊的複製按鈕，複製的是這則 Markdown 原文。
