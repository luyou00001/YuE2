## 先答 loss：合理，但已經接近這套設定的平台

結論：2.95–2.97 合理，我沒看到任何異常。但它已進入緩降期，接下來幾個 epoch 大概只會再降 0.01–0.03，不要期待掉到 2.8 以下。

證據（`train_v9code_l1`～`l4` 日誌，16:43 讀取，基線 3.8509）：

| 任務 | 目前最新留出 loss | 第 1 / 2 / 3 個 epoch 結束時 |
| --- | --- | --- |
| L1 | 2.9706 | 3.0109 / 2.9856 / 2.9745 |
| L2（rank 32） | 2.9527 | 2.9882 / 2.9636 / 2.9541 |
| L3（16 首一步） | 2.9695 | 3.0196 / 2.9893 / 2.9757 |
| L4（lr 6e-4） | 2.9670 | 2.9990 / 2.9773 / 2.9688 |

- 每個 epoch 的降幅：L1 是 0.025 → 0.011 → 目前約 0.004，明顯在放緩。
- 四組不同設定（rank、batch、lr）落在 2.95–2.98，相差只有 0.02。瓶頸不在這些超參，而在資料和目標本身。
- 訓練 loss（各 epoch 平均）：L1 是 3.09 → 2.96 → 2.90 → 2.85，和留出 loss 的差距從負的變成約 +0.12，每個 epoch 約擴大 0.04。這是輕微記憶化的跡象，但留出 loss 還沒回升。
- 資料量的效果：W2（1865 首、4 epoch、同樣 lr 3e-4）收在 3.0583；現在 9740 首、四個 epoch 還沒到、學習率還沒降完，已經 2.97。資料多了約 5.2 倍，只換到約 -0.09。
- 分桶方向也正常：歌越後面的位置越低（c0_500 約 3.27，c5k_up 約 2.83），符合有上下文的語言模型；歌尾 `end` 約 1.4–1.6，每次評估上下抖動，這項只有 100 首裡的少量樣本。
- 學習率還在 1.7e-4，退火完成通常還有一點額外下降，所以我估計最終在 2.93–2.96，L2 最低。

三點限制：
- 沒有「理論下限」可比。之前算過的 3.0024 是自採樣碼的下限，這次目標是 v9 重新編碼的碼，不能套用。所以我只能說「合理且收斂中」，不能說「已經到底」。
- 100 首留出、單一種子，組間 0.01–0.02 的差別不要當真。
- loss 低不等於聲音好。目前對聽還沒有針對 L 系列做，之前的聽音腳本讀不了訓練了碼嵌入行的權重（記錄裡說的，我沒重新驗證）。

## 2025–2026 年相關論文（按與我們匹配度排序）

我讀到的程度不同：Muse、離散音頻縮放論文和 YuE2 論文我讀了正文相關段落；LeVo 系列、DiffRhythm+、MuSeC 只讀了摘要；社群 LoRA 配方只看到搜尋摘要。下面標出每條的把握。

1. **最匹配：[Muse](https://arxiv.org/abs/2601.03973)（復旦，ACL Findings 2026）**
   - 做法和我們最像：用 SunoV5 生成 116,489 首歌（7,771 小時），用開源 MuCodec 編碼成 16,384 類碼，單階段微調 Qwen3-0.6B。
   - 配方：全參數、lr 5e-4、每步 8 首、7 個 epoch、按留出 loss 選檢查點、256 首留出、最長 15,000 token、8 張 H200 每個 epoch 150 分鐘。
   - 他們的附錄 E.1：同樣規模下，合成資料訓練的模型在對齊和音質上明顯優於真實資料；他們還引用 SongBloom 有類似結果。
   - 他們自己承認的限制：會繼承生成器的偏差，風格同質化。我們的生成器就是被訓練的同一個模型，這個風險更大。
   - 他們用 MuQ-MuLan 檢查風格標註，約 13% 的歌相似度低於 0.25，之後用音頻語言模型重標。
   - YuE2 論文附錄 C 也寫了：YuE2 主要用 CC0 音樂和合成資料（Tokenwave.AI 授權）訓練，所以「用合成歌訓練」本身有官方先例。

2. **合成資料與自我消費（我們最大的風險）**
   - [A Theoretical Perspective: How to Prevent Model Collapse in Self-consuming Training Loops](https://arxiv.org/abs/2502.18865)：只要混入固定比例的真實資料，訓練就能收斂。
   - [On the Dangers of Bootstrapping Generation for Continual Learning](https://arxiv.org/abs/2512.11867)、[Self-Verification Provably Prevents Model Collapse](https://proceedings.neurips.cc/paper_files/paper/2025/file/3380e8116452e0efbf36f35d95e88c94-Paper-Conference.pdf)（NeurIPS 2025）、[Latent Space Filtering](https://arxiv.org/abs/2511.12742)（過濾掉不真實的合成樣本）。
   - 音樂專門的一篇是 IEEE ICCE-Taiwan 2025 的 "Stabilizing Self-consuming Training Loop on Music Generation Based on Music Embeddings"，我只看到標題，沒有找到全文。

3. **資料量該怎麼擴：[Scaling Open Discrete Audio Foundation Models](https://arxiv.org/abs/2602.16687)（2026）**
   - 64 個模型的 IsoFLOP 研究：最優資料量隨算力增長得比模型大小快（約 C^0.579 對 C^0.367）。
   - 驗證 NLL 與下游表現相關性強，但他們量的是語音和文字任務，不是音樂，不能直接當作音樂的結論。
   - 配上原版 [YuE](https://arxiv.org/abs/2503.08638)（0.5B/2B/7B 的縮放實驗）和 [LeVo 2](https://arxiv.org/abs/2606.30642)（資料量變少時可控性掉最多）一起看，支持「擴資料比再加 epoch 更值得」。

4. **訓練後對齊與品質篩選**
   - [LeVo](https://proceedings.neurips.cc/paper_files/paper/2025/file/944f0b5d4f224f8d2a30e65082b51b76-Paper-Conference.pdf)（NeurIPS 2025）：DPO，偏好對用 ASR 音素錯誤差（超過 40）、MuQ-MuLan 相似度、音樂性三種來構造，再把各偏好模型的權重做插值。
   - [LeVo 2](https://arxiv.org/abs/2606.30642)：預訓練時給資料分「音樂性等級」條件，後面接離線和半在線 DPO。[DiffRhythm+](https://arxiv.org/abs/2507.12890)：擴散模型上的 DPO。
   - [SongEval](https://arxiv.org/abs/2505.10793)：開源的歌曲美學打分器（連貫性、可記憶性、人聲換氣和斷句、結構清晰度、整體音樂性），可以直接給整首歌打分。

5. **LoRA 重訓時防遺忘**
   - 社群的 YuE2 LoRA 配方（ComfyUI-FL-YuE2 的 TRAINING.md，我只看到搜尋摘要，抓全文是空的）：rank 32、lr 1e-4 固定、KL(基模‖LoRA) 權重 0.2、50% 分數丟棄、AR 和 NAR 一起訓。
   - [Mask the Target](https://arxiv.org/abs/2605.29498)（2026）：只在非目標詞上做 KL，不和交叉熵打架。

6. 背景：[MuSeC](https://arxiv.org/abs/2609.21240)（2026）講「對語言模型友好、低熵」的音樂 tokenizer，可以解釋為什麼我們的 v9 碼基線 loss（3.85）這麼高。我沒有確認它有沒有釋出權重。

## 我覺得有機會用上的（我還沒動，等你定）

按成本從低到高：
1. **給 5 萬首生成結果打分、篩選**：用 SongEval 美學分、MuQ-MuLan 風格相似度、ASR 音素錯誤率（LeVo 的做法）。不改訓練代碼，只加篩選。現在已經排除了 160 首低一致性的，這是同方向的更系統版本。
2. **混入真實資料**：V100 已經算完 12 萬首 Suno 的 v9 碼，拿來和生成的歌按比例混合，是對抗自我消費的標準做法。要先確認這些真實歌的授權能不能用在訓練，這是你的判斷。
3. **KL 約束的對照實驗**：在 L2 設定上加 KL(基模‖LoRA)，看 lyrics 對齊和結構有沒有保住。但現在的留出 loss 量不到「遺忘」，需要加音素錯誤率或聽音來量。
4. **對聽驗證**：L 系列跑完後，先挑 L2 做基模對 LoRA 的對聽，這是回答「loss 低是否更好聽」唯一的方法。

等 L1–L4 跑完（面板 ETA 約 23:20）再判斷比較穩，我不會自己啟動任何新訓練。要我先做哪一項，告訴我。

## 本次更新的文件
本次沒有更新任何文件。
