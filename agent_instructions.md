## 原因

同步在印出 `hk-train-02 34456 is off. Skipping it.` 之後停住，錯誤是 `Argument types do not match`。

這是 Windows PowerShell 5.1 的問題。`v100_servers.ps1` 用 `List.Add($server) | Out-Null` 記下沒連上的機器，5.1 會把這次呼叫判成型別不合，整個 `sync_to_linux.ps1` 就中斷。後面的 pull 和推送都還沒開始。

## 修改

沒連上的機器改用普通陣列記下，不再呼叫 `List.Add`。面板狀態那一排也改成陣列，避免之後重開面板時碰到同一種呼叫。

公司電腦拉下這次提交後，把正在跑的 `watch_sync_to_linux.ps1` 停掉再重開。它會再偵測到 `2243a56` 和本機的差異，然後把同步跑完。hk-train-02 仍然跳過。

本次更新的文件：
- `v100_servers.ps1`
- `open_panel_tunnel.ps1`
