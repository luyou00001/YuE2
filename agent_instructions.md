64 卡時一次更新仍是 64 首歌，每張卡 1 首，所以學習率不要加大。micro-batch 設 1。其餘和現在這次一樣：10 輪、留出 500、eval every 500、save every 500（實際存在第 1、501、1001 步）、LoRA rank 8、alpha 16、lr 0.0001 / 0.0005、max length 14336、warmup 20。基模用合併 L2，資料用 Suno 12 萬的 jsonl。

網頁表單填 OBS 路徑，不要寫進命令。`/ttsingsh` 只出現在表單：

- weights_root：合併 L2 的上一層，目錄名要是 `llm-v9code-l2-merged`，或表單允許時在命令加 `--model`
- train_data：含 `suno_12w.jsonl` 的目錄
- train_output_dir：新的輸出路徑，不要蓋到基模
- songbench_files：留空或舊值都行，這個訓練不讀

執行命令用：

```bash
bash public/run_yue2_train.sh --suno --epochs=10 --accum=64 --rank=8 --alpha=16 --lr_lora=0.0001 --lr_codec=0.0005 --max_len=14336
```

不要在這行裡寫 `/ttsingsh` 或 `/cache`。

現在這個腳本只在 node 0 起一個行程，不會把 64 張卡編成同一次訓練。64 卡任務直接交上去，只有 1 張卡在算，其餘空著。要先把啟動腳本改成每張卡一個行程、rank 0 到 63，才能交。V100 上正在跑的 8 卡不用停。

本次沒有更新任何文件。
