這份 log 是 V100 的 8 卡續訓，不是剛才那次 1 萬首雲道。`save_best` 和雲道預設不一致，加上 `YUE2_SAVE_BEST=0` 再開始。

V100 這次寫明的是：`YUE2_SAVE_BEST=0`、holdout 320、eval/save 都是 500、warmup 20、每步 64 首、10 epoch、rank 8、alpha 16、學習率 1e-4 和 5e-4、最長 14336。可用 100339 首，訓練 100019 首，總步數 15630。它從 step 1000 續上，第 1001 步存了 `adapter_step001001.pt`，那是 `step % 500 == 1` 的定期存檔，不是 save best。

雲道那條命令沒有這個開關。訓練程式没收到 `YUE2_SAVE_BEST` 時預設是 1，所以 1 萬首那次 log 印的是 `save_best=1`。其餘和這份 V100 一樣。`--micro=1` 是 64 卡每卡 1 首；V100 的 `--micro=4` 是 8 卡每卡 8 首。每步加總都是 64 首。

開始前把這一行放在 bash 前面：

`YUE2_SAVE_BEST=0 bash public/run_yue2_train_web.sh --suno --epochs=10 --accum=64 --micro=1 --holdout=320 --eval_every=500 --save_every=500 --warmup=20 --rank=8 --alpha=16 --lr_lora=0.0001 --lr_codec=0.0005 --max_len=14336`

`train_data` 用完整 jsonl 加上 `suno_abc`、`suno_sem`。輸出目錄用新的。定期存檔仍會在第 1、501、1001 步寫下。

本次沒有更新任何文件。
