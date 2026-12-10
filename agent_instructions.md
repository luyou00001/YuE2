v9 decoder 不是 YuE2 官方的，也不是這次 L2 訓出來的。它是開源倉庫 Mothersuperior/yue2-mothersuperior-realaudio-tokenizer-v4 裡的 `nar_lora_joint_v9.safetensors`，本機在 `/public/sun/yue2_files/yue2-mothersuperior-realaudio-tokenizer-v4/`。這份是 rank-32 LoRA，加在官方 YuE2-3B 的 NAR 上，改 28 層的 attention 和 MLP，並整層換掉 `vae2llm`、`llm2vae`。配套的 `tokenizer_head_joint_v9` 把音頻編成 25 Hz、32768 類的 v9 碼。官方 tokenizer 沒有公開，所以用這套開源替代；v9 碼要配這份 LoRA 才解得回去。a 用的是基模自己的 NAR。

上一版把 b 做成「只換 decoder」：a 抽一串碼，b 拿同一串去解。這樣 b 和 a 是同一首，只能聽解碼器的差別，不能拿來驗證「b 不像 a、c 接近 a」。c 本來就是 L2 自己抽的，沒有共用 a 的碼。

你的聽法是對的：a 是 baseline（官方碼加官方 decoder）。b 是官方模型抽的碼，卻用為 v9 碼訓練的 decoder 去解。這兩套碼在訓練歌上逐幀相同的比例大約兩成，所以 b 不該像 a。c 是 L2 學著出 v9 碼，再用配對的 v9 decoder，應該比 b 更接近一首正常的 baseline。70% 和 90% 是要靠耳朵判斷的目標，程式沒有算過相似度。

b 已經重做。同一個 prompt，seed 加 1，開源模型另抽一串，再用 v9 decoder。兩首和 a 的逐幀重疊都約 0.1%，不是同一串碼。a 和 c 沒有重抽。`/abc` 上現在可以聽。

本次更新的文件：
- `public/h200_abc_listen.py`
- `public/panelapp/listen.py`
- `public/panelapp/h200.py`
