## 結論

這批現在還不能開訓。面板左下角「自家數據」已改成這次 SUMMARY 的數字。訓練迴圈沒有改。

現在的 `list_songs()` 只有在設定 `YUE2_SUNO_JSONL` 時才走自家索引，而且每一行要有 `song_id`、`track_index`、`sections`、`style`，再去配一個 `.abc` 和一個 `.sem.npy`。缺 ABC 的歌會被跳過。損失打在 v9 語義碼上。這些 parquet 和 txt 都不是這個格式。

## 對得上的一批

v210 canonical 和 94 萬 parquet 是同一批。

- v210 裡除了 `failed_items.txt`，每個 txt 都是 938,755 行。
- 94 萬 parquet 是 938,761 列。差的 6 列就是失敗清單裡的 6 個網易雲 id，OBS 回 404。
- 檔名 `200w-001.txt` 只是檔名。行數是 938,755，不是 200 萬。

這一把已經有的：

- 歌詞在 `200w-001.txt` 的 `v.lyric`，也在 94 萬的 `origin_lyrics`、`clean_lyrics`、`structured_lyrics`，三欄都是 938,761 筆非空。
- 音頻在 94 萬的 `filepath`，938,761 筆都有，例子是 s3 上的 flac。`audio_path` 只有 448,214 筆，不能當全集。
- 風格在 pt_all 那些 json 的 `caption`。網易雲和 Tidal 各打開一筆，都有三段 caption，lyric 是 `beg` / `end` / `text`。94 萬的 `song_tag` 只有 463,101 筆。
- 時長在 `wav2len.txt`，格式是 `id 秒數`。

還缺的：

- v9 語義碼沒有。`mert_all`、`mhubert_all`、`rmvpe_all`、pt_all json 裡的 `muq_mulan` 都是別的 npy。要從 94 萬的 `filepath` 用現有 v9 編碼抽出 `.sem.npy`。
- ABC 正文還沒打開。`cot/abc/` 第一層有 3,453,136 個目錄，`_completed` 裡有 3,453,134 個 `.done`。抽到的歌曲目錄名是 `huawei_music-Tidal-...`，和 v210 的 key 同一套，裡面有 `notation/`（5 個檔）、`events.json`、`result.json`。這次只往下走了 5 個目錄，整個掃描只數到 3 個 `.abc`。要先打開 `notation/` 裡的檔，才知道能不能直接當訓練用的 ABC。

## 另一批 Suno

`suno_134w` 是單獨的 1,345,137 列。`suno_lyrics`、`filepath`（s3 的 mp3）、`input_tags`、`input_prompt` 都滿。`audio_url` 是 CDN，訓練用 `filepath`。同樣沒有 ABC 欄，也沒有 v9 欄。

`suno_10w` 有 filepath 和 tags，沒有歌詞，進不了現在的前綴。

四個標籤目錄只有 tags 或一句 caption。網易雲各 1,078,448 個 json，Tidal 各 772,704 個。沒有歌詞，也沒有音頻路徑。

pt_all 的 2,388,259 行已經含 suno 1,449,500、網易雲 490,545、Tidal 448,214。不要和 938,755、不要和 1,345,137 相加。

## 要開跑時的順序

1. 先定一批。94 萬加 v210，或單獨的 suno_134w。兩批不要混成一個總數。
2. 每首歌收成風格、歌詞、ABC、`.sem.npy`。v9 從 `filepath` 實時抽。ABC 先看 `cot/abc/<huawei_music-id>/notation/` 裡是不是已經有正文；沒有再試實時轉譜。異步先不做。
3. 收成之後才交給現在的讀取，或另寫一個讀 v210 的 reader。現在按訓練按鈕，讀到的仍是 Suno 12 萬那份 jsonl。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
