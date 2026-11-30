# 推理是齊的，12 萬首訓練還沒齊

生成一首歌用的權重和本倉代碼是齊的。拿原曲做語義和 NAR 訓練，權重有一份開源近似，程式和數據還沒接上。

已經在機器上、並且跑通過的：

- `/cache/yue2_files/YuE2-3B`：自回歸和 NAR 的基模
- `/cache/yue2_files/YuE2-Vae`：聲學 latent 的編碼和解碼
- `/cache/yue2_files/MERT-v2-FullSong` 和 SheetSage2：轉 ABC
- `qwen.tiktoken`：文字分詞
- 本倉的推理代碼：樂譜、語義抽樣、flow matching 解碼、VAE 出音頻

開源 v9 補的是「錄音 → 32768 語義碼」這份權重，就是 `tokenizer_head_joint_v9.safetensors` 和 `nar_lora_joint_v9.safetensors`。它們在 Hugging Face 上，本倉沒有這兩個文件，也沒有把它們的編碼接到現在的 PyTorch-2.0.0。作者的腳本要 Python 3.12 和 torch 2.10。

訓練這邊還沒有的：

- 在 torch 2.3.1 上跑 v9 頭，把一首混音寫成 `semantic.npy`
- 用這組碼做自回歸語義段的訓練迴圈
- NAR 的 flow matching 訓練迴圈。本倉的 `src/yue2/nar.py` 只負責推理時解碼
- 12 萬首的打包和多卡分片。現有訓練腳本只做過 8 首、最後一層、各一步
- 數據仍在上傳，抽樣核對還沒做

v9 的碼在 YuE2 自己的留出歌曲上逐幀 top-1 約 18.7%。權重文件在，和官方因果 MERT2 CVQ 的逐幀標籤相同，是兩件事。

下一步仍是：數據核對通過後，先把 v9 頭接到目前環境，做一兩首往返。聽得接近，再寫語義段和 NAR 的訓練。

本次更新的文件：`public/panel_state.json`
