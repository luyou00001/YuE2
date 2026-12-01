# 這個 tokenizer 不能拿來轉譜

日誌裡的 Open-Qwen-Music tokenizer 是另一個模型的訓練說明。它要從零開始，用 64 張卡走六個階段，最後得到自己的 32768 碼本。那個碼本對不上 YuE2-3B 現在的語義詞表，也不能代替正在跑的 SheetSage。SheetSage 轉的是 ABC。開源而且對得上 YuE2 的，仍是已經用過一次的 v9 頭。

下一階段的程式寫好了。它不會停轉譜，也不載入 3B。它挑空閒顯存最多的一張卡，空閒不到 12GB 就直接退出。否則只用空閒顯存的七成，對本機已有的 `suno_cn_013117` 做兩件事：前 30 秒編成 v9 語義碼，前 10 秒編成 VAE latent。

面板載入這份程式後，任務欄會多出「剩餘顯存語義測試」，轉譜還在時也可以按。看日誌裡的 `probe_gpu`、`semantic_frames`、`latent_shape` 和 `probe_done`。這台 Mac 連不上 V100，所以測試要在面板上按。

本次更新的文件：`public/suno12w_semantic_probe.py`、`public/v100_panel.py`、`public/panel_state.json`、`.cursor/skills/yue2-v100-panel/SKILL.md`
