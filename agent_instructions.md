# 這次轉譜不用停

日誌裡的失敗是 SheetSage 自己拒收的譜，例如小節拍號不連續，或音程短於網格。正在跑的程式已經接住這些錯誤：那一首不寫 `.abc`，暫存 mp3 會刪掉，其他 GPU 繼續轉。所以沒有殺掉這 8 個行程。這台 Mac 也連不上 `10.155.175.163`，停不了伺服器上的程序。

目前這次行程只把失敗印在日誌裡，還沒有單獨的清單，結束時也不會上傳。已經補上的是下一次執行才會用到的行為：

- 失敗寫進 `/cache/yue2_outputs/suno12w_abc/failures.tsv`，一行一首，含原因
- 已經有 `.abc` 的歌直接跳過
- 沒有 `.abc` 的失敗項會再轉一次
- 8 張卡都結束後，一次把目錄上傳到 `s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_abc`

等日誌出現 `sheetsage_12w_done` 之後，再按一次「8 卡批量轉譜」。那一次只補失敗的歌，然後上傳。上傳完成時日誌會有 `upload_done`。

本次更新的文件：`public/suno12w_sheetsage.py`、`public/v100_panel.py`、`public/panel_flow.json`、`public/panel_state.json`
