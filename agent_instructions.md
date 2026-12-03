# V100 的 5 萬首按鈕已經推上

H200 上剛啟動的準備行程已經停掉。先把 V100 的執行按鈕同步好。

同步 `agent-auto-draft` 並重整 V100 面板後，任務欄有「五台批量推理 5 萬首」，上面有執行和重跑。按執行才會開始，我沒有替你按。

- 不使用 34456，那台繼續跑 12 萬首轉譜。
- 其餘五台各生成 1 萬首，共 5 萬首。每張 V100 一個行程，顯存預算 30GB。
- 本地在 `/cache/yue2_retrain`。上傳到 `s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain`，音頻、prompt、abc、token、latent 分資料夾。
- 按下去之後，左邊「推理流程」目前這一步會出現完成數和剩餘時間。

時間估計：先前 217 秒音頻花了 501 秒，約每 1 秒音頻 2.3 秒。一首約 3 分鐘就是約 7 分鐘。每台 8 張卡，1 萬首約 6 天。五台同時做，整批也是約 6 天。

「五台分片語義與 latent」和「新服務器複製 yue2_files」都標成已完成。

2000 首等這個按鈕你可以點了之後再在 H200 上開始。

更新的文件：

- `/home/sun/work/YuE2/.cursorrules`
- `/home/sun/work/YuE2/public/v100_panel.py`
- `/home/sun/work/YuE2/public/yue2_retrain.py`
- `/home/sun/work/YuE2/public/panel_flow.json`
- `/home/sun/work/YuE2/public/panel_state.json`
- `/home/sun/work/YuE2/public/h200_llm_prep.py`
- `/home/sun/work/YuE2/public/h200_llm_overfit.py`
