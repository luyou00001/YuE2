# GPU 間距改回和任務同一組

上次把 GPU 網格的內距和外邊距寫成 0，列高又允許縮到 0，所以比任務區更擠。長條還被設成自動拉高。

現在 GPU 網格和任務列表用同一組寫法：`padding: 2px 6px 8px 0`、`margin: 0 0 8px`。卡片之間的 `gap` 也改成任務列表的 12px，這個 gap 只在卡片之間，不加在底部。兩排是 `minmax(min-content, 1fr)`，不會被壓得比內容更窄。

利用率和顯存的長條固定 `height: 6px`。多出來的空間只用來把子塊裡的空隙稍微分開。

公司電腦等同步完成後，重新跑：

```
.\open_panel_tunnel.ps1
```

然後重整 `http://127.0.0.1:8765`。轉譜不會停。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
