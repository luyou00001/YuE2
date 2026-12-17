## 先停在這裡

Step 1 和 Step 2 的腳本已經寫好，也用假資料測過。這台開發機沒有 `/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1`，也沒有那五條音頻，所以現在沒有真實數字。請在放著權重和那次推理輸出的 V100 上跑下面兩條，把終端輸出貼回來。看到數字之前，不定 Step 3 聽哪幾個 step，也不定 Step 6 從哪一個 `.pt` 溫啟動。

```
python public/suno12w_adapter_scan.py /cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1
python public/listen_pair_diff.py /cache/yue2_inference_outputs/<這次推理目錄> <這次的 listen 日誌>
```

curve 如果不在這個目錄的 `tb/curve.jsonl`，把路徑放在第二個參數。訓練日誌放在第三個參數。`skip_not_finite` 裡的 `scale=` 只在日誌裡，curve 本身沒有每步的 GradScaler。

## 這 5 點已經進代碼

1. 掃描印的是 `(alpha/rank) * (B @ A)` 的 Frobenius 和 max abs，不是裸的 `B @ A`。`codec_embed` 和 `codec_head` 除了整體 L2、max abs，還有每行 L2 的 p99 和最大值，以及 NaN、Inf。`Adapter.off` 會拆掉 hook。重複 `on` 會先 `off`，測過兩次開關之後 `_forward_hooks` 是空的，q 投影回到原來的模組。
2. `listen_pair_diff.py` 對每一條印獨立碼字數和相鄰幀重複率，再印每兩條 `semantic.npy` 是否逐幀相同，以及音頻的 max abs、RMS、SNR。日誌裡有 `v9 decoder unavailable` 會列出來。
3. 縮放對照還沒跑。`Adapter` 已有 `lora_scale` 和 `codec_scale`，spec 裡寫上才會用，預設都是 1。Step 3 若 5501 或選定的健康點人聲仍亂，再跑這兩條。`one_track` 本來就會存 `semantic.npy`，現在旁邊的 json 也寫了 `unique` 和 `adjacent_repeat`。
4. `public/listen_redecode.py` 是 Track Y。同一串碼用 `merged`、`merge_info.json` 的 `source_model`（l2-merged）、以及 YuE2-3B 各解一次。不加 `--run` 只印計畫，不抽新碼。這次沒跑。
5. 三首寫在 `public/listen_fixed/wsb_000.json`、`wsb_001.json`、`wsb_002.json`。seed 都是 831001，`cot` 是 `full`。`abc` 是 null：面板日誌裡沒有那次 song1 的樂譜，舊的五條是當時現寫的，沒有存檔。面板有「載入固定三首」。之後的對聽會把當次樂譜寫成歌曲目錄裡的 `score.abc`。把舊輸出裡的 `score.abc` 貼進 `wsb_000.json` 的 `abc`，才和舊五條同一份樂譜。

溫啟動用新的 `YUE2_INIT=adapter_step??????.pt`，不要用 `YUE2_RESUME`。它只複製 LoRA 和碼表，Adam 和 GradScaler 新建，step 從 0 開始，所以 500 步暖身會跑到。載入後先算留出集，日誌有 `step0 holdout=` 和 `source_holdout=`，以及 `lr_lora`、`lr_codec`、`warmup`、`epochs`、`total_steps`。起點檔名等 Step 1 的範數出來再填。

面板和訓練預設已改成 codec lr `8e-5`、warmup `500`。rank 仍是 8。權重仍是 fp16。5501 還沒有再合併。

本次更新的文件：

- `public/suno12w_adapter_scan.py`
- `public/listen_pair_diff.py`
- `public/listen_redecode.py`
- `public/listen_fixed/wsb_000.json`
- `public/listen_fixed/wsb_001.json`
- `public/listen_fixed/wsb_002.json`
- `public/h200_listen_pairs.py`
- `public/train_step_listen.py`
- `public/h200_llm_train.py`
- `public/panelapp/jobs.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
- `public/run_yue2_train_web.sh`
- `tests/retrain/test_suno_scan.py`
- `tests/panel/test_status_and_page.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
