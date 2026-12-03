# 環境、外網面板、回答同步

## 激活環境

在這台 H200 上執行：

```bash
source /public/sun/venv/bin/activate
export YUE2_DATA=/public/sun
export PATH="/public/sun/bin:$PATH"
```

這個環境用的是機器上原有的 PyTorch。ffmpeg 在 `/public/sun/bin`。

## 在瀏覽器打開 H200 面板

面板已經在這台機器的 `8765` 上聽。從外網直接連 `http://47.82.163.12:8765/` 目前會超時，雲端只把 `31399` 轉到 SSH。

在公司電腦另開一個終端，把 H200 的 8765 接到本機 8766，這樣不會和 V100 已經佔用的 8765 撞在一起：

```powershell
ssh -p 31399 -L 8766:127.0.0.1:8765 sun@47.82.163.12
```

瀏覽器打開 http://127.0.0.1:8766/ 。登入帳號填 `sun`，密碼在這台的 `/public/sun/yue2_panel/access.txt`。

如果要不用隧道、直接用外網網址打開，需要在安全組把一個外網端口轉到這台的 8765。我這邊改不了那條轉發。

## 回答同步到兩個面板

之後每一輪完整回答都會追加到 `public/panel_replies.jsonl`。V100 和 H200 的「本輪Agent回答」讀的是同一份文件。這條已經寫進 `.cursorrules`。

V100 等代碼同步完成後，重整 http://127.0.0.1:8765 。H200 面板已重開，走上面的隧道後重整 http://127.0.0.1:8766 ，這一則就在回答選單的最新一項。

本次更新的文件：`.cursorrules`、`public/v100_panel.py`、`public/panel_replies.jsonl`、`.cursor/skills/yue2-v100-panel/SKILL.md`
