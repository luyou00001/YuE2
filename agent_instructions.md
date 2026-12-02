# 複製完成，四台分批轉譜，H200 單獨開面板

新服務器複製 yue2_files 已標成完成。任務卡不再給執行按鈕。

轉譜改由四台閒置機器分片，語義繼續只在 34178：

| 份 | 機器 |
|---|---|
| 0 | hk-jukebox-qwen-01，39404 |
| 1 | hk-jukebox-qwen-02，38337 |
| 2 | hk-jukebox-qwen-03，33496 |
| 3 | hk-rl-develop-01，31134 |

每台 8 張 GPU、每張 4 個進程。S3 上已經有 ABC 的歌會跳過。同步並重開面板後，在「四台分批轉譜」按重跑。34456 上正在跑的整份轉譜會先停掉，避免和這四台重複做同一首歌。34178 的語義不會停。

H200 不進 V100 的伺服器清單，也不讀 V100 的狀態。這台登入後的 nvidia-smi 是 8 張 L20X。`/public` 只有 root 能新建目錄，這個帳號沒有 sudo，所以 `/public/sun` 建不出來。資料改放在帳號已經擁有的 `/public/liubo/sun`，下面仍是 `yue2_files`、`yue2_outputs`、`yue2_panel`。

H200 面板綁在 `0.0.0.0:8765`，瀏覽器打開 http://47.82.163.12:8765/ 。登入帳號可以填 `sun`，密碼在這台的 `/public/liubo/sun/yue2_panel/access.txt`，沒有寫進 git。若外網打不開，需要在雲端安全組放行 8765，目前對外開著的是 SSH 端口 31399。

這台會用開源權重跑通一首短歌的推理、SheetSage 轉譜，以及 v9 語義碼和 VAE latent，不連 S3。

本次更新的文件：`public/v100_panel.py`、`public/suno12w_sheetsage.py`、`public/h200_demo.py`、`public/h200_server.json`、`public/panel_state.json`、`public/panel_flow.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
