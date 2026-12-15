## 兩者都有

音頻和歌詞同時在的是兩份索引，來源不同，沒有做 id 去重。列數加起來是 2,283,898。

- 94 萬：938,761 列。索引是 `s3://ttsingnorth/s00959190/2026/song_process/canonical/data/94w_400s_structured.parquet`。音頻欄是 `filepath`，例子是 s3 上的 flac。歌詞欄 `origin_lyrics`、`clean_lyrics`、`structured_lyrics` 都是 938,761 筆非空。同一行的風格 `song_tag` 只有 463,101。`audio_path` 只有 448,214，不能當全集。
- suno_134w：1,345,137 列。索引是 `s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/version/suno_134w.parquet`。音頻欄是 `filepath`，例子是 s3 上的 mp3。`suno_lyrics`、`input_tags`、`input_prompt` 都是 1,345,137。`audio_url` 是 CDN，不用它。

v210 的 `200w-001.txt` 是 94 萬這一批，938,755 行，裡面有歌詞和 `mix_path`。完整網址這次沒印出來。不要再加一次。路徑是 `s3://ttsingnorth/wdn967856/datasets/v210/canonical/200w-001.txt`。

## 每份數據

| 數據 | 音頻 | prompt | 兩者都有 |
| --- | --- | --- | --- |
| 94 萬 parquet | 有，filepath 938,761 | 歌詞有；風格 song_tag 463,101 | 音頻加歌詞 938,761 |
| suno_134w | 有，filepath 1,345,137 | 歌詞和風格都有 | 1,345,137 |
| suno_10w | 有，filepath 104,363 | 有風格，沒有歌詞 | 音頻加風格 104,363。可能和 134w 重疊，沒有加進上面的總數 |
| v210 | mix_path 有欄位，網址未印全。wav2len 只是秒數 | 200w-001 有歌詞 | 和 94 萬同一批 |
| pt_all.txt | 沒有。style_emb 是 npy | 有 caption 和 lyric | 0 |
| 網易雲 / Tidal 標籤 | 沒有 | 只有 tags 或一句 caption。網易雲各 1,078,448，Tidal 各 772,704 | 0 |
| cot_abc | 沒有可用音頻路徑 | 不是歌詞或風格 | 0 |

suno_10w 的索引是 `s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/music_10w_duration_aq.parquet`。pt_all 的索引是 `s3://ttsingnorth/lisi/datasets/multitask/data-cfgs-1208/pt_all.txt`，2,388,259 行，其中 suno 1,449,500、網易雲 490,545、Tidal 448,214。標籤目錄在 `s3://ttsingnorth/AI_Music_Data_vUltra/WYYSongs/feature_dev/` 和 `s3://ttsingnorth/AI_Music_Data_vUltra/Tidal/features/`。

ABC 和 v9 按你說的線上批量抽。這次只改了對照表，訓練讀取還沒有指到這兩份 parquet。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
