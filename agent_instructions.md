可以試跑，但只限短試，而且不要在正在推理的那五台上跑。

H200 上通過的是：fp16、32GB 上限、峰值 12.5GB、2 步。V100 單卡就是這個尺寸。真正的 v9 訓練還不行。V100 的 `/cache/yue2_retrain` 裡是生成時的 `semantic.npy`，沒有 `.v9.npy`。不加參數的話腳本會去找 v9，然後因為歌太少停掉。

在一台沒有批量推理的機器上，先拉到含 `public/run_yue2_train.sh` 的提交，再跑：

```
bash public/run_yue2_train.sh \
  --weights_root=/cache/yue2_files \
  --train_data=/cache/yue2_retrain \
  --train_output_dir=/cache/yue2_ckpts/llm-v100-smoke \
  --codes=sampled \
  --smoke \
  --gpu=0
```

`--codes=sampled` 用已經生成的取樣碼。`--smoke` 只拿 4 首訓練、2 首留出，跑 2 步。這台本地至少要有 6 首已經寫完的歌（`.ok`、`prefix.npy`、`semantic.npy`、`result.json` 都在）。hk-train-02 可以，只要這台的指令框沒被 OBS 檢查占著；檢查本身不用 GPU，占著指令框時就另開終端跑上面這段。五台推理的卡不要拿來試。

跑通的樣子和 H200 一樣：日誌有 `selfcheck loss`，最後有 `final holdout=`，`peak_gb` 在 32 以下。權重寫在 `/cache/yue2_ckpts/llm-v100-smoke/llm-full-v100`，不改 YuE2-3B。

這一步只證明 V100 能把訓練迴圈跑完。5 萬首的 v9 還沒抽，12 萬首 Suno 還沒打成 prefix，這兩批都還不能開正式訓練。

本次沒有更新任何文件。
