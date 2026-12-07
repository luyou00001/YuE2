已改好：保留已生成資料、hk-train-02 加入、6 台 48 個 worker 平均分配、加了防爆內存機制。V100 上我無法實跑，下面寫清楚哪些是測過的、哪些沒有。

## 怎麼分
- 已完成名單：`public/retrain_done_ids.txt`，591 首（來自你貼的完整報告），這些不重做。
- 剩餘 49,409 首，按 5 萬首清單順序輪流發給 48 個 worker，每個 1,029 或 1,030 首。
- 機器編號是它在 `v100_servers.json` 裡的順序：0 hk-train-02、1 sun-dev-01、2 qwen-01、3 qwen-02、4 qwen-03、5 rl-develop-01。worker 編號 = 機器編號×8 + GPU 序號。
- 每台各自算同一份分配，只寫自己的 `/cache/yue2_retrain/plan/w<g>.jsonl`。
- 重啟時保留：面板的「執行」和「重跑」都不會再刪資料（不再傳 `--fresh`），worker 會跳過有 `.ok` 的歌，最多重做每個 worker 正在做的那一首。
- 用真實 5 萬首清單測過：6 台算出的 plan 哈希相同，分到的 49,409 首沒有重複、沒有遺漏、不含已完成名單。

## 防爆內存
- worker 做完 6 首就退出，由 supervisor 立刻換新進程；RSS 超過 40 GB（或第一首後 RSS+15 GB 取較大者）也換；可用內存低於 60 GB 且該 worker 超過 15 GB 時也換。
- 每首後 `gc.collect()` + `malloc_trim(0)`，`MALLOC_ARENA_MAX=2`。
- 每首日誌多了 `rss=…GB avail=…GB life=…`。
- 連續 3 首失敗的 worker 退出，20 秒後重啟，連續崩 3 次放棄該 worker，其他繼續。失敗兩次的歌會跳過。
- 參數可用環境變量調：`YUE2_RECYCLE_SONGS`、`YUE2_RSS_LIMIT_GB`、`YUE2_AVAIL_LIMIT_GB`。

## 面板
- 6 台都有執行 / 重跑 / 停止；重跑的確認框改成「已生成的歌會保留」。
- 進度總數讀 `shard.txt`（本機分到的 + 保留的）；機器列顯示可用內存和生成進程的 RSS 總和。
- 數據報告也會讀 `plan/w*.jsonl`。

## 測試
- `tests/retrain/` 12 個、面板 39 個通過，瀏覽器檢查通過（H200 上跑的）。

## 沒驗證的
- 內存增長的根因我沒證明；換進程只是治標，有可能治不了。
- 每次換進程要重新載模型，估計多 3–5% 時間，沒實測。
- 保留名單假設那 591 首還在原機器上；某台 /cache 再被清，這些歌就丟了，plan 不知道。
- 速度：約 190 首/小時，剩餘 49,409 首要 10–11 天，比面板舊的 6–9 天長。

## 你重啟時
1. 同步代碼，等面板自動重啟（沒任務時才會）。
2. 在 sun-dev-01 的面板按「全部」批量推理，或每台各按一次。重啟後第一件事：看每台 `shard.txt` 的 `remaining` 和 `sha256` 是否一樣（診斷裡有）。
3. 先盯第一個 recycle（約 1 小時後），看 `rss=` 是否在換進程後回落。

## 還等你決定
- 每 500 首上傳 OBS（現在只在全做完才上傳）。
- 30 秒資源採樣寫到不會被清的地方。

## 本次更新的文件
- `public/yue2_retrain.py`
- `public/retrain_done_ids.txt`
- `public/yue2_data_report.py`
- `public/panelapp/{config,diag,fleet,gpuview,jobs,machines,progress,system,views}.py`
- `public/panelapp/static/panel.js`
- `tests/retrain/conftest.py`
- `tests/retrain/test_plan.py`
- `tests/panel/test_status_and_page.py`
- `docs/v100_servers.md`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
