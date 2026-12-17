## 路徑和 10 萬

`/home/sun`、`/public/sun` 改成 `/home/sunchoi`、`/public/sunchoi`，之後按這兩個新路徑。

suno_10w 和之前的 12 萬不是同一批。這 104,363 首是純音樂，prompt 只有風格、沒有歌詞，就這樣用。

## 怎麼開

網頁 64 卡先不用。任務欄加了一張「六台提取 240 萬 ABC 和 v9」，分法和批量推理一樣。

1. 公司電腦先拉下這次代碼，再同步到 6 台。
2. 打開 V100 面板，任務欄勾「這次用」的機器。六台都勾就是 6 份。
3. 按執行。每台用自己的 GPU，一張卡一個 worker。歌先按機器分，再分到這台的卡上。
4. 順序是 94 萬、suno_134w、最後 suno_10w。

權重讀 `/cache/yue2_files` 裡的 `MERT-v2-FullSong`、`SheetSage2`、`yue2-mothersuperior-realaudio-tokenizer-v4/tokenizer_head_joint_v9.safetensors`。輸出在各台 `/cache/yue2_lisi_abc_v9`。已有的 `.abc` 和 `.sem.npy` 會跳過。重跑不刪這些檔。

服務器標題上，正在提取的那台會顯示「提取 ABC 和 v9」，可以殺死進程或重跑。一次一台仍然只跑一個任務，提取和批量推理不能同時開。

本次更新的文件：
- `public/lisi_abc_v9.py`
- `public/panelapp/config.py`
- `public/panelapp/jobs.py`
- `public/panelapp/procs.py`
- `public/panelapp/fleet.py`
- `public/panelapp/progress.py`
- `public/panelapp/status.py`
- `public/panelapp/views.py`
- `public/panelapp/machines.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.js`
- `public/panelapp/static/panel.html`
- `tests/retrain/test_lisi_abc_v9.py`
- `tests/panel/test_jobs.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
