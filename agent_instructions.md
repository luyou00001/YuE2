# 在公司電腦重開兩台面板

在 `D:\linux_output\AI_MUSIC\YuE2` 先停再開：

```
.\stop_panel_tunnels.ps1
.\open_panel_tunnel.ps1
```

第一條關掉本機的 8765 和 8766，並登入兩台 V100，只停掉 `public/v100_panel.py`。轉譜不會停。

第二條在兩台重新啟動面板，只開本機隧道 `http://127.0.0.1:8765`，然後這個終端會停在一行狀態上，時間每 3 秒跳一次，例如 `34456 GET 200 | 34178 GET 200`。Ctrl+C 只停這個終端和本機隧道，遠端面板繼續跑。

GPU 卡片標題改成一行 `GPU 0: Tesla ...`，放不下的型號用省略號。利用率和顯存的間距收小，讓 8 張卡在這一欄裡看完。

本次更新的文件：`stop_panel_tunnels.ps1`、`open_panel_tunnel.ps1`、`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
