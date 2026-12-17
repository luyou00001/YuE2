## 確認後的方案

這份可以照做。補上的三點都收進來。這次仍然不改代碼。你回一句確認之後，再按下面的順序改。

權重目錄按 `/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1`。11 個檔是 `adapter_step000501.pt` 到 `adapter_step005501.pt`，每 500 步一個。

## 三個補上的決定

NAR 的長期底座是開源 YuE2-3B，再加上 `nar_lora_joint_v9`。`l2-merged` 只在這次對照裡當 NAR 底座，用來隔離 5501 多出來的增量。5501 的 `.pt` 是相對 l2-merged 存的，對照時 AR 抽碼仍要載在 l2-merged 上，進 NAR 前卸掉。長期不能每合併一輪就把 AR 增量留在 NAR 讀的那份權重裡。

診斷加上兩樣。`tb/curve.jsonl` 讀 step 4000 到 5515 的 `train/loss`、`train/grad_norm`、`train/lr`，以及每個 `.pt` 裡的留出 loss。GradScaler 的 scale 現在沒有每步寫進 curve，只在訓練日誌的 `skip_not_finite` 那一行有 `scale=`。腳本會去掃那份日誌，沒有的步就標成沒有記錄。`Adapter.off` 之後，用小模型做 `allclose`：q、k、v、o 回到原權重，`embed_tokens` 和 `lm_head` 的 hook 移除後前向和原模組一致。這個測試不需要 3B，也不需要 GPU。

下一輪續訓維持 rank 8、fp16、GradScaler。碼表學習率 `8e-5`，暖身 500 步。不加 `--dtype bf16`。同一份訓練腳本要在 V100 上跑，權重固定 fp16。容量要不要加大，等這輪人聲穩了再另開：更高 rank，或最後 8 層全參數、層學習率 `2e-5`。不和降碼表學習率放在同一次。

## 固定測試歌

`public/log.txt` 不拿來當執行時輸入，那個檔是面板日誌。三首歌寫進倉庫的 `public/listen_fixed/`，檔名 `wsb_000.json`、`wsb_001.json`、`wsb_002.json`。每首用日誌裡的 `tags`、`lyrics`、`seed`。三首 seed 都是 831001。id 用 `wsb_000`、`wsb_001`、`wsb_002`。

對聽先只跑 `wsb_000`（搞怪、男聲、國語，就是這次 song1）。三分法聽完、選出健康 step 之後，再把三首一起跑，作為固定回歸。

## 執行順序

1. 在 V100 上只讀掃 11 個 `.pt`。每個印 LoRA 的 `B @ A` 的 Frobenius 和 max abs，`codec_embed`、`codec_head` 的 L2、max abs、有沒有 NaN 或 Inf，以及檔裡的留出 loss。同時讀 curve 和訓練日誌裡 4000 到 5515 的 gnorm、lr、skip 行上的 scale。不開 GPU。

2. 只讀比較已經生成的五條。同一首歌的 `semantic.npy` 是否逐幀相同，音頻的 max abs diff、RMS diff、SNR。日誌搜 `v9 decoder unavailable`。音頻在產生它們的那台機器上，不在這台開發機。

3. Track X，現有面板，不寫新抽碼。基模 `llm-v9code-l2-merged`，decoder `v9`，`.pt` 只選 `000501`、`002501`、`004001`、`005001`、`005501`。歌只用 `wsb_000`。人聲在 5501 恢復，就是焊進底座污染了 NAR。5501 仍亂、較早的 step 正常，就從那個健康 step 續訓。501 就開始差，而且只關碼表增量就恢復，才加縮放對照。

4. 縮放對照等第 3 步的 5501 仍然亂再寫。`Adapter` 加兩個係數，一條是 LoRA 1、碼表 0，一條是 LoRA 0、碼表 1。仍用 `wsb_000` 和同一個 `.pt`。

5. Track Y 最後才寫。讀一條已經正常的 `semantic.npy`，用 `merged-step005501` 只做 `synthesize` 和 `decode`，同一串碼再用 YuE2-3B 解一次。用來確認合併目錄本身會不會把好碼解壞。

6. 續訓不用現在的 `YUE2_RESUME`。那個開關會把步數跳到 checkpoint 的 step，學習率已經過了暖身。新的初始化只複製 LoRA 和碼表增量，Adam 和 GradScaler 重新建，step 從 0 開始，暖身 500 步才會跑到。輸出目錄用新的，不寫回 `20261210_v4_copy_1`。現有 resume 本來就不讀 Adam，這點不用再改。

健康 step 以第 1 步的範數和第 3 步的聽感一起定。5501 先不再合併。

請回確認。確認後才改代碼。

本次沒有更新任何文件。
