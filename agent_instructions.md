## 為什麼 pip 沒裝上

日誌裡的 Python 是 `/home/ma-user/anaconda3/envs/PyTorch-2.0.0/bin/python`。指令框裡直接打 `pip install mir_eval` 用的不是這個環境，而且提取還佔著任務時，指令框會被拒，所以看起來沒反應。

這次日誌只證明缺 `mir_eval`。SheetSage 載入時先死在這裡，後面的 `pretty_midi` 和 `mido` 還沒輪到。`soundfile` 是 v9 讀音頻要用的。不要裝 `SheetSage2/requirements.txt`，那份會把 torch 換成 2.8。

## 怎麼批量裝

提取頁加了「安裝缺包」。勾要裝的機器再按。它在每台跑：

```
/home/ma-user/anaconda3/envs/PyTorch-2.0.0/bin/python -m pip install mir_eval==0.8.2 pretty_midi==0.2.10 mido==1.3.3 soundfile
```

裝完看該台日誌有 `pkgs_ok`，再重跑提取。公司電腦要先拉下這次代碼並同步到 6 台，按鈕才在。

本次更新的文件：
- `public/install_lisi_pkgs.sh`
- `public/panelapp/jobs.py`
- `public/panelapp/procs.py`
- `public/panelapp/server.py`
- `public/panelapp/views.py`
- `public/panelapp/static/panel.js`
- `tests/panel/test_jobs.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
