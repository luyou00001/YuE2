標題欄 8 個步驟改成不同底色，左邊加了「同步：」，重整後就能分清。

調適用的 1 萬首仍用同一份 jsonl 格式，檔名也還是 `suno_12w.jsonl`。不要改欄位。`batch_00000` 就是原檔第 0 到 9999 行，一行一個 track。訓練用行號去 OBS 找 ABC 和 v9，所以只能留這前 10000 行，順序不能打亂，也不能拿完整的 116122 行去配這個小目錄，否則後面的行會去找 `batch_10000`，這個資料夾裡沒有。

這次 LM 訓練不讀 mp3。`/cache/suno_12w_picked` 裡的音頻不會被讀到。網頁的 `train_data` 掛一個只含這份 1 萬行 jsonl 的小目錄就好，複製就不會再把整棵音頻樹拖下來。

本次更新的文件：
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
