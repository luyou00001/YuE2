# 這週先聽已經做好的那一次 v9 往返

轉譜佔著 8 張卡，每張大約 4 個進程。這段時間不要再按轉譜的執行或重跑，也不要另開一個會載入模型的任務。

開源 tokenizer 已經做完的，是把 `suno_cn_013117` track 0 編成 4370 個語義碼，再用配套的 NAR LoRA 和現有 VAE 解回 174.8 秒。要驗證的就是這一次像不像原曲。打開對聽裡的「013117 原曲」和「013117 v9 往返」，聽旋律、段落、伴奏、人聲。

| 聽的內容 | 檔案 |
| --- | --- |
| 原曲 | `/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/source.mp3` |
| v9 往返 | `/cache/yue2_outputs/suno12w_one/suno_cn_013117_0/audio.mp3` |

聽得接近，以後可以把這組碼當原曲語義標籤，再配合 VAE latent 訓 NAR。聽得很遠，就不要拿它的 argmax 當 12 萬首的硬標籤，這週的 ABC 仍然可以拿來做樂譜續訓。

另外可以順手看已經寫出的 ABC：打開幾首，確認不是空檔。這不占 GPU。MERT 的連續特徵不用抽、也不用存。語義碼和 latent 都要再讀一次 mp3，等轉譜結束再做。

本次更新的文件：`public/panel_state.json`、`public/panel_flow.json`
