# 面板重啟失敗的原因

`open_panel_tunnel.ps1` 把多行 bash 傳給伺服器。公司電腦的腳本是 CRLF，bash 收到的路徑是 `/home/ma-user/work/YuE2\r`，所以兩台面板都沒有啟動，GET 一直是 fail。curl 的連線錯誤又直接印出來，狀態行就被往下推。

遠端開關指令改成單行。檢查時不再印 curl 錯誤。終端會像 git watch 一樣停在同一行，時間原地跳：200 是綠色，其他狀態是紅色。

在 `D:\linux_output\AI_MUSIC\YuE2` 先拉這次更新，再跑：

```
.\open_panel_tunnel.ps1
```

同一行變成 `34456 GET 200 | 34178 GET 200` 之後，打開 `http://127.0.0.1:8765`。Ctrl+C 只停這個終端，本機隧道和兩台面板繼續跑，轉譜也不停。

本次更新的文件：`open_panel_tunnel.ps1`、`stop_panel_tunnels.ps1`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
