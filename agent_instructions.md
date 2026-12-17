# 沒開的服務器跳過，面板標未開啟

這次同步其實已經把面板開在 `hk-jukebox-qwen-01`。看著像結束不了，是因為後面 `hk-rl-develop-00` 推送失敗，watch 就每 10 秒整段重跑，面板也被反覆重開。

`hk-sun-dev-01` 是確認沒開的。它會被跳過，不再參加推送，也不再拖住結束。面板保持開著，瀏覽器仍是 `http://127.0.0.1:8765`。

沒開的機器會寫進主機的 `/cache/yue2_panel/down_hosts.json`。頁面上那一列變成：

```
10.155.175.163:34178 hk-sun-dev-01 未開啟
```

按鈕也是不能按的「未開啟」。它重新開機之後，下一次 watch 連得上，這行會恢復成實際任務。

`hk-rl-develop-00` 不是關機。它的推送被工作目錄裡未追蹤的 `public/yue2_retrain_audit.py` 擋住。這次起這種失敗只印警告，不再讓整次同步失敗、也不再把面板關掉。那台要等目錄清掉或改掉那個檔，下一次同步才會更新到。

公司電腦先停掉 watch，手動拉一次，再重開：

```
git pull
.\watch_sync_to_linux.ps1
```

本次更新的文件：`v100_servers.ps1`、`sync_to_linux.ps1`、`open_panel_tunnel.ps1`、`public/panelapp/machines.py`、`public/panelapp/fleet.py`、`public/panelapp/static/panel.js`、`docs/v100_servers.md`、`.cursor/skills/yue2-v100-panel/SKILL.md`
