這批資料現在還不能拿去跑最後 8 層全參。訓練迴圈要的是每一首同時有風格、歌詞、ABC 和 v9 語意碼。摘要裡對得上的很少。

pt_all.txt 有 2,388,259 行，都是相對路徑，例如 wyy_json/wyy-554726658.json、tidal_json/…、suno_json/…，不是 s3 網址，檔案本身也沒有歌詞。cot_abc 那層在列到 8 萬個目錄時還沒看到任何檔案，所以還不知道底下是 ABC 文本還是向量。94 萬那份 parquet 已經拷到本機，但統計在歌詞欄停住了：那一欄是帶 beg、end、text 的列表，不是一段字串，所以歌詞和 wav_path 各有多少筆這次沒數出來。suno_10w 有 104,363 列，input_tags 和 full_caption_tags 幾乎都有，filepath 也在，但沒有歌詞欄、沒有 ABC、沒有語意碼。suno_134w 那個路徑不存在，回 404。網易雲和 Tidal 抽到的 json 只有 audio_id 加 tags，或 audio_id 加 audio_caption，沒有歌詞，也沒有 wav_path。這四個資料夾都在 8 萬個檔就停了，實際更多，但抽樣格式是這樣。

所以訓練本體先不要改去吃這些 json 或 parquet。缺的是把每首歌對上 ABC 和 v9 碼；只有標籤或 wav 路徑還要先編碼。

讀資料的方式已經從啟動模式裡拆出來。單機預設 YUE2_DATA_SOURCE=mox，每一步用 moxing 從 S3 拿那一首的 ABC 和 v9 碼。多機網頁任務預設 local，讀 jsonl 旁邊已經在磁碟上的檔，不再每步打 S3。要反過來就自己設：單機讀磁碟加 YUE2_DATA_SOURCE=local，多機仍走 S3 就設 mox。這只切現有 Suno 索引的讀法，不會把上面那 240 萬首自動變成訓練集。

本次更新的文件：
- `public/suno12w_train_data.py`
- `public/h200_llm_train.py`
- `public/run_yue2_train.sh`
- `tests/retrain/test_suno_train_data.py`
