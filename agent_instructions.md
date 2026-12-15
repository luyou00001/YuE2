腳本在 public/lisi_data_survey.py。請在 hk-rl-develop-00 上跑，這邊沒有那些 OBS 桶，也沒有把資料拷下來。

    cd /home/ma-user/work/YuE2
    python public/lisi_data_survey.py

它只做三件事：parquet 索引和 pt_all.txt 拷到 /cache/lisi_data/indexes/；每個資料夾最多抽 5 個小文本樣本到 /cache/lisi_data/samples/；wav、mp3、npy、pt 本體不拷。目錄列舉超過 8 萬個名字或深度 3 層會停，摘要裡會寫 truncated。

統計寫在 /cache/lisi_data/SUMMARY.txt。請把這份全文貼回來。裡面有每個來源的欄位、列數、歌詞／wav_path／風格／ABC／語意碼各有多少非空，以及路徑清單的抽樣。

最後 8 層全參目前吃的是風格文字、歌詞、ABC 和 v9 語意碼。只有歌詞加 wav_path 還不能直接開訓，要先編成語意碼。摘要就是用來對這四項。

本次更新的文件：
- `public/lisi_data_survey.py`
- `tests/retrain/test_lisi_survey.py`
