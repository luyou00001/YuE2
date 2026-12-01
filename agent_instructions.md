# 第二台用 34178，GPU 可以切頁

第二台是 `ma-user@10.155.175.163`，端口 **34178**，密鑰 `C:\Users\c00871154\.ssh\hk-develop.pem`。代碼同步不走現有的 `rl-node`，遠端名是 `v100-34178`。

在公司電腦的倉庫目錄：

```
.\sync_to_linux_34178.ps1
.\watch_sync_to_linux_34178.ps1
```

第一條先建立伺服器上的 git。第二條留著，以後分支有新提交就推到這台。隧道是另一個本機端口，避免和現有面板衝突：

```
.\open_panel_tunnel_34178.ps1
```

瀏覽器開 `http://127.0.0.1:8766`。現有這台仍是 `http://127.0.0.1:8765`。

兩台都要寫機器編號，面板才對得上：

```
echo node-34456 > /cache/yue2_panel/machine_id
echo node-34178 > /cache/yue2_panel/machine_id
```

第一行在現有這台。第二行在新機器。新機器啟動面板：

```
PYTHONPATH=src python public/v100_panel.py
```

面板每 10 秒把本機 GPU 和正在跑的任務寫到 OBS 的 `yue2_machines/<機器編號>/status.json`。目前這頁的 GPU 區塊上方有機器按鈕，本機是即時 nvidia-smi，另一台顯示它最近一次上傳的狀態。

權重不在 git 裡。從第一台複製到第二台的 `/cache/yue2_files/`：

| 目錄 | 第二台現在要不要 |
| --- | --- |
| `MERT-v2-FullSong` | 要。抽語義碼用 |
| `YuE2-Vae` | 要。抽 latent 用 |
| `yue2-mothersuperior-realaudio-tokenizer-v4` | 要。v9 頭和 NAR LoRA |
| `YuE2-3B` | 正式訓練前要。這次小測試不載入它 |
| `SheetSage2` | 這台不轉 ABC 就先不要 |

環境仍用現有的 PyTorch-2.0.0，不要升級 torch。新機器先不要啟動 32 進程轉譜，那份工作留在現有這台。

本次更新的文件：`sync_to_linux_34178.ps1`、`watch_sync_to_linux_34178.ps1`、`open_panel_tunnel_34178.ps1`、`public/panel_machines.json`、`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
