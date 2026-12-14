同步代碼到華北一現在會先彈窗，讓你選哪一台跑這次日誌。正在跑別的任務的那台仍會拒絕，換一台閒置的就可以。日誌出現在你選的那台。

每台的指令框上面會顯示目前目錄。在框裡打 `cd` 會記住新路徑，下一條指令從那裡接著跑。「回到 YuE2」把路徑設回 `/home/ma-user/work/YuE2`。

a、b、c 和現在能選的四個權重不是同一件事：

- a：原版 YuE2 自己抽一串碼，再用官方 decoder。
- b：原版 YuE2 用另一個 seed 再抽一串，不是 a 那一串，再用 v9 decoder。
- c：合併 L2 自己抽碼，再用 v9 decoder。

合併 L2、原版、未合併的 5501、合併後的 5501，都是語意模型的選擇，沒有對上 a b c。推理的權重欄加了一個「a b c」。勾好之後按「生成勾選的 a b c」，會在所選服務器上跑。它需要那台有訓練集以外的 prompt 和 L2 權重，輸出在 `/cache/yue2_listen/abc`，頁面是 `/abc`。

本次更新的文件：
- `public/panelapp/jobs.py`
- `public/panelapp/procs.py`
- `public/panelapp/fleet.py`
- `public/panelapp/machines.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.js`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/h200_abc_listen.py`
- `tests/panel/test_jobs.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
