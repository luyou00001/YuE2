---
name: yue2-v100-panel
description: >-
  Updates the YuE2 V100 status panel in public/v100_panel.py and the panel JSON
  files. Use when changing the panel layout, task buttons, listen players,
  markdown replies, git sync view, job start/stop/rerun, or any V100 web UI.
---

# YuE2 V100 面板

改 `public/v100_panel.py`、`public/panel_state.json`、`public/panel_flow.json`、`public/panel_questions.json` 或面板上的任務按鈕時，先照這份做。頁面是伺服器直接吐出的 HTML，輪詢 `/api/status` 只更新活動區塊，不要因為 git HEAD 變了就 `location.reload()`。

## 版面

- 頂端標題固定成一行，修訂號放在標題旁邊。
- 右側任務和 GPU 各佔視窗的一半，各自在內部捲動。任務列表一開始捲到最底。
- 主欄底部不要突然多出一大塊空白。任務和 GPU 底部的空隙對齊。
- Git 同步：左邊是同步步驟，右邊是代碼樹，兩半等高。樹太高就在樹的裡面捲動。資料夾名稱以 `/` 結尾。本次變更用彩色 A/M/D/R 小標，放在「本次變更：」後面，過長省略。
- 本輪回答用 Markdown 畫出來，包含標題、`**粗體**`、行內程式碼、程式碼區塊、無序和有序清單、引用、連結，以及表格。表格要有框線，太寬時在回答區裡橫向捲動。
- 日誌和回答的時間用同一種選單，加上一則、下一則。複製後的「已複製 N 字」跟複製按鈕同一行。
- 日誌區塊預設收起。展開後只顯示最後 200 行，瀏覽器也會再砍一次。至少隔 5 秒才再向伺服器要日誌。收起時不要下載日誌。
- 對聽播放器上下排列。預設波形，可切換頻譜。可等寬或按長度。不要另做一條音頻條。播放、暫停、從頭播放在圖的左邊。點圖的任何位置或拖動都能跳轉。時間是 `02:23.1/03:21.3`。大小用 MB。路徑和標題同一行。圖還沒好時顯示「載入中」。
- 對聽區預設收起。已完成的對聽不要自動展開。

## 任務

- 可執行的任務都要有「執行」和「重跑」。正在跑的任務要有「殺死進程」和「重跑」。任務欄上方在有任務時也放這兩個按鈕。
- 一次只跑一個任務。殺死進程要殺掉整個行程群組，包含它拉起的子行程。重跑是先殺再啟動同一個任務。
- 已完成的任務卡收起。新任務一開始，把已完成的任務卡和對聽區收起。
- 正在跑的細節只在「目前進度」放一行，不要把整份日誌塞進任務卡，也不要在任務角標寫「正在跑」。
- Git 更新時彈出視窗，帶「重整畫面」。任務結束時彈出視窗，帶「複製目前日誌」。兩個視窗都要蓋住畫面並置中。完成視窗的標題用任務名稱。
- 有任務在跑時，不要因為 git 更新而重啟面板。不要叫使用者在任務進行中對面板按 Ctrl+C。

## 程式

- 面板綁 `127.0.0.1:8765`。日誌在 `/cache/yue2_panel/logs`。
- Python 三引號裡的 JavaScript 字串不要寫出真正的換行。需要換行時在原始碼裡寫 `\\n`。
- `show_listen` 和 `show_questions` 為 false 時不要畫出對聽和選擇題。
- 批量轉譜是 8 張 GPU、每張 4 個行程，共 32 個。失敗寫入 `failures.tsv` 並繼續。每寫完一首 ABC 就上傳到 `s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_abc`，然後刪掉 `/cache` 裡的那個 mp3。OBS 上的原曲不要刪。
