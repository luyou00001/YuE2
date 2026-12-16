# 核對 OBS 上的 5 萬首並寫 jsonl

OBS 的 `yue2_retrain` 裡只有 `audio`、`prompt`、`abc`、`token`、`latent`、`meta`。沒有 jsonl 是當初的上傳方式，不是漏傳。每首的路徑是：

```
<kind>/batch_XXXXX/batch_YYYYY/<id>.<ext>
```

`XXXXX` 是這首歌在 5 萬首名單裡的序號，每 10000 一首一層；`YYYYY` 是每 100 首一層。一首齊全要有 9 個檔：mp3、flac、prompt json、abc、semantic.npy、abc_tokens.npy、prefix.npy、latent 的 npy、result.json。

`prompt/*.json` 裡是生成當下的 style 字串和整段歌詞，沒有 suno 的 sections。完整 jsonl 要用 OBS 上的 `suno_12w.jsonl`，按當初挑 5 萬首的同一套規則還原 style 和 sections，再寫上 batch 路徑。

在任意一台有 moxing 的機器上：

```
cd /home/ma-user/work/YuE2
python public/yue2_retrain_audit.py
```

它會先印齊全幾首、缺哪一種檔、有沒有放錯資料夾。然後把 `yue2_retrain.jsonl` 寫到 `/cache/yue2_retrain/yue2_retrain.jsonl`，並上傳到

```
s3://bucket-1857/z60109380/sun_data_processing/yue2_retrain/yue2_retrain.jsonl
```

只要本地檢查、不上傳時加 `--no-upload`。`/cache` 被清掉沒關係，腳本會自己把 `suno_12w.jsonl` 從 OBS 拉一份回來。

本次更新的文件：`public/yue2_retrain_audit.py`
