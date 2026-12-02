# 伺服器改讀清單，右邊改成直排 GPU

`public/v100_servers.json` 現在是唯一清單。36398 已拿掉，剩下 6 台，並寫上你給的名稱：

- hk-train-02，34456
- hk-sun-dev-01，34178
- hk-jukebox-qwen-01，39404
- hk-jukebox-qwen-02，38337
- hk-jukebox-qwen-03，33496
- hk-rl-develop-01，31134

`set_machine_id.ps1`、`sync_to_linux.ps1`、`open_panel_tunnel.ps1`、`stop_panel_tunnels.ps1` 都讀這份檔，不再各自寫死主機。

版面改成左邊 25%、中間 25%、右邊 50%。任務欄裡的機器切換和快捷按鈕已拿掉。每台服務器在右邊直排 8 行 GPU，標題是 `ssh://10.155.175.163:端口 名稱`，後面是該台的殺死進程或重跑。GPU 右邊是該台日誌。

公司電腦同步後，重跑 `.\open_panel_tunnel.ps1`。終端應停在 6 行，每行一台的名稱、端口和 GET。瀏覽器仍只開 `http://127.0.0.1:8765`。

本次更新的文件：`public/v100_servers.json`、`v100_servers.ps1`、`set_machine_id.ps1`、`sync_to_linux.ps1`、`open_panel_tunnel.ps1`、`stop_panel_tunnels.ps1`、`watch_sync_to_linux.ps1`、`docs/v100_servers.md`、`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
