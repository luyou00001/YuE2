# 12 萬首只需要混音和這幾個欄位

現在這套配方讀的是 `/cache/yue2_files/datasets/suno_100` 裡的混音，加上 jsonl 裡的歌詞和 style。人聲目錄和伴奏目錄沒有用到。

## 要上傳的

音頻只留混音，放在 `suno_wav`。檔名是 `{song_id}_{track_index}.mp3`，例如 `suno_cn_013117_0.mp3`。每首優先傳 track 0。track 1 可以先不傳。

另交一份 jsonl，一行一個 track。每行至少要有：

- `song_id`
- `track_index`
- `style`
- `sections`，裡面每段要有 `section` 和 `text`

`section` 用 Intro、Verse、Chorus、Bridge、Outro 這類名字。`text` 是那段歌詞。前奏、尾奏沒有字可以留空字串。一首歌如果所有 `text` 都是空的，就不會進入訓練。

`style` 不能空。裡面沒有 Mandarin 或 Chinese 時，準備腳本會自動加上 `Mandarin, `。

## 先不要上傳的

- `suno_bgm`
- `suno_vocal`
- `sections.desc`
- `sections.startS`、`sections.endS`
- `audio_path`
- `style_sim`
- `selected_song_ids.txt`

之前那份 `train_cn.jsonl` 有 49,516 行，對應 24,875 首、每首兩個 track。混音全量大約 118,682 個檔。沒有歌詞的歌先留在來源盤，不要先傳上來。

目錄可以仍叫 `suno_100`，或另放一個新目錄，只要混音在名為 `suno_wav` 的資料夾裡，jsonl 放在同一層。

本次更新的文件：`public/panel_flow.json`、`public/panel_state.json`
