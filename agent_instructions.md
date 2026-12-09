`public/old_scripts` 裡能參考的是讀資料的方式，不是那個模型。

`online_data.py` 的流程是：本地清單指出每首歌的 S3 路徑，訓練當下只用 `jukebox.utils.io.s3_process(load_audio)` 按時間切一段音訊下來，在 GPU 上現編成碼。讀失敗就換下一首。`moxing` 有 import，這份檔自己沒有呼叫。`train_fsdp.py` 是 FSDP 加 bfloat16，V100 這次不能照搬。

對 Suno 12 萬首，音訊不用再這樣現編。v9 已經在 OBS 的 `.sem.npy`。要借的只有兩件事：

- 訓練時按首去讀 S3，不把整包下到 `/cache`
- 缺檔（主要是沒有 ABC）就跳過，換下一首

讀的物件是小檔：`suno_abc/.../*.abc`、`suno_sem/.../*.sem.npy`，再加上 jsonl 裡的風格和歌詞，打成現在訓練要的 `prefix` 和語意碼。不是去拉 mp3，也不是再開一次 MuCodec。

這段讀取還沒接到 `h200_llm_train.py`。現在的訓練腳本仍然只認本地生成樹。

本次沒有更新任何文件。
