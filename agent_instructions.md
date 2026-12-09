這次短試是跑完的，不是訓練失敗。自檢損失兩邊都是 3.29215，梯度檢查點開和關一致。載入峰值 20.6GB，訓練峰值 11.4GB。2 步做完，留出 4.1284 到 4.1276。權重在 `/cache/yue2_ckpts/llm-suno12w/smoke/gpu0`。這是 2 首歌的短跑。

中間的 `NoSuchKey` 是兩首沒有 ABC 的歌：`suno_en_021693_1`、`suno_en_025038_1`，都在清單中段 `batch_90000`。程式跳過了它們（`skip_song`），然後把剩下的步跑完。moxing 在跳過之前先把 404 印成 ERROR。現在改成先問檔在不在，不在就不去下載，日誌裡不會再刷那一段。

任務區拆成兩塊：上面「批量推理」帶著收集 id；下面「Suno 訓練」單獨一塊。進度條下面會畫兩條線，綠的是訓練 loss，橙的是留出 loss，資料和 TensorBoard 寫的是同一組數。這次已經結束的短試沒有留下曲線檔，下一輪開始後才畫得出來。

本次更新的文件：
- `public/suno12w_train_data.py`
- `public/h200_llm_train.py`
- `public/panelapp/progress.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/test_train_button.py`
