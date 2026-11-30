# 官方語義碼沒公開，卡住訓練的哪一段

卡住的是**用原曲當語義監督**的那一段。歌詞、style、ABC 的前綴訓練，以及模型自己抽樣的推理，都不靠這顆編碼器。

一首歌在 YuE2 裡拆成三段目標：

1. 文字和樂譜。歌詞、style、ABC。ABC 來自 SheetSage2。這一段的損失已經量過，最後一層那 8 步也是在這一段上做的。
2. 語義 id。自回歸模型在 `MUSIC_START` 之後要預測每秒 25 個、0–32767 的離散碼。預訓練時這些碼來自官方的因果 MERT2 CVQ。現在沒有這顆編碼器，原曲就沒有和現有 embedding 對齊的標準答案。
3. 聲學 latent。非自回歸模型看著已經寫好的語義碼，用 flow matching 去對齊 25 Hz、64 維的 VAE latent。原曲的 latent 可以用現有的 `/cache/yue2_files/YuE2-Vae` 編出來。條件仍然是第 2 段那串碼。碼和預訓練時的含義對不上，NAR 會學成「看到這組碼，去配這段原曲」，把原來的 token 到音色的對應帶偏。

所以 12 萬首現在可以做的是第 1 段：轉譜、打包、用歌詞和 ABC 續訓。第 2 段和第 3 段的原曲監督，要等一顆能打出同一套 32768 碼的編碼器。同事正在訓的 tokenizer，就是在補第 2 段。

# 社群 tokenizer 用哪個版本

倉庫名是 `Mothersuperior/yue2-mothersuperior-realaudio-tokenizer-v4`，裡面同時放了 v4 到 v9。都是同一種 8 層頭：MERT-v2-FullSong 第 20 層特徵，輸出 25 Hz、32768 選 1。差別是後面幾輪怎麼和真實錄音一起訓。

| 版本 | 留出歌曲的逐幀 top-1 | 適合什麼 |
| --- | --- | --- |
| v4 | 16.1% | 最早一版 |
| v5_30k | 18.9%，top-5 45.0% | 只在 YuE2 自己生成的歌上訓，沒有真實錄音適配 |
| v5 joint | 約 18.9% | 加了真實錄音，損失只在 latent 上。聽感不如後面幾版 |
| v8 | 19.0% | 開始用波形損失。聽感好於 v7 |
| v9 | 18.7% | 波形損失權重最高。作者聽下來整體最好 |

逐幀對上官方碼的比例，v5 之後就停在 19% 附近。v8、v9 改善的是「編碼再解碼之後像不像原曲」，不是這 19%。作者也寫了：跑調、選錯碼這類錯誤沒有被波形損失修好。

要先聽一兩首原曲能不能走完「編碼 → NAR → VAE」，用 **v9 這一對**。頭和 LoRA 必須同一版。v9 的 NAR LoRA 是 rank 32，改的是 28 層的 `nar_self_attn`、`nar_mlp`，並整層替換 `vae2llm` 和 `llm2vae`。它是解碼適配，不是官方編碼器。

拿 v9 的 argmax 當 12 萬首的硬標籤，仍然是在用大約八成不一致的碼做第 2 段。這一步先做往返試聽，正式語義微調繼續等同事的 tokenizer。

# 要下載的文件

機器上已經有的，不用再下：

- `/cache/yue2_files/YuE2-3B`
- `/cache/yue2_files/YuE2-Vae`
- `/cache/yue2_files/MERT-v2-FullSong`（這顆頭的輸入特徵）

從 `Mothersuperior/yue2-mothersuperior-realaudio-tokenizer-v4` 只下這兩個：

- `tokenizer_head_joint_v9.safetensors`，171,278,808 bytes
- `nar_lora_joint_v9.safetensors`，140,560,592 bytes

其餘都先不要下：v4、v5、v8、所有 `.bf16`、所有 `.pt`、所有 `*_comfyui.safetensors`、`scripts/`、`assets/`，以及 minted corpus。ComfyUI 那份是給另一套融合權重用的。他們的腳本要 Python 3.12 和 torch 2.10，不要裝進目前的 PyTorch-2.0.0。權重授權是 CC BY-NC 4.0。

本次更新的文件：`public/panel_state.json`、`public/panel_flow.json`
