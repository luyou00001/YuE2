12 萬首查完了。音訊 116122 首全在，v9 116122 首全在，ABC 100339 首。缺 15783 首 ABC，大約 13.6%。缺最多的是清單中間大約第 88000 到 100000 首，那一段幾乎沒有樂譜；前後大約每千首缺三十首。訓練會跳過沒有 ABC 的歌。

合併權重不要蓋掉 `/cache/yue2_files/YuE2-3B`。整份目錄放到：

`/cache/yue2_ckpts/llm-v9code-l2-merged`

裡面要有 `config.json`、`qwen.tiktoken`，以及合併時寫出的 safetensors 分片和 index。這就是 H200 上 `/public/sun/yue2_ckpts/llm-v9code-l2-merged` 的同一份。

啟動時用 `--model` 指過去。先短試：

```
bash public/run_yue2_train.sh \
  --model=/cache/yue2_ckpts/llm-v9code-l2-merged \
  --suno_jsonl=/cache/suno_12w/suno_12w.jsonl \
  --train_output_dir=/cache/yue2_ckpts/llm-suno12w \
  --smoke \
  --gpu=0
```

短試通過再拿掉 `--smoke`。新的 LoRA 寫在 `/cache/yue2_ckpts/llm-suno12w/llm-full-v100`，不會改合併目錄，也不會改原來的 YuE2-3B。hk-train-02 可以跑，五台正在推理的不要用。

本次更新的文件：
- `public/run_yue2_train.sh`
- `tests/retrain/test_train_launch.py`
