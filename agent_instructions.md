已改回「分類在前」，/cache、OBS、H200 三邊一致，已推送。我沒有啟動任何 V100 任務，等你重跑。

**現在的路徑**

`{分類}/batch_XXXXX/batch_YYYYY/檔案`，分類是 audio、prompt、abc、token、latent、meta。例如：

- `audio/batch_10000/batch_10200/suno_cn_000123_0.mp3`
- `token/batch_10000/batch_10200/suno_cn_000123_0.semantic.npy`
- `meta/batch_10000/batch_10200/suno_cn_000123_0.result.json`

XXXXX 是這台的 1 萬首區塊，YYYYY 是 100 首一個資料夾。我對照過 H200 的 `h200_retrain.py`：9 個檔的分類和檔名都和 V100 這邊一樣。

**改了什麼**

- `yue2_retrain.py`：/cache 路徑、上傳到 OBS 的路徑、進度計數、上傳後抽查都改回分類在前。
- `v100_panel.py`：進度計數改回讀 `audio/batch_*/batch_*`，任務說明裡的路徑寫法也更新了。
- `v100_diag.py`、`h200_llm_train.py`、`h200_v9_extract.py`、`h200_retrain.py`：還原成上一版之前的內容。H200 這幾個腳本的說明「V100 的樹可以直接讀」重新成立。
- **保留的**：GPU 條修復、「全部看進度 / 全部看日誌」按鈕、按「重跑」刪光舊輸出，這三項沒動。重跑會刪 `/cache/yue2_retrain` 裡所有舊輸出（audio 等分類資料夾、work、進度檔、`uploaded.txt`、`failures.tsv`、`shard.txt`、`prompts_*`），也會順手刪掉上一版留下的頂層 `batch_*`（如果有的話）。
- `--clean-obs` 改回原樣：只列出 OBS 上直接放在 `yue2_retrain/<分類>/` 底下的零散檔案，預設只列不刪，加 `--yes` 才刪，batch 資料夾不碰。

**驗證**

用假的 OBS 和假的生成檔重測：9 個檔落在 `{分類}/batch_10000/batch_10200/`，上傳後 OBS 上同一路徑，`--clean-obs` 乾跑只列、`--yes` 只刪零散檔，`--fresh` 之後只剩 `jsonl.lock`。進度計數和診斷腳本也用假目錄測過。沒在真 GPU、真 OBS 上跑過。

**要注意的一點**

上一版（`92feaac`）的 `--clean-obs --yes` 會把 OBS 上整個 audio、token 等舊分類資料夾刪掉。如果你已經跑過那一版的 `--yes`，OBS 上 12-03 的少量舊歌就沒了。你說過要重新生成，所以不影響。如果沒跑過，現在的版本只會刪零散檔。

**你要做的**

1. `.\sync_to_linux.ps1`，再 `.\open_panel_tunnel.ps1`，五台才會換上改回來的代碼。
2. 手動按「五台批量推理 5 萬首」。
3. 啟動後看一台的 /cache，確認是 `audio/batch_XXXXX/batch_YYYYY/` 的形式。

H200 的 W1 到 W4 預計 19:25 左右結束，結束後我一次給結論。

**更新的文件**

- public/yue2_retrain.py
- public/v100_panel.py
- public/v100_diag.py
- public/h200_llm_train.py（還原成上一版之前的說明文字）
- public/h200_v9_extract.py（同上）
- public/h200_retrain.py（同上）
- docs/v100_servers.md
