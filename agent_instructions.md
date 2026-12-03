# 重跑會清掉舊目錄，輸出改成兩層 batch

請先同步 `agent-auto-draft`，再在五台上按「重跑」。重跑會先刪掉該台的舊輸出，包括以前平鋪的 `songs/`、`done/`，以及這台負責的 `batch_xxxxx`。這樣面板不會把舊檔再數一次。按「執行」不會刪，只會接著已有的 `.ok` 繼續。

目錄和 `suno_12w` 一樣，兩層都帶底線：

- `batch_00000/batch_00000`
- `batch_00000/batch_00100`
- `batch_10000/batch_10000`
- `batch_10000/batch_10100`

音頻、prompt、abc、token、latent、meta 仍分開，每種下面再用這兩層。每 100 首一個子目錄。

五台按清單順序各負責 1 萬首：

| 端口 | 目錄 |
| --- | --- |
| 34178 | batch_00000 |
| 39404 | batch_10000 |
| 38337 | batch_20000 |
| 33496 | batch_30000 |
| 31134 | batch_40000 |

34456 不參與。我沒有啟動任務。

更新的文件：

- `/home/sun/work/YuE2/public/yue2_retrain.py`
- `/home/sun/work/YuE2/public/v100_panel.py`
