合併腳本現在預設要第 5501 步。訓練迴圈加了 `--top-layers=8`：沒有這個參數時仍是原來的 rank-8 LoRA。

在 V100 上先拉這版，再合併。基模不會被改：

```bash
cd /home/ma-user/work/YuE2
python public/suno12w_merge_adapter.py \
  --base=/cache/yue2_ckpts/llm-v9code-l2-merged \
  --adapter=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/llm-full-v100/adapter_step005501.pt \
  --dest=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/merged-step005501
```

成功時最後一行是 `merge_done`。`--base` 必須是合併 L2。檔裡的 step 不是 5501 會停。

合併之後用新命令開下一輪，輸出目錄要換一個新的，不要寫進 `merged-step005501` 或舊的 LoRA 目錄：

```bash
YUE2_SAVE_BEST=1 bash public/run_yue2_train.sh \
  --suno \
  --model=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/merged-step005501 \
  --train_data=/cache/suno_12w \
  --train_output_dir=/cache/yue2_ckpts/llm-suno12w/top8-5501 \
  --epochs=10 --accum=64 --micro=2 --holdout=320 \
  --eval_every=500 --save_every=500 --warmup=500 \
  --top-layers=8 --lr-layers=2e-5 --lr_codec=0.00008 --max_len=14336
```

雲道把 `--model` 換成表單掛上的合併結果，`train_data` 仍用表單，命令改走 `public/run_yue2_train_web.sh`，`--micro=1`。前面一樣加 `YUE2_SAVE_BEST=1`。

面板上多了「最後幾層全參數」和「層學習率」。基模選單仍是舊的合併 L2，沒有 `merged-step005501`。下一輪要用上面的 `--model`，不要只在面板把 top layers 改成 8 就按開始。

這一輪凍結第 0–19 層。第 20–27 層的注意力、MLP 和這兩段的 LayerNorm 改成可訓練，權重用 fp32，學習率 2e-5。NAR 那套權重不動。碼表 32768 行仍是加在合併權重上的增量，學習率 8e-5。暖身 500 步。留出變好會寫 `adapter_best.pt`，但不會提早停。定期存檔仍是步數除以 500 餘 1。存檔內容是這 8 層的完整權重加碼表行，不是 LoRA。

第 0 步會先印 `baseline holdout=`。那個數要和「不合併、直接套 `adapter_step005501.pt`」的留出損失對上，不是對訓練 loss。

本次更新的文件：
- `public/suno12w_merge_adapter.py`
- `public/h200_llm_train.py`
- `public/run_yue2_train.sh`
- `tests/retrain/test_top_layers.py`
- `tests/retrain/test_train_launch.py`
- `public/panelapp/jobs.py`
- `public/panelapp/static/panel.html`
- `public/panelapp/static/panel.js`
