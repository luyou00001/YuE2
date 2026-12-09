三個都加在 V100 面板上。代碼推上去之後，六台都要拉到這次提交，面板空閒時會自己重開。看到任務卡上的「上傳到 OBS」再按。H200 上 11.6 萬首轉 ABC 和 v9 沒有動。

## 1. 一鍵上傳到 OBS

任務卡上的「上傳到 OBS」會讓六台各自跑：

```
cd /home/ma-user/work/YuE2
python public/yue2_retrain.py --upload-only --machine N
```

N 是 `public/v100_servers.json` 的順序。hk-train-02 是 0，hk-sun-dev-01 是 1，兩台 jukebox 是 2 和 3，hk-jukebox-qwen-03 是 4，hk-rl-develop-01 是 5。這個編號只寫進日誌。每台只傳自己 `/cache/yue2_retrain` 裡已經有 `.ok` 的歌，兩層 batch 維持原樣，不會重新生成，也不會加 `--fresh`。

輸出和以前的任務一樣，出現在該台右邊的日誌。一台同時只跑一件事。這台正在上傳時，同一台的指令框會說已有任務在跑。

## 2. 收集已完成 id，並勾選要推理的機器

「收集已完成 id」向六台要 `.ok` 的檔名。等十幾秒，任務卡下面的框會列出不重複的 id，旁邊寫每台有多少首。按「複製 id」，貼進 `public/retrain_done_ids.txt`。檔頭和原來那 591 首留著。這一步仍是你自己貼、自己提交。沒進這份檔的歌，下一輪會被重做。

「這次用」預設六台全勾。取消不想再推理的機器，再按任務卡裡的「執行」。勾上的機器按清單順序重編成 0 到 n-1，把還沒做的歌分完。沒勾的不跑。

只在沒勾的機器上做完、又還沒寫進 `retrain_done_ids.txt` 的歌，會被勾到的機器重做。所以先收集、貼上、讓要繼續跑的機器都 pull 到同一份清單，再按執行。

每台標題旁邊那個「執行」是舊行為：只開那一台，編號仍是六台裡的位置。要少開幾台，用任務卡上的「執行」。

進程都停掉之後，任務卡會從「正在進行」變成「可以開始」，「執行」才出現。

## 3. 每台日誌下方的指令框

每台日誌底下有一個多行輸入框和「執行指令」。內容在那台的倉庫目錄用 bash 跑，多行依序執行，輸出印在上方的日誌。切到「看進度」時這個框會先藏起來。

hk-train-02 那一格可以貼：

```
python public/suno12w_obs_check.py --sample 500
python public/suno12w_obs_check.py
```

先等這台上傳結束，或先跑檢查再按上傳。H200 面板沒有這個框。

本次更新的文件：
- `public/panelapp/jobs.py`
- `public/panelapp/procs.py`
- `public/panelapp/views.py`
- `public/panelapp/machines.py`
- `public/panelapp/server.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.css`
- `public/panelapp/static/panel.js`
- `tests/panel/test_jobs.py`
- `tests/panel/browser_check.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
