## 對聽頁歌詞

每首歌的 id 在左邊，寬度和下面每條軌的標題一樣。右邊是歌詞，換行符會分成一行一行，框子最高約八行，超出可以上下捲。

已經生成的那次，如果輸出目錄裡有 `spec.json`，會從那裡把歌詞補上，不用重跑。新的推理會把歌詞寫進 `manifest.json`。

公司電腦先 pull，再跑同步，然後重整對聽頁。

本次更新的文件：

- `public/panelapp/listen.py`
- `public/train_step_listen.py`
- `tests/panel/test_listen.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
