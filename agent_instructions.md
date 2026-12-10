昨晚這次訓練沒有問題。850 步時訓練 loss 約 3.48，留出在第 500 步是 3.5279，起點是 3.9323。梯度停在 0.1 左右，學習率已到 1e-4，顯存約 24GB。每步大約 64 秒，15630 步全程大約 11 天。`code_tokens_per_epoch=0` 是因為 Suno 清單事先不知道長度，不影響訓練。

`adapter_step000500.pt` 和最後的 `adapter.pt` 是同一種檔：LoRA 加上碼表那幾行的增量，不是完整模型。推理時基模要用訓練時的合併 L2，再只在語義那一步套上這個檔。在 V100 上：

```
cd /home/ma-user/work/YuE2
YUE2_DATA=/cache \
YUE2_MODEL=/cache/yue2_ckpts/llm-v9code-l2-merged \
YUE2_ADAPTER=/cache/yue2_ckpts/llm-suno12w/full-20261209-183358/adapter_step000500.pt \
YUE2_ADAPTER_NAME=step500 \
YUE2_PAIR_GPU=0 \
YUE2_PAIR_JOBS=1:歌曲id \
python public/h200_listen_pairs.py run
```

`歌曲id` 換成一首有 prompt 的歌。它會用同一份 ABC 和種子，分別出基模和套上 step 500 的 mp3。

存檔改成 `step % save_every == 1`，所以是第 1、501、1001 步，不再和第 500、1000 步的留出評估撞在一起。FLOPs 用和舊腳本同一行印出：`throughput per GPU (TFLOP/s/GPU)`。這兩項都要下一輪開始才會出現。正在跑的這次第 500 步那份權重仍然可用，不用為了這個停掉。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/h200_listen_pairs.py`
