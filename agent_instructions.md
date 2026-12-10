64 卡這次接上了。`world=64`，留出 320 首分成每張卡 5 首。模型也載入成功了。然後每一首都被跳過，`skipped=320 of 320`，行程就退出。跳過的原因是 OBS 上的 ABC 或 v9 沒讀到，不是 loss 算崩。

日誌第一行 `cp: cannot create regular file '/home/ma-user/modelarts/lib/'` 出現在我們的 banner 之前。`lib` 現在不是目錄，平台沒把配套的函式庫放進去。後面「8 個節點 Torch 和 Cuda 版本不匹配」是平台看到節點非零退出後給的標籤。請在 worker 上看 `ls -ld /home/ma-user/modelarts/lib`。若它是一個檔案，刪掉，讓平台自己建成目錄。這一行不是訓練腳本印的。

切 1 萬行：

```bash
python public/suno12w_pick_jsonl.py \
  --src /cache/suno_12w/suno_12w.jsonl \
  --dst /cache/suno_12w_picked/suno_12w.jsonl
```

只保留原檔前 10000 行，欄位和順序都不改。網頁的 `train_data` 改掛這個小目錄。

對聽頁有「批量下載全部 mp3」，會把畫面上已生成的音訊打成一個 zip。拉代碼並重開面板後才出現。

本次更新的文件：
- `public/suno12w_pick_jsonl.py`
- `public/panelapp/listen.py`
- `public/panelapp/server.py`
- `tests/retrain/test_pick_jsonl.py`
- `tests/panel/test_listen_pack.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
