**五台收不到診斷的原因找到了，我已經改好接回的流程，但還沒有任何一台被動過。** 我碰不到 V100，下面的步驟要你在 Windows 上跑。

**原因（從代碼確認）**

- 每台面板用 `/cache/yue2_panel/machine_id` 當自己的名字（`node-34178` 這類）。`/cache` 清空後這個檔案沒了，代碼找不到就把自己叫成 `local`。
- 叫 `local` 的面板把狀態寫到 OBS 的 `yue2_machines/local/`，也只讀 `local/command.json`。34456 的檢視面板讀的是 `node-<port>/status.json`，診斷請求也寫給 `node-<port>`，兩邊永遠對不上。
- 只有 34456 回得來，是因為它的 `machine_id` 還在，面板也還在跑。
- 另外，重啟後五台的面板進程一定沒了，不會自己拉起。倉庫在 `/home/ma-user/work/YuE2`，不在 `/cache`，應該還在；不在的話 `sync_to_linux.ps1` 會重建。
- 還有兩個會卡住下一步的問題：`panel_state.json` 的 `copy_done` 是 true，所以「新服務器複製 yue2_files」卡片只顯示已完成、沒有按鈕；而且這個按鈕只發給四台 spare，不含 34178，它的權重也被清掉了。

**我改了什麼**

1. `open_panel_tunnel.ps1`：啟動每台面板前先寫 `machine_id`（`node-<port>`）。以後 `/cache` 再被清，跑一次這個腳本就接回。
2. `public/v100_panel.py`：複製權重按鈕改為發給 34456 以外的五台（含 34178）。
3. `public/panel_state.json`：`copy_done` 改成 false，複製卡片的按鈕回來。
4. `docs/v100_servers.md`：加了「/cache 被清空後」的恢復順序。

驗證：我在本機用臨時目錄把新的遠端啟動指令跑了一遍，寫出 `node-34178`，面板正常起來；`v100_panel.py` 編譯通過。PowerShell 這裡跑不了，腳本只多了一段字串和一行 `Replace`，仍是純 ASCII、單行指令。

**你在 Windows 上依序做**

```
.\sync_to_linux.ps1
.\open_panel_tunnel.ps1
```

1. `sync_to_linux.ps1` 內含一次 `git pull`，會把這次的修改推到六台。
2. `open_panel_tunnel.ps1` 會逐台印 `Panel started on ...`，並寫好 `machine_id`、重啟面板、打開 8765 隧道。34456 的轉譜不會被停。
3. 重整面板，按「收集診斷」，應該六台都回。有哪台沒回，把腳本裡那台的輸出和診斷貼給我。
4. 面板上按「新服務器複製 yue2_files」，等五台日誌都出現 `copy_done`。
5. 先不要按「五台批量推理 5 萬首」，複製完告訴我，由你決定什麼時候開。

重連後如果有哪台自己開始跑東西，是 OBS 裡留著舊命令，告訴我，我來清。

**要你決定的一件事**

五台本地的 `.ok` 標記沒了，現在按「執行」會把之前約 793 首（約佔 5 萬首的 1.6%）重新生成，雖然它們已經在 OBS 上。我可以加「OBS 上已有就跳過」，但有一個副作用：跳過的 793 個標記會在開頭一次寫出，面板的剩餘時間會被拉歪，要一併處理。要不要做，你說了算；不做的話損失不大，直接重跑即可。

我沒有碰 GPU，H200 上 V1 到 V4 的訓練不受影響。

**本次更新的文件**

- `open_panel_tunnel.ps1`
- `public/v100_panel.py`
- `public/panel_state.json`
- `docs/v100_servers.md`
