同步推送成功之後，會自己重開各台面板，並確認本機 `http://127.0.0.1:8765` 的隧道還在。8765 已經開著就沿用，沒開才補一條。然後同步腳本結束，不會停在狀態迴圈裡。

所以不用再切到另一個終端重跑 `.\open_panel_tunnel.ps1`。那個視窗如果已經開著、在看每台的 GET，可以留著。想看狀態行時，仍然可以單獨跑它。

這只重開面板行程和隧道，不殺正在跑的生成或訓練。公司電腦要先拉到這次提交。正在跑的 `.\watch_sync_to_linux.ps1` 要重開一次，才會用到新的同步腳本。

本次更新的文件：
- `sync_to_linux.ps1`
- `open_panel_tunnel.ps1`
- `watch_sync_to_linux.ps1`
- `docs/v100_servers.md`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
