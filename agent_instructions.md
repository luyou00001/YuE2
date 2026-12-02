# GPU 全名，以及每台伺服器一行狀態

GPU 卡片現在顯示完整名稱，例如 `GPU 0: Tesla V100-SXM2-32GB`。一行放不下就換到下一行，不再省略。卡片之間、以及利用率和顯存之間的間距都放寬了。

`open_panel_tunnel.ps1` 的狀態改成每台伺服器一行，時間在原位跳動。200 是綠色，其他是紅色。之前兩台擠在同一行，刷新時第二台被蓋掉，所以只看得到 34456。

公司電腦等同步完成，或先 `git pull`，然後重新跑：

```
.\open_panel_tunnel.ps1
```

終端會停在這兩行上：

```
[10:10:00] 34456 GET 200
[10:10:00] 34178 GET 200
```

然後重整 `http://127.0.0.1:8765`。Ctrl+C 只停這個終端，隧道、遠端面板和轉譜都繼續跑。

本次更新的文件：`public/v100_panel.py`、`open_panel_tunnel.ps1`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
