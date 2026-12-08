Suno 驗證正在跑，用的是 GPU 6 和 7。

本機能用、而且不在 L1–L4 訓練裡的 Suno 原曲有 339 首，全是中文。英文原曲都已經在那 1 萬首 YuE2 訓練裡，這次沒有放進來。

loss 只算語意碼，不含歌曲結束符號。原版基模在這 339 首上是 5.276。同一批碼上，YuE2 自己生成音頻的留出集是 3.851，所以 Suno 原曲的碼比基模更不熟。L2 還在算。

聽音 6 首，頁面是 H200 面板的 `/suno-check`。每首四軌：Suno 原曲、Suno 的 v9 還原、原版基模、L2。後兩軌用同一份樂譜和種子，v9 NAR 解碼。音頻還在生成，重整頁面會陸續出現。

L2 的 loss 和聽音完成後我再寫結論。

本次更新的文件：
- `public/h200_suno_check.py`（新）
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `public/panelapp/review.py`
- `tests/panel/test_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
