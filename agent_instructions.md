# 這三張卡死在讀 jsonl，模型還沒載入

`public/log.txt` 裡只有這一條：

`UnicodeDecodeError: 'utf-8' codec can't decode byte 0x83 in position 0`

八個行程同時讀 `suno_12w.jsonl`。檔案還在寫的時候，34178 的 GPU 6、7 和 31134 的 GPU 6 讀到了半成品，第一個位元組是二進位 `0x83`，不是 `{`。UTF-8 解不開，行程就退出了。所以這三張卡沒有開始生成。

已經改成先由主行程獨佔把 jsonl 讀完，確認開頭是 `{`，寫出這台的 1 萬首清單，子行程只讀那份清單。壞掉的半成品會刪掉再從 OBS 複製一次。

請先同步 `agent-auto-draft` 再重啟這五台。用舊代碼重啟會再撞上同一個錯誤。

更新的文件：

- `/home/sun/work/YuE2/public/yue2_retrain.py`
