# 6 台被收成一次 SSH

`Bad port '34456 34178 39404 38337 33496 31134'` 是 Windows PowerShell 5.1 把清單回傳的陣列又包了一層。腳本以為只有一台，於是把 6 個端口、6 把密鑰、6 個名稱都塞進同一個 `ssh -p` 和 `-i`。所以密鑰檔找不到，面板也沒重開。

`stop_panel_tunnels.ps1` 只停掉了公司電腦上的隧道（pid 29952）。遠端面板沒停到，因為 SSH 在送出前就失敗了。

這次已改成每台各輸出一個物件。自動同步停在 SSH 檢查，還沒執行 `git pull`，所以公司電腦不會自己拿到修正。請在那個 watch 視窗按 Ctrl+C，然後手動：

```
git pull
.\watch_sync_to_linux.ps1
.\open_panel_tunnel.ps1
```

瀏覽器仍是 `http://127.0.0.1:8765`。

本次更新的文件：`v100_servers.ps1`、`sync_to_linux.ps1`、`open_panel_tunnel.ps1`、`public/panel_state.json`
