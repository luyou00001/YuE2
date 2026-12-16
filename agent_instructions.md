# 主機連不上就換下一台

`hk-sun-dev-01` 是清單第一台，也是現在瀏覽器隧道的主機。它連不上時，同步會在開面板之前停掉，所以整個頁面打不開。

現在 `watch_sync_to_linux.ps1` 會按 `public/v100_servers.json` 的順序試 SSH。第一台沒反應就印一行，改用下一台當主機，本機仍然開 `http://127.0.0.1:8765`。關掉的那台不推送，其他台照樣更新。面板也會在這台新主機上起來。

下一台是 `hk-jukebox-qwen-01`（39404）。它也關了就再往下，依序是 `hk-jukebox-qwen-02`、`hk-jukebox-qwen-03`、`hk-rl-develop-00`、`hk-rl-develop-01`、`hk-train-02`。

公司電腦要先停掉正在跑的 watch 視窗，手動拉一次新腳本，再重開 watch。舊的 watch 連不上第一台時會在 `git pull` 之前停住，所以不會自己換到新邏輯。

```
git pull
.\watch_sync_to_linux.ps1
```

本次更新的文件：`v100_servers.ps1`、`sync_to_linux.ps1`、`open_panel_tunnel.ps1`、`docs/v100_servers.md`、`.cursor/skills/yue2-v100-panel/SKILL.md`
