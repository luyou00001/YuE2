每張卡 16 個 worker，一共 64 個，都在 GPU 4–7 上。顯存現在是 104 到 107GB。已經做好的檔會跳過，不會重做。

合併權重在 `/public/sun/yue2_ckpts/llm-v9code-l2-merged/`。主要是這幾個檔：
- `model-00001-of-00002.safetensors`（4.7GB）
- `model-00002-of-00002.safetensors`（2.2GB）
- `model.safetensors.index.json`
- `config.json`、`qwen.tiktoken`、`generation_config.json`、`yue2_generation_config.json`
- `merge_info.json` 寫了 step 4872、係數 2、公式
原版 `/public/sun/yue2_files/YuE2-3B` 沒有改。抽過一層 q_proj 和語意碼那 32768 行，和公式的差在 fp16 的捨入以內。

ABC 和 v9 跟音頻同一套兩層 batch，只是上層目錄不同：
- 音頻 `/public/sun/suno_12w/suno_wav/batch_00000/batch_00000/suno_cn_000001_0.mp3`
- 樂譜 `/public/sun/suno_12w/suno_abc/batch_00000/batch_00000/suno_cn_000001_0.abc`
- v9 `/public/sun/suno_12w/suno_v9/batch_00000/batch_00000/suno_cn_000001_0.npy`

batch 編號用 jsonl 的行號：外層是行號去掉萬位以下，內層去掉百位以下。這首是第 0 行，所以兩層都是 batch_00000。

abc 是一般 ABC，有 Vocal 和 Ins 兩軌，開頭是 X:1、M:4/4、K:Eb。v9 是 int32 的一維陣列，這首 5026 個編號，範圍 25 到 32755。

譜面格子對不上的歌仍會抽 v9。目前看到 suno_cn_000005_0 的 ABC 失敗，v9 會補上。

本次更新的文件：
- `public/h200_suno_abc_v9.py`
