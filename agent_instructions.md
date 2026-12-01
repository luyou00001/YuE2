# 兩個腳本都在公司電腦跑，瀏覽器只留 8765

不用登入伺服器再執行。在 `D:\linux_output\AI_MUSIC\YuE2` 裡先後跑這兩條，每條會自己登入對應的機器並寫上編號：

```
.\set_machine_id_34456.ps1
.\set_machine_id_34178.ps1
```

以後加機器，也是在這台公司電腦加一個同樣的腳本，並在 `public/panel_machines.json` 加一行。瀏覽器不用多開端口。

只看 `http://127.0.0.1:8765`。8766 可以停掉。任務欄上方會列出每一台機器和它正在做的事，點那一行，下面的 GPU 就換成那台。新機器只要在伺服器上跑著面板，約 10 秒上傳一次狀態。它沒有跑面板時，那一行會寫尚未回報，但不用為了看它再開一個 8766。

在新機器上啟動面板的指令仍是：

```
PYTHONPATH=src python public/v100_panel.py
```

兩台面板都要重開一次，這份列表才會出現。不要停轉譜。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
