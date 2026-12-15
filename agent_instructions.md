## 新增路徑

`s3://ttsingnorth/wdn967856/datasets/v210/canonical/` 已加進 `public/lisi_data_survey.py`，鍵名是 `v210_canonical`。

截圖裡這一層是 9 個 txt，不是音頻本體：

- `200w-001.txt`（2.02 GB）
- `failed_items.txt`（6.35 KB）
- `mert_all.txt`（87.80 MB）
- `mhubert_all.txt`（90.87 MB）
- `pt_001.txt`、`pt_all.txt`（各 24.59 MB）
- `rmvpe_all.txt`（89.08 MB）
- `wav2len.txt`、`wav2len1.txt`（各 19.88 MB）

一般資料夾掃描只抽 20MB 以下的小樣本，這 9 個讀不完。這次改成每個 txt 都複製到 `/cache/lisi_data/indexes/v210_canonical/`，再數行數、前綴和前幾行。`200w-001.txt` 在 8GB 上限以內，會整份複製。清單裡指向的 wav、npy、pt 不下載，只對每種後綴探一個是否存在。

mert、mhubert 先不要當成 v9。等摘要裡的樣例行出來，才知道這些 txt 是路徑、id，還是向量。

請在 hk-rl-develop-00 拉下再跑：

```
cd /home/ma-user/work/YuE2
git pull
python public/lisi_data_survey.py
```

把新的 `/cache/lisi_data/SUMMARY.txt` 貼回來。面板「自家數據」已加一列 v210 canonical，數字仍是未讀。`suno_134w` 那列改成路徑已補上、尚未重跑。

本次更新的文件：
- `public/lisi_data_survey.py`
- `public/panelapp/static/panel.html`
- `tests/retrain/test_lisi_survey.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
