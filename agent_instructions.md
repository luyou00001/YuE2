6 首、24 個 mp3 已打包，110MB。H200 面板重整後，打開 `/suno-check`，頁面上有「下載這 6 首」。檔案在 `/public/sun/yue2_suno_check.zip`。`unzip -t` 已通過。

## 12 萬首夠不夠在 H200 上跑通並預訓練

`/public/sun/suno_12w/suno_12w.jsonl` 實際是 **116,122 條音軌、58,720 個 song_id**。幾乎每首歌都有 track 0 和 track 1。風格詞都有，歌詞短於 20 字的只有 13 條。整份 `suno_12w` 目錄連音頻一共 561GB，音頻在本機。

以現在這套訓練（開頭要有風格、歌詞和樂譜，目標是 v9 碼）來看，差兩樣，所以現在不能直接開 11.6 萬首：

- v9 碼：本機只有約 1995 首，在 `/public/sun/yue2_llm_valid`，同時有樂譜。其餘的碼是當初抽完就上傳到 OBS（`s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_sem`），本機沒有留下。
- 樂譜 ABC：同樣只有這約 1995 首。沒有樂譜就不能接成現在訓練用的那種開頭。

所以第一步可以先用這 1995 首把 H200 上的預訓練迴圈跑通。11.6 萬首要等 v9 碼拉回本機或就地重抽，並且決定樂譜怎麼辦。latent 是以後訓 NAR 才要的，不擋語言模型這一步。

## L2（step 4872）怎麼合併

用 `adapter_best.pt`。它的 step 就是 4872，留出集 2.9525，不是第 8 輪那份（第 8 輪是 2.968）。rank 32、alpha 64，所以係數是 64/32 = 2。模型和詞表沒有綁在一起，嵌入和輸出要各加一次。28 層，每層 q、k、v、o。

在一份拷貝上做，不改 `/public/sun/yue2_files/YuE2-3B`：

1. 用 fp16 載入原版 YuE2-3B。
2. 每一層的 q、k、v、o：權重加上 `2 * B @ A`。A 是 32×2048，B 是 2048×32，加法在 fp32 裡做，再存回 fp16。這和現在掛鉤的算法相同：輸出加上 `(x @ A轉置 @ B轉置) * 2`。
3. 嵌入矩陣從第 151853 行起的 32768 行，加上 `codec_embed`。輸出矩陣的同樣 32768 行，加上 `codec_head`。不加到歌曲結束那個符號上。
4. 存到新目錄，例如 `/public/sun/yue2_ckpts/llm-v9code-l2-merged`，並把原模型的 tokenizer 等旁檔一起拷過去，這樣可以單獨 `from_pretrained`。
5. 檢查：同一首留出歌，合併後的 loss 要和現在掛鉤的 L2 一致；再用聽音頁的同一提示和種子生成，語意碼要和掛鉤版一致。

你確認之後我才做合併，也不會開 11.6 萬首訓練。確認時請一併說樂譜：繼續用 ABC，還是這次預訓練只吃風格和歌詞。

本次更新的文件：
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `tests/panel/test_http.py`
