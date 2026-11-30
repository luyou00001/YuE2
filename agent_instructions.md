# 日誌裡的 tokenizer 能不能拿來訓練 YuE2

能對上缺的那一格的是 **Mothersuperior** 那顆語義頭，而且現在只適合先做一兩首往返。`bezzam/yue2-acoustic-tokenizer` 是已經在用的聲學 VAE。

YuE2 自回歸模型預測的是離散語義 id：每秒 25 個，範圍 0–32767，在詞表裡從 `151853` 起（`CODEC_OFFSET` + `CODEC_SIZE`）。非自回歸模型再把這些 id 畫成 25 Hz、64 維的連續 latent，由 VAE 解成 48 kHz 立體聲。

## bezzam/yue2-acoustic-tokenizer

這是官方 `m-a-p/YuE2-Vae` 的 transformers 包裝，約 530 MB。它把 48 kHz 立體聲編成 25 Hz、64 維連續 latent，再解回波形。伺服器上的 `/cache/yue2_files/YuE2-Vae` 就是這份權重。

它服務的是解碼和聲學 latent。自回歸訓練要的監督是離散 id。這份模型給不出那串 id，所以補不上現在缺的語義 tokenizer。同事如果說的是用它換掉 DiffRhythm1 的 MuCodec，那是另一個模型的聲學前端，和續訓 YuE2-3B 的語義詞表是兩件事。

## Mothersuperior/yue2-mothersuperior-realaudio-tokenizer-v4

這顆頭對得上協議。輸入是 MERT-v2-FullSong 第 20 層特徵，輸出每秒 25 個、32768 選 1 的語義碼。id 可以直接加上 `151853` 放進現有詞表，embedding 和 `lm_head` 不用改大小。

它是用 YuE2 自己生成、語義碼已知的歌訓練出來的分類頭，再拿到真實錄音上適配。官方那顆因果 MERT2 CVQ 仍然沒有公開。留出的 YuE2 歌曲上，v4 逐幀 top-1 是 **16.1%**。v5 是 **18.9%** top-1、**45.0%** top-5。作者說相近的碼解出來差不多，NAR 往返聽感大約 95%。

交叉熵會把 argmax 當成唯一正確標籤。大約八成幀和模型原本的碼不一致。拿它當 12 萬首的硬標籤，會把自回歸模型往這顆近似頭上拉。可以先拿一兩首做「編碼 → 現有 NAR → YuE2-Vae」往返，聽得接近，再決定要不要當小規模標籤。正式的 12 萬首語義微調仍等同事那顆對齊過的 tokenizer。

同一倉庫還附了一份 NAR LoRA，因為真實錄音的 latent 和模型原來見的不一樣。只取語義碼時用的是 tokenizer head。要連 NAR 一起微調，才需要那份適配或我們自己的 NAR 訓練。

他們的腳本寫明要 Python 3.12 和 torch 2.10。目前的 PyTorch-2.0.0 保持 torch 2.3.1，不要把那套依賴裝進來。權重衍生自 YuE2-3B，授權是 CC BY-NC 4.0。

## 日誌裡的第三項

vLLM 裡的 `yue2_tokenizer` 是文字分詞。倉庫裡已經有 `qwen.tiktoken`，它不負責把錄音編成語義碼。

本次更新的文件：`public/panel_state.json`、`public/panel_flow.json`
