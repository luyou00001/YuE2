## 更正

5501 人聲亂，先當成合併方式把 AR 增量留在 NAR 也要讀的底座上。上次把這件事寫成加重因素，主因寫成抽碼散了，這個輕重不對。上次也沒有搜生成日誌，沒有算兩條音頻的差值，所以不能把「v9 已經掛上」當成查過的結論。

三個語言模型的時長不同，這部分仍然成立：YuE2-3B 是 202 秒，l2-merged 是 120 秒，5501 是 185 秒。檔案沒有互相指錯。錯在 `merged-step005501` 被當成整顆基模，NAR 和 AR 讀同一份被改過的權重。

## 代碼裡現在實際怎麼走

`.pt` 這條已經會卸。`public/h200_listen_pairs.py` 的 `Adapter` 只包 AR 的 q、k、v、o，碼表增量是 `embed_tokens` 和 `lm_head` 上的 hook。`public/train_step_listen.py` 的 `one_track` 在 `generate_semantic` 前後 `on` / `off`，然後才 `synthesize`。所以選「基模 = llm-v9code-l2-merged，權重 = adapter_step005501.pt，decoder = v9」時，NAR 看到的是乾淨的 l2 底座。這就是 Track X，現有面板可以跑，不必先改代碼。

合併這條卸不掉。`public/suno12w_merge_adapter.py` 把 LoRA 加進每一層 `self_attn`，再把 32768 行碼表增量加進 `embed_tokens` 和 `lm_head`，存成新目錄。面板把這個目錄當成 `kind=base`。`Nar.use` 只換 NAR 的注意力、MLP、`vae2llm`、`llm2vae`，不還原碼表。NAR 建 cache 時仍走被改過的 AR 層和碼表。

碼表學習率現在的預設是 `5e-4`：`public/h200_llm_train.py` 的 `YUE2_LR_CODEC`，面板 `train-lr-codec` 的預設值也是 `0.0005`。L1–L4 的 `train_config.json` 是 `0.00016667`。暖身預設是 20 步。梯度非有限時，連續 8 步才停。5501 和 5515 的 loss 都是 3.3664，只能說明這段 loss 沒有下降。5501 這份檔本身有沒有溢出，要看當時的 `gnorm` 和 `skip_not_finite`，不能只靠「還差 14 步」斷定。

## 先做的三步，這次不改代碼

1. 只讀比較，在產生這五條的那台 V100 上跑。輸出在 `/cache/yue2_inference_outputs/<這次目錄>/`。同一首歌比較每對軌的 `semantic.npy` 是否逐幀相同、獨立碼數、相鄰重複率。音頻算 `max abs diff`、`RMS diff`、`SNR`。生成日誌搜 `v9 decoder unavailable`。差值接近 0，才是 v9 沒掛上。這台開發機沒有那五個 mp3，所以這步不在這裡算。

2. Track X 和較早的 step：不寫新抽碼。基模選 `llm-v9code-l2-merged`，權重選 `adapter_step005501.pt`，decoder 選 v9。若目錄裡有 `adapter_step003501.pt` 或 `adapter_step004001.pt`，用同樣方式再聽一條。人聲恢復，就是焊進底座把 NAR 弄壞。人聲仍亂，才是 5501 抽出的碼本身壞了。

3. Track Y 要新寫，這次先不動。讀 l2 那條已經存好的 `semantic.npy`，載入 `merged-step005501`，不跑 `generate_semantic`，只跑 `synthesize` 和 `decode`。同一串碼再用 `merge_info.json` 裡的 `source_model` 解一次。Y 變亂而乾淨底座正常，就是這份合併權重足以毀掉本來能唱的碼。

## 交叉結果出來之後才改的預設

對聽和部署不再把 `merged-step*` 當 NAR 的底座。選到帶 `merge_info.json` 的目錄時，載入裡面的 `source_model`，只在抽碼時套對應的 `.pt`，進 NAR 前卸掉。`suno12w_merge_adapter.py` 先留著，不刪。

下一次從 L2 續訓 12 萬首，碼表學習率改成 `8e-5`，暖身改成 500 步。短試仍可手動填回 20。面板預設和 `YUE2_LR_CODEC` 的預設一起改，避免再落到 `5e-4`。

權重繼續 fp16，損失和 Adam 狀態 fp32，GradScaler 保留。同一份訓練腳本要在 V100 上跑，V100 不能用 bfloat16，所以不把 dtype 改成 bf16。NaN 繼續靠現有的跳步和連續 8 步停止，再加上較低的碼表學習率。

5501 這份先不要再合併、再拿去當基模評估。交叉實驗用 `.pt` 就夠。

本次沒有更新任何文件。
