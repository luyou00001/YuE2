三件事都改好了，已推送。我沒有啟動任何 V100 任務，等你看完後自己按。

**1. 利用率和顯存條被擋住：已修**

原因是左邊 GPU 區的欄寬不夠。名稱、數字再加上固定 200 像素的條，總寬約 490，而這一欄只有大約 300 到 380，超出的部分被裁掉，所以條看起來比實際短，佔比不對。

改法：左欄至少 400 像素，條的寬度改成跟著剩餘空間走（至少 80 像素），不再固定 200。我在本地用假數據量過：條實際寬 107 像素，利用率 97% 和顯存 93% 的比例都正確，視窗寬 1400 和 1700 都一樣。

**2. 「全部看進度 / 全部看日誌」按鈕：已加**

在「服務器」標題下面。按一下，所有機器一起切換，每台各自的「看進度 / 看日誌」仍然可以單獨按。我測過：全部看進度後 6 台都切到進度，全部看日誌後切回。

**3. /cache 的路徑改成和 OBS 一樣：已改**

新路徑是 `batch_XXXXX/batch_YYYYY/{分類}/檔案`，/cache 和 OBS 都一樣。例如：

- `batch_10000/batch_10200/audio/suno_cn_000123_0.mp3`
- `batch_10000/batch_10200/token/suno_cn_000123_0.semantic.npy`
- `batch_10000/batch_10200/meta/suno_cn_000123_0.result.json`

XXXXX 是這台的 1 萬首區塊（batch_00000 到 batch_40000），YYYYY 是 100 首一個資料夾，分類是 audio、prompt、abc、token、latent、meta。這樣每個資料夾最多約 300 個檔，檢視時不會一次列出太多。

先說明一點：之前的代碼在 /cache 和 OBS 上都是「分類在最前面」，也就是 `audio/batch_XXXXX/batch_YYYYY/檔案`（你那張 OBS 截圖就是這樣）。這次把兩邊都換成分類在最後。

連帶改了：

- 生成、進度計數、上傳、上傳後抽查、面板的進度條、診斷腳本，都改讀新路徑。
- **重跑會刪舊輸出**：按「重跑」（`--fresh`）現在會刪掉 /cache/yue2_retrain 裡所有舊輸出，包括舊的 audio、token 等資料夾、所有 batch_*、work、進度檔、`uploaded.txt`、`failures.tsv`、`shard.txt`、`prompts_*`。只留下 `jsonl.lock`。重跑確認框的提示照舊。
- **OBS 上的舊檔**：OBS 上 12-03 傳的是舊路徑（`audio/`、`token/` 等資料夾）。`python public/yue2_retrain.py --clean-obs` 現在會把這些舊資料夾整個列出來，預設只列不刪；確認後加 `--yes` 才刪。它只動 audio、prompt、abc、token、latent、meta 這六個舊資料夾，新的 batch_XXXXX 和其他東西不碰。那些舊資料夾裡是 12-03 生成的少量歌，你說過要重新生成，所以刪掉不影響。

**驗證**

用假的 OBS 和假的生成檔測了：新路徑正確落盤、機器 1 的歌歸到 batch_10000 底下；上傳後 OBS 上 9 個檔都在對應的 `batch_10000/batch_10200/{分類}/`；`--clean-obs` 乾跑只列、加 `--yes` 才刪舊資料夾並保留新資料夾；`--fresh` 只留下 `jsonl.lock`。進度計數和診斷腳本也用假目錄測過。沒在真 GPU、真 OBS 上跑過。

**要注意的一點**

H200 上的 2000 首資料和它的訓練、抽碼腳本（`h200_retrain.py`、`h200_llm_train.py`、`h200_v9_extract.py`、`h200_listen_pairs.py`）仍是舊路徑，我沒動它們，W1 到 W4 不受影響。但這些腳本現在還讀不了 V100 的新路徑。等 5 萬首傳到 OBS 要在 H200 上訓練時，需要給它們加一個讀新路徑的轉接，到時再做。我已在這些腳本的說明文字裡寫清楚了。

**你要做的**

1. `.\sync_to_linux.ps1`，再 `.\open_panel_tunnel.ps1`。
2. 看一下面板，確認條和新按鈕。
3. 建議先在 34456 上跑一次 `python public/yue2_retrain.py --clean-obs` 看清單，沒問題再加 `--yes`。
4. 手動按「五台批量推理 5 萬首」。五台上如果有 12-03 之前的舊 /cache 內容（你說都被清空了，應該沒有），按「重跑」就會刪掉。

H200 的 W1 到 W4 仍在跑，預計 19:25 左右結束。

**更新的文件**

- public/yue2_retrain.py
- public/v100_panel.py
- public/v100_diag.py
- public/h200_llm_train.py（只改說明文字）
- public/h200_v9_extract.py（只改說明文字）
- public/h200_retrain.py（只改說明文字）
- docs/v100_servers.md
