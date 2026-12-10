a、b、c 的對照頁在 H200 面板的 `/abc`，H200 區塊裡也有連結。每首歌三條：

- a：開源 YuE2 出碼，再用 YuE2 自己的 decoder。
- b：和 a 同一串碼，改用開源 v9 decoder。
- c：1 萬首自蒸餾的 L2 另出一串碼，再用同一個 v9 decoder。

prompt 從 `/public/sun/yue2_llm_valid` 裡挑，並且不在那 1 萬首重訓樹裡。這批驗證資料幾乎都是中文，沒有可用的英文，所以這次是兩首：`suno_cn_001106_0`、`suno_cn_004887_0`。

正在 GPU 7 上生成。一首要先出開源碼再出 L2 碼，完成前頁面上會顯示還沒生成。面板已經重開過，連結看得到。

本次更新的文件：
- `public/h200_abc_listen.py`
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `public/panelapp/h200.py`
- `tests/retrain/test_abc_pick.py`
