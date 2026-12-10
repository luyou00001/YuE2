多出來的那層 `suno_wav` 和訓練程式要的路徑是同一套，不是這次 320 首全部跳過的原因。

wav 的位置是 `suno_wav/batch_XXXXX/batch_YYYYY/歌名.mp3`。上傳 sem 和 abc 時，索引裡的相對路徑就是這條 `suno_wav/batch/.../檔名`，再放到 `suno_sem/` 和 `suno_abc/` 底下，所以變成：

- `suno_sem/suno_wav/batch_XXXXX/batch_YYYYY/歌名.sem.npy`
- `suno_abc/suno_wav/batch_XXXXX/batch_YYYYY/歌名.abc`

`track_uris` 拼的就是這兩條。wav 本身的資料夾已經叫 `suno_wav`，所以不會再套一層。

這次失敗的作業沒有打開 `suno_12w_picked`。它用 mox 去要 S3 上的 `s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_sem/suno_wav/batch_.../歌名.sem.npy`（abc 同理）。320 首都沒拷下來，是這條 S3 鍵沒讀到，不是程式少寫了中間的 `suno_wav`。

若之後 `train_data` 指到 `suno_12w_picked`，本機讀取要保留這一層。改成和 wav 一樣的 `suno_sem/batch_...` 才會讀不到。H200 上另一份是 `suno_v9/batch_.../歌名.npy`，沒有中間層，副檔名也不是 `.sem.npy`，那份不是這次訓練在找的檔。

本次沒有更新任何文件。
