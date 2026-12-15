## 命令

網頁端執行命令只留這一行，前面不要加 cp、conda，也不要寫 OBS 路徑：

```
bash public/run_lisi_abc_v9_web.sh
```

機器用 8 台、每台 8 卡，一共 64 卡。每張卡一個行程。順序是 94 萬、suno_134w、最後才是 suno_10w。suno_10w 不會自動對舊的 Suno 12 萬 ABC 去重，只是排在最後。

## 表單

| 欄位 | 填什麼 |
| --- | --- |
| weights_root | `/ttsingsh/sun_data_processing/yue2_files/` |
| train_data | 留空。留空時腳本用 mox 複製三份 parquet |
| train_output_dir | `/ttsingsh/sun_data_processing/yue2_lisi_abc_v9/` |
| songbench_files | 不填 |

weights_root 裡面要有這三個：

- `MERT-v2-FullSong`
- `SheetSage2`
- `yue2-mothersuperior-realaudio-tokenizer-v4/tokenizer_head_joint_v9.safetensors`

缺一個會在開跑前停下來。若這三個不在 `yue2_files` 這個 OBS 目錄，把 weights_root 改成實際那一層。

train_data 如果已經放了 `94w_400s_structured.parquet`、`suno_134w.parquet`、`music_10w_duration_aq.parquet`，就直接讀，不再從 s3 複製。

## 怎麼跑

音頻只用每份 parquet 的 `filepath`。一首抓一次，抽出後刪掉暫存音頻。ABC 沿用 SheetSage，fp32。v9 用 fp16，這樣 V100 跑得了。寫出的是：

- `<輸出>/<數據集>/abc/batch_XXXXX/batch_YYYYY/<行號>_<id>.abc`
- `<輸出>/<數據集>/v9/batch_XXXXX/batch_YYYYY/<行號>_<id>.sem.npy`

94 萬 938,761 首，suno_134w 1,345,137 首，suno_10w 104,363 首。已經有這兩個檔的會跳過。跳過只看這次掛上的 train_output_dir。同一個 OBS 目錄重跑時，平台要先把已寫出的檔掛回來，才接得上。

網頁任務的代碼要包含這次提交，不然找不到 `public/run_lisi_abc_v9_web.sh`。訓練按鈕這次沒有指到這兩份 parquet。

本次更新的文件：
- `public/lisi_abc_v9.py`
- `public/run_lisi_abc_v9_web.sh`
- `public/run_lisi_abc_v9_rank.sh`
- `public/suno12w_semantic.py`
- `public/suno12w_v9_one.py`
- `public/panelapp/static/panel.html`
- `tests/retrain/test_lisi_abc_v9.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
