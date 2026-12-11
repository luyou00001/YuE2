合併腳本是 `public/suno12w_merge_adapter.py`。這台機器上沒有那份 pt，所以合併要在 V100 上跑。基模目錄不會被改。

先在 V100 的倉庫拉這版，然後：

```bash
cd /home/ma-user/work/YuE2
python public/suno12w_merge_adapter.py \
  --base=/cache/yue2_ckpts/llm-v9code-l2-merged \
  --adapter=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/llm-full-v100/adapter_step005001.pt \
  --dest=/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/merged-step005001
```

倉庫若在 `/home/sun/work/YuE2`，把 `cd` 換成那裡。`--base` 必須是合併 L2，因為這份 adapter 是在它上面接著訓的，不是原始 YuE2-3B。腳本用 CPU，fp32 做加法，存檔仍是 fp16。檔裡的 step 不是 5001 會直接停。成功時最後一行是 `merge_done`，結果在 `merged-step005001/`，裡面有 `merge_info.json`。

這一步只做出下一輪的起點。打開第 20–27 層的訓練迴圈還沒寫，現在的 `h200_llm_train.py` 仍是 rank-8 LoRA，不要拿這個合併目錄直接開訓。合併印出 `merge_done` 之後跟我說，我再改訓練迴圈：凍結 0–19 層，第 20–27 層全參數用 2e-5，碼表行 8e-5，暖身 500，V100 的 micro 改成 2。

本次更新的文件：
- `public/suno12w_merge_adapter.py`
- `tests/retrain/test_suno_merge.py`
