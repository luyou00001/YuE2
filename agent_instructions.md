八張卡都把自己當成 rank 8，所以沒有人去開 29531，三分鐘後全部逾時。

表單裡的 LoRA rank（預設 8）和每張卡的編號用了同一個環境變數 `YUE2_RANK`。啟動時先寫上卡的編號，接著又被表單的 8 蓋掉。日誌裡的 `rank=8 world=8 gpu=0` 就是這個：GPU 0 也以為自己是第 8 號。

現在分開了。卡的編號是 `YUE2_DIST_RANK`（0 到 7），LoRA rank 是 `YUE2_LORA_RANK`。rank 0 會先聽埠，其他卡再連上來。

先按「停止訓練」，把這次逾時的行程停掉，拉到這次提交、面板重開，再按一次開始。日誌裡應先看到 `train_start rank=0`，接著 `train_connected`。

本次更新的文件：
- `public/h200_llm_train.py`
- `public/panelapp/jobs.py`
- `tests/panel/test_train_button.py`
