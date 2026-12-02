# 7 台伺服器和三欄版面

5 台新機器都是 `ma-user@10.155.175.163`，金鑰是 `hk-develop.pem`，端口分別是 39404、38337、33496、36398、31134。加上現有的 34456（`Saxphone.pem`）和 34178（`hk-develop.pem`），清單在 `docs/v100_servers.md`。

代碼同步改成只做一次 `git pull`，然後依序推到這 7 台。公司電腦留一個 `.\watch_sync_to_linux.ps1` 就好。`sync_to_linux_34178.ps1` 現在只是轉去同一支腳本，不會再 pull 第二次。

版面改成左、中、右三等份。右邊只放 GPU，7 台同時顯示，每台 4 列 2 行。中間上面是「本輪Agent回答」，下面是任務。左邊最上面是 Git 同步，8 個步驟並排成方塊；代碼樹改到同步記錄下面，高度維持 320px。推理流程、訓練流程和日誌留在左邊。

新的 5 台 GPU 要等那台寫了 `node-端口` 的 machine_id，並且面板在跑，才會從「尚未回報」變成實際顯存。這幾台現在還在跑別的任務，不要拿去重做轉譜。

同步完成後重開 34456 的面板，再重整 `http://127.0.0.1:8765`。

本次更新的文件：`docs/v100_servers.md`、`sync_to_linux.ps1`、`sync_to_linux_34178.ps1`、`watch_sync_to_linux.ps1`、`watch_sync_to_linux_34178.ps1`、`public/panel_machines.json`、`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
