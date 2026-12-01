# 在公司電腦關掉 8765 和 8766

這兩個端口是公司電腦上的隧道，不是伺服器上的轉譜。在 `D:\linux_output\AI_MUSIC\YuE2` 執行：

```
.\stop_panel_tunnels.ps1
.\open_panel_tunnel.ps1
```

第一條停掉 8765 和 8766。第二條只重開 8765。瀏覽器再開 `http://127.0.0.1:8765`。8766 先不要開。

任務欄的「殺死進程」和「重跑」改成同一行，按鈕之間 8px，不再各自帶一大塊下邊距。GPU 卡上的長型號縮成 `V100`，一行顯示完。機器按鈕也改成 `34456` 和 `34178`。

本次更新的文件：`stop_panel_tunnels.ps1`、`public/v100_panel.py`、`public/panel_machines.json`、`public/panel_state.json`
