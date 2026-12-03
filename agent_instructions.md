# H200 已在 /public/sun 跑通

venv、權重和輸出都只在 `/public/sun`。

短歌已經生成：63.3 秒，檔案是 `/public/sun/yue2_outputs/h200_demo/audio.flac`，同目錄有 `audio.mp3`。SheetSage 寫出 `sheetsage.abc`，796 bytes。v9 語義碼是 `semantic_v9.npy`，1583 幀；VAE latent 是 `latent_v9.npy`，形狀 1×64×1583。權重在 `/public/sun/yue2_files`。

面板程序在這台機器上，綁 `0.0.0.0:8765`。本機打開會要求登入，帳號填 `sun`，密碼在 `/public/sun/yue2_panel/access.txt`。從外網連 `http://47.82.163.12:8765/` 目前連不上，安全組或端口轉發還沒有放行 8765。SSH 仍然是 31399。放行 8765 之後，用同一個網址和這份密碼就能從瀏覽器打開。

本次沒有更新任何文件。
