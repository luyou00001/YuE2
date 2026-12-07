**對，輸出路徑就是 `/cache/yue2_retrain`。** 腳本裡寫死的是 `OUT = Path("/cache/yue2_retrain")`（`public/yue2_retrain.py` 第 39 行），診斷日誌也寫著「目錄 /cache/yue2_retrain（存在）」。

## 目錄結構
- `work/<歌曲 id>/`：生成中的暫存資料夾。診斷裡那 8 個「裡面 空」的 work 目錄，就是 8 個 worker 各自正在做的歌，還沒落盤。
- 一首歌做完後，檔案才從 `work/` 搬到 `<種類>/batch_XXXXX/batch_YYYYY/<檔名>`。種類有 `audio`、`prompt`、`abc`、`token`、`latent`、`meta` 六種，例如 `audio/batch_00000/batch_00100/suno_en_002263_0.mp3`。
- `audio/.../<id>.ok`：完成標記。面板的「已完成」就是數這個。
- 其他：`failures.tsv`（失敗記錄）、`shard.txt`、`prompts_<n>.jsonl`、`uploaded.txt`（上傳進度）、`worker_progress/`。

## 跟記憶體問題的關係
`/cache` 是獨立的 3.5 TB 磁碟（`/dev/mapper/vgpaas-kubernetes`），不是記憶體盤，也不是 50 GB 的根目錄。診斷裡的 buff/cache 只有約 3 GB，所以輸出檔案沒有佔記憶體。前面看到的 400 多 GB 記憶體確實是 worker 進程自己佔的。

## 一個小提醒
診斷裡的 `yue2_retrain/shard.txt：沒有` 出現在 hk-train-02。那台不參與 5 萬首生成，所以沒有是正常的。

**本次沒有更新任何文件。**
