## 面板

左下角推理下面加了一塊「自家數據」。內容是這輪已經數到的對照表。H200 單獨面板不顯示這塊。

## 腳本補讀

`public/lisi_data_survey.py` 這次補上上次有檔但沒讀完的部分：

- 94 萬 parquet 的歌詞是 `beg` / `end` / `text` 列表，上次整份統計因此中斷。現在會先印出全部欄位型別，再數非空筆數，並抽出第一段歌詞。
- `pt_all.txt` 會統計 `wyy_json`、`tidal_json`、`suno_json` 各有多少行，並用清單所在目錄和上一層去試開一筆 json。打得開才記錄音頻、歌詞欄位。
- `cot_abc` 不再被第一層幾萬個目錄擋住。會計完整層的數量，再沿前 5 條目錄往下走到出現檔案的那一層。
- `suno_134w` 若仍是 404，會列出上一層目錄裡實際有的檔名。
- 四個標籤目錄的第一層會整層數完，不再停在 8 萬。

音頻本體仍然不拷。請在 hk-rl-develop-00 再跑一次：

```
cd /home/ma-user/work/YuE2
python public/lisi_data_survey.py
```

把新的 `/cache/lisi_data/SUMMARY.txt` 貼回來。

本次更新的文件：
- `public/lisi_data_survey.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `tests/retrain/test_lisi_survey.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
