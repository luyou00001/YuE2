面板的「檢視訓練 run」不讀 TensorBoard 的 event 檔。它在 `/cache/yue2_ckpts` 底下找每個 `progress.json`，曲線則讀這個檔旁邊的 `tb/curve.jsonl`。目錄名 `20261210_v4_copy_1` 的位置是對的，缺的是這兩個檔的相對位置。

請在 V100 上排成這樣：

```
/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/progress.json
/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1/tb/curve.jsonl
```

若 `curve.jsonl` 現在直接躺在 `20261210_v4_copy_1` 裡，先挪進 `tb/`：

```bash
cd /cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1
mkdir -p tb
mv -t tb curve.jsonl train_config.json tb_latest.json events.out.* 2>/dev/null || true
```

然後寫一份 `progress.json`。`done` 設成 true，它就只出現在下拉清單，不會蓋掉 V100 正在跑的那一條：

```bash
python3 - << 'PY'
import json
from pathlib import Path
root = Path("/cache/yue2_ckpts/llm-suno12w/20261210_v4_copy_1")
curve = root / "tb" / "curve.jsonl"
last = {}
if curve.is_file():
    for line in curve.read_text(encoding="utf-8").splitlines():
        if line.strip():
            last = json.loads(line)
(root / "progress.json").write_text(json.dumps({
    "metrics": {
        "step": int(last.get("step") or 0),
        "total": int(last.get("step") or 0),
        "loss": last.get("train/loss"),
        "done": True,
    }
}, ensure_ascii=False, indent=2), encoding="utf-8")
print("curve", curve.is_file(), "last_step", last.get("step"))
PY
```

重整 V100 面板，在「檢視訓練 run」選 `20261210_v4_copy_1`。若 `curve.jsonl` 不在你下載的 tb 裡，面板沒有資料可畫，需要從雲道輸出目錄再把 `tb/curve.jsonl` 拉下來。`events.out.tfevents` 不能代替它。

本次沒有更新任何文件。
