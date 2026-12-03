# H200 可以用 Muse 的 train jsonl 做小實驗

Hugging Face 上沒有單一的 `train.jsonl`。對應檔是 `train_en.jsonl`（66,621 行）和 `train_cn.jsonl`（49,516 行），欄位和 V100 上的 Suno 記錄一樣：`song_id`、`track_index`、`style`、`sections`、`audio_path`。驗證集是 `val_en.jsonl`、`val_cn.jsonl`。

音頻不在 jsonl 裡，而是在大約 10GB 一個的 tar 裡。英文 `en_part01_of_35.tar` 到 `en_part35`，中文 `cn_part01_of_25.tar` 到 `cn_part25`。包內文件名是 `suno_en_000001_0.mp3` 這種，jsonl 裡寫成 `suno_en_songs/suno_en_000001_0.mp3`。jsonl 沒有 ABC，ABC 要在 H200 上用 SheetSage 從 mp3 轉。

這次下到 `/public/sun/muse/`：兩份 train jsonl，以及 `en_part01_of_35.tar`（11GB，2,000 個 mp3，編號 000001 到 001000）。用 GPU 4 跑了其中一首 `suno_en_000941` 的 track 0，時長 4 分 55 秒。SheetSage 寫出 4,931 bytes 的 `sheetsage.abc`。v9 寫出 7,372 幀，編號落在 14 到 32761。兩步一起大約 55 秒。檔在 `/public/sun/muse/audio/suno_en_000941_0/`。日誌沒有印歌詞。

指定 GPU 的方式是 `CUDA_VISIBLE_DEVICES=4`。進程裡它會顯示成第 0 張卡。

這一步證明 H200 讀得了和 V100 同源的歌詞、style 和 mp3，也能轉出 ABC 和 v9 碼。老師按這份 ABC 再生成，還沒在這一首上跑。

本次沒有更新任何文件。
