## 原因

面板上標成「本機」的，是瀏覽器 8765 這條隧道連到的機器，不是同步腳本選的主機。

`hk-sun-dev-01` 是清單第一台，role 是 view。它之前連不上時，隧道按順序改連下一台 `hk-jukebox-qwen-01`（端口 39404）。之後每次同步看到 127.0.0.1:8765 已經回 200，就留着這條舊隧道，不會改回 34178。所以畫面還是 jukebox。

12:08 那次同步印的 `Host is hk-sun-dev-01` 只代表推代碼用的主機，不代表瀏覽器隧道。

## 修改

下一次同步如果 `hk-sun-dev-01` 又能 SSH，會關掉連到備用機的 8765，再打開到 34178 的隧道。它仍然連不上時，才繼續用現在這台。

公司電腦拉下這次代碼後，重開 `watch_sync_to_linux.ps1`，或再跑一次 `sync_to_linux.ps1`。瀏覽器重新整理後，「本機」應是 hk-sun-dev-01。

本次更新的文件：
- `open_panel_tunnel.ps1`
- `docs/v100_servers.md`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
