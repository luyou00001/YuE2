## 結論

`suno_134w` 這條已經在 `public/lisi_data_survey.py` 的來源清單裡，路徑就是上次 404 的那條：

`s3://ttsingnorth/s00959190/2026/song_process/suno/multi_song/version/suno_134w.parquet`

上次複製失敗，本地沒有留下檔案。這次重跑會重新複製，再印出行數、欄位型別、非空筆數和一筆例子。檔案超過 8GB 才會跳過不讀。

另外補了一處：`suno_10w` 的音頻欄名叫 `filepath`，上次沒被認成音頻。現在 `filepath` 和 `file_path` 都會算進音頻欄。

請先在 hk-rl-develop-00 拉下這次提交再跑：

```
cd /home/ma-user/work/YuE2
git pull
python public/lisi_data_survey.py
```

把新的 `/cache/lisi_data/SUMMARY.txt` 貼回來。面板上的「自家數據」仍是上一輪的數字，等這份摘要到了再改。

本次更新的文件：
- `public/lisi_data_survey.py`
- `tests/retrain/test_lisi_survey.py`
