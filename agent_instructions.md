# 現在聽這兩份，轉譜可以掛上再走

要聽的是 `suno_cn_013117` track 0 的原曲和 v9 往返。打開對聽區裡的「013117 原曲」和「013117 v9 往返」，比旋律、段落、伴奏、人聲。檔案在：

- `/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/source.mp3`
- `/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/audio.mp3`

這次聽感決定以後能不能拿 v9 的碼當訓練標籤。轉譜不靠這個結果，這一首和先前 8 首的 SheetSage 已經跑通，所以批量可以先掛著。

同步完成、畫面重整後，在任務欄按「8 卡批量轉譜」的執行。面板程序留著就可以下班。任務跑著的時候不要把面板關掉。

8 張 GPU 各跑一個行程，模型只載入一次。每首從 OBS 拉一個 mp3，寫出 ABC，然後刪掉 `/cache` 裡的那個 mp3。OBS 上的原檔不動。目錄和 mp3 同一層，只是副檔名改成 `.abc`：

`/cache/yue2_outputs/suno12w_abc/suno_wav/batch_XXXXX/batch_YYYYY/{song_id}_{track}.abc`

已經有的 `.abc` 會跳過，中斷後再按執行會接著做。全部跑完時日誌會出現 `sheetsage_12w_done`。

本輪回答現在會把 Markdown 表格畫成表格，也會顯示編號清單、引用和連結。重整後，以前帶表格的回答也能這樣看。

本次更新的文件：`public/suno12w_sheetsage.py`、`public/v100_panel.py`、`public/panel_flow.json`、`public/panel_state.json`
