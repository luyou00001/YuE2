## 目錄

根目錄改成 `/cache/yue2_lisi_240w_abc_v9`。三個數據集仍是 `canonical_94w`、`suno_134w`、`suno_10w`，行號各自從 0 算。

子目錄照重訓：只寫 `abc` 和 `token`。`audio`、`prompt` 原索引裡已經有，`latent` 這次不抽，這三個不建。

```
/cache/yue2_lisi_240w_abc_v9/canonical_94w/abc/batch_00000/batch_00100/0000120_<id>.abc
/cache/yue2_lisi_240w_abc_v9/canonical_94w/token/batch_00000/batch_00100/0000120_<id>.semantic.npy
```

每個數據集底下另有 `machine_0.jsonl` 到 `machine_5.jsonl`，一台一份。這台跑完會把目錄裡已有的 `machine_*.jsonl` 合成 `canonical_94w.jsonl`（另外兩個數據集同理）。六台的檔要先放在同一份目錄，再跑 `python public/lisi_abc_v9.py merge`，才是涵蓋全部機器的那一份。上傳 OBS 之前用這份。

## 八張卡

執行時不寫死 8。每台先跑 `nvidia-smi -L`，看得到幾張就開幾個 worker，最多 8。一台列出 8 張就 8 張都用。少於 8 張時，這台的歌改由實際開起來的卡分，不會留下空號。

## 進度時間

提取進度條下面會顯示剩餘時間，寫法和批量推理一樣，是「剩餘約 N 小時 M 分」。至少完成 2 首之後才出現。

## 點執行後的指令

面板在每台的倉庫目錄跑這一條。`0` 和 `6` 會按勾選結果變，六台全勾時第一台是 0/6，最後一台是 5/6。

```
python public/lisi_abc_v9.py --machine 0 --machines 6
```

這條再為每張卡拉起一個 worker，例如 0 號卡：

```
CUDA_VISIBLE_DEVICES=0 python public/lisi_abc_v9.py worker
```

環境裡有 `YUE2_SPLIT=machine`、`YUE2_MACHINE`、`YUE2_MACHINES`、`YUE2_LOCAL_GPU`、`YUE2_LOCAL_GPUS`、`YUE2_OUTPUT=/cache/yue2_lisi_240w_abc_v9`、`YUE2_WEIGHTS=/cache/yue2_files`。

本次更新的文件：
- `public/lisi_abc_v9.py`
- `public/panelapp/progress.py`
- `public/panelapp/config.py`
- `public/run_lisi_abc_v9_web.sh`
- `tests/retrain/test_lisi_abc_v9.py`
- `.cursor/skills/yue2-v100-panel/SKILL.md`
