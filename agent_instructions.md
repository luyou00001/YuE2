正在用本機的 Suno 原曲做驗證，GPU 6 和 7。這批歌不在 L1–L4 的訓練裡。

- loss：339 首中文 Suno 的 v9 碼，比原版基模和 L2。英文原曲都已經在那 1 萬首 YuE2 訓練裡，所以這次沒有放進來。
- 聽音：6 首。每首四軌：Suno 原曲、Suno 的 v9 還原、原版基模新生成、L2 新生成。後兩軌用同一份樂譜和種子，v9 NAR 解碼。
- 頁面是 H200 面板的 `/suno-check`。音頻還在生成，好了再重整。

數字出來之後我會寫在這一頁的開頭。

本次更新的文件：
- `public/h200_suno_check.py`（新）
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `public/panelapp/review.py`
- `tests/panel/test_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
