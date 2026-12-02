# 每種腳本只留一份

公司電腦現在只用這五支，每支都對 7 台操作：

```
.\set_machine_id.ps1
.\sync_to_linux.ps1
.\watch_sync_to_linux.ps1
.\stop_panel_tunnels.ps1
.\open_panel_tunnel.ps1
```

`set_machine_id.ps1` 會在 7 台上寫入 `node-端口`。你重開前先跑它。

`open_panel_tunnel.ps1` 會重開 7 台面板，終端停在 7 行上，每行一台的 GET。200 是綠色。瀏覽器仍然只開 `http://127.0.0.1:8765`，連的是 34456。

已刪掉 `sync_to_linux_34178.ps1`、`sync_to_linux_7.ps1`、`watch_sync_to_linux_34178.ps1`、`set_machine_id_34456.ps1`、`set_machine_id_34178.ps1`、`open_panel_tunnel_34178.ps1`。

本次更新的文件：`set_machine_id.ps1`、`open_panel_tunnel.ps1`、`stop_panel_tunnels.ps1`、`docs/v100_servers.md`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
