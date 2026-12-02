# GPU 兩排撐滿區塊

GPU 區塊現在和任務區塊一樣，撐滿自己那一半。底部留的空隙跟任務列表相同。8 張卡分成上下兩排，兩排平分這塊的高度，不再堆在上方。

公司電腦等同步完成後，重新跑：

```
.\open_panel_tunnel.ps1
```

然後重整 `http://127.0.0.1:8765`。轉譜不會停。

本次更新的文件：`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
