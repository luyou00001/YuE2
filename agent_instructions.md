hk-rl-develop-00 的面板沒有跑起來。日誌裡兩次都是 `Address already in use`：8765 已經被舊行程佔着，新的 `v100_panel.py` 綁不上。佔着埠的那個行程命令列被 `ps` 截斷，所以原本只按檔名去殺，沒有殺到。它也就沒有用 `node-36398` 把狀態傳到主機，畫面上才一直是尚未回報。

啟動腳本改成先用完整命令列找面板，再用 `fuser` 把 8765 上的行程清掉，等一秒再啟動。公司電腦拉到這次提交後，重跑一次同步或 `.\open_panel_tunnel.ps1`。這台的 `panel.log` 末尾應出現 `panel http://127.0.0.1:8765`，面板上也不再是尚未回報。

全部複製是寫一條指令給 `node-36398`。這台面板當時沒有用這個編號在跑，所以那次複製沒有在它上面開始。我從這裡看不到它的 `/cache`。等它回報之後，再按一次全部複製。

hk-rl-develop-00 已排到 hk-rl-develop-01 上面。順序現在是 hk-sun-dev-01、三台 jukebox、rl-develop-00、rl-develop-01、hk-train-02。

本次更新的文件：
- `open_panel_tunnel.ps1`
- `public/panelapp/server.py`
- `public/v100_servers.json`
- `docs/v100_servers.md`
