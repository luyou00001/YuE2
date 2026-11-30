# 12 萬首先不要全量轉 SheetSage

先做一首的 v9 編碼和往返。SheetSage 搭在同一首上，確認這條讀檔能跑，再按同樣方式掃完全部。

正式數據已經在 OBS，不在本倉。`s3://bucket-1857/z60109380/sun_data_processing/suno_12w` 下面是 `suno_12w.jsonl`（116,122 行）和 `suno_wav/`。58,720 首歌，每個 track 一條樣本，多數是 track 0 和 track 1。音頻約 560 GB，檔案是 mp3，放在兩級目錄 `batch_XXXXX/batch_YYYYY/`。`/cache/suno_12w` 只是上傳時的暫存，會被清掉。

jsonl 只有 `song_id`、`track_index`、`style`、`sections.section`、`sections.text`。沒有 batch 路徑，也沒有 `audio_path`。不能用歌名直接拼出 OBS key。讀之前要有一張小索引：`(song_id, track_index)` → `suno_wav/batch_XXXXX/batch_YYYYY/{song_id}_{track}.mp3`。這張表可以對 OBS 列一次名做出來。110 上的 `/tmp/map_full.json` 如果還在，也可以用它，不必把 560 GB 拉下來再建索引。

讀檔沿用之前 NAR 的做法，不要 `copy_parallel` 整包：

1. jsonl 和路徑索引很小，留在本地。
2. 需要哪一首，就 `mox.file.copy` 那一個 mp3 到 `/cache/auds.../`。
3. 算完把 mp3 刪掉。
4. 留下的 ABC、語義碼、latent 很小，另外寫到持久位置。`/cache` 上的衍生物也會被清。

v9 的代碼和權重已經在 `/cache/yue2_files/yue2-mothersuperior-realaudio-tokenizer-v4`。它吃的是 MERT-v2-FullSong 的特徵，吐 25 Hz 的語義碼，再配 `nar_lora_joint_v9` 做往返。這一段還沒在目前的 torch 2.3.1 上跑過。作者腳本寫的是 Python 3.12 和 torch 2.10，所以第一首要先確認頭能在現有環境載入，不要為了它升級 torch。

SheetSage 在 8 首上已經跑通，它產出的是 ABC，和 v9 的語義碼是兩條監督。兩條都要讀同一份 mp3。全量 116,122 個 track 若先轉完譜、以後再編碼，每首歌都要從 OBS 拉兩次。所以全量階段應該一次讀檔同時寫 ABC 和語義碼。現在還不到全量。

第一首建議用已經聽過的 `suno_cn_013117` track 0。對上索引後只拉這一個 mp3，跑 v9 編碼，再用現有 YuE2-Vae 和 v9 的 NAR LoRA 解回來聽。同一檔順手轉 SheetSage，確認新的兩級目錄和舊的轉譜腳本接得上。

style 要按歌名分語言。`suno_cn_*` 且 style 裡沒有 Mandarin 或 Chinese 時，前面加 `Mandarin, `。`suno_en_*` 不要加。舊的 `public/suno_prepare.py` 會給所有歌加 Mandarin，這份 12 萬首不能直接沿用那段。

這一首的往返和轉譜都通過之後，再按「拉一首、寫小檔、刪 mp3」掃完全部。多卡訓練腳本仍是那之後的事。

本次更新的文件：`public/panel_state.json`、`public/panel_flow.json`
