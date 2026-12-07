準備好了。**請先在 6 台服務器上各跑一次數據報告，貼給我，我再改生成代碼。** 這輪我還沒動 `yue2_retrain.py`。

## 1. 數據報告腳本 `public/yue2_data_report.py`
只讀、只用標準庫、幾秒跑完，不會改 `/cache/yue2_retrain` 裡任何東西。在每台（包括 hk-train-02）：

```bash
cd /home/ma-user/work/YuE2
git pull origin agent-auto-draft   # 或用你平常的同步方式把這個檔案送過去
python public/yue2_data_report.py
```

輸出會被 `=====` 兩行框起來，請整段複製。另外也存在 `/cache/yue2_panel/data_report.txt`。報告內容：
- 這台的機器編號、`shard.txt`、磁碟、記憶體，以及生成進程是否還在跑（還在跑會給警告，報告就不是定格的）。
- 已完成歌曲數（有 `.ok` 的）、其中檔案齊全的有幾首、缺哪一類檔案、沒有 `.ok` 的半成品、大小為 0 的檔案、mp3 和 flac 數量與大小。
- 按 `batch_XXXXX` 資料夾的分布、這台的歌是否都落在自己的 prompts 檔裡、最早和最近一首的時間、`work` 殘留、`failures.tsv`、`uploaded.txt`。
- 最後附上 **全部已完成歌曲的 id 清單**。新的生成邏輯要靠這份清單，只分配還沒做的歌給 6 台。

用一棵假的目錄樹測過：檔案齊全、缺 latent、無 `.ok` 半成品、`work` 殘留都能正確報出來。還沒在真機上跑過。

兩點提醒：
- hk-rl-develop-01 重啟過，它的 `/cache` 可能已經被清空，報告會直接說目錄不存在或是 0 首，這是正常的，也請貼給我。
- 6 份報告裡 id 清單加起來約幾百行，貼的量不大。

## 2. 面板已關掉三個任務
- 刪掉 `sheetsage_12w`（分批轉譜）和 `semantic_12w`（語義與 latent）：任務卡、進度條、每台機器上的按鈕、後端路由、狀態欄位和相關函數都移除了，這兩個任務名現在回 404。
- 「新服務器複製 yue2_files」的任務卡也移除了。
- 我 **保留了「全部複製 yue2_files」那個按鈕**，因為機器重啟、`/cache` 被清空後還要用它。如果你連它也要關，告訴我。
- V100 的任務區現在只剩「批量推理」一張卡。
- 本地測試 27 個通過，瀏覽器檢查也過了（任務區只有 1 張卡，6 台機器正常顯示）。
- 這一步在 V100 上還沒實機驗過。你同步後面板會自動重啟（沒有任務在跑時），看一下任務區和每台的按鈕是否正常。

## 接下來（等你的報告）
我會改 `yue2_retrain.py`：保留已生成的資料，加入 hk-train-02，6 台共 48 個 worker 平均分配剩下的歌，同時加入前面確認過的防爆記憶體機制。現在面板上「批量推理」那張卡的文字還寫「五台」，等生成邏輯改完一起改。

## 本次更新的文件
- `public/yue2_data_report.py`（新增）
- `public/panelapp/config.py`、`jobs.py`、`fleet.py`、`procs.py`、`progress.py`、`views.py`、`status.py`、`server.py`、`machines.py`
- `public/panelapp/static/panel.js`
- `tests/panel/test_jobs.py`、`tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
