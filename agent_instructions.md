# 新服務器一起複製 yue2_files

任務欄加了「新服務器複製 yue2_files」。按執行之後，這四台會同時跑 `copy_files_from_s3_roma_sh.py`：

- hk-jukebox-qwen-01，39404
- hk-jukebox-qwen-02，38337
- hk-jukebox-qwen-03，33496
- hk-rl-develop-01，31134

每台把 `s3://bucket-1857/z60109380/sun_data_processing/yue2_files` 複製到自己的 `/cache/yue2_files`。不在 hk-train-02 和 hk-sun-dev-01 上跑。

每台標題上也有自己的執行、殺死進程和重跑。任務欄的執行是四台一起開始。約 10 秒內會看到狀態從「已送出」變成「複製權重」。

公司電腦同步後，重跑 `.\open_panel_tunnel.ps1`，再開 `http://127.0.0.1:8765` 按執行。這只重開面板，不殺正在跑的轉譜和語義進程。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
