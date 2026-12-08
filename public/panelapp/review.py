"""Review page for the L1–L4 runs: parameters, TensorBoard curves and the written comparison.

Curves, parameters and the written report are in public/review/ and travel with the repo. The mp3s do not.
If <data>/yue2_review exists (the unpacked zip: /cache/yue2_review on a V100), that copy is used instead.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from . import content
from .config import data_root

CHARTS = [
    ("holdout/loss", "留出集 loss", "越低越好。最左邊是未重訓。", False),
    ("holdout/loss", "留出集 loss，放大", "拿掉未重訓的起點，只看四組靠近的那一段。", True),
    ("holdout/c0_500", "留出集：一首歌最前面 500 個碼", "開頭仍然是 loss 最高的一段。", False),
    ("holdout/c500_2k", "留出集：第 500 到 2000 個碼", "", False),
    ("holdout/c2k_5k", "留出集：第 2000 到 5000 個碼", "", False),
    ("holdout/c5k_up", "留出集：第 5000 個碼之後", "", False),
    ("holdout/end", "留出集：歌曲結束這個符號", "模型要在對的位置預測歌曲結束。", False),
    ("train/loss", "訓練 loss", "這是訓練集。它會低於留出集，因為這些歌模型看過。", False),
    ("train/lr", "LoRA 學習率", "L4 的最高值是另外三組的兩倍。codec 行的學習率四組相同，不在這張圖。", False),
    ("train/grad_norm", "梯度大小", "", False),
    ("train/seconds_per_step", "每步秒數", "L3 每步 16 首，所以一步的時間約是另外三組的兩倍。", False),
    ("train/labelled_tokens", "這一步參與計算的碼數", "", False),
    ("train/skipped_steps", "累計跳過的步數", "fp16 溢位時才跳過。四組都只有幾步。", False),
]


def repo_pack():
    return Path(__file__).resolve().parents[1] / "review"


def pack_dir():
    placed = data_root() / "yue2_review"
    if (placed / "params.json").is_file() or (placed / "REPORT.md").is_file():
        return placed
    return repo_pack()


def pack_zip():
    """The audio zip on the H200 box. It is not in git. None when this machine does not have it."""
    path = data_root() / "yue2_review_pack.zip"
    return path if path.is_file() else None


_CACHE = {}


def load_json(name):
    path = pack_dir() / name
    try:
        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return None
    cached = _CACHE.get(name)
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _CACHE[name] = (stamp, data)
    return data


def load_report():
    path = pack_dir() / "REPORT.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def render_card():
    """Short block on the main panel. The full text and the charts are on /review."""
    params = load_json("params.json")
    if not params:
        body = '<p>重訓對照還沒放進倉庫。</p>'
    else:
        parts = [f"{item['name']} {item['best']:.3f}" for item in sorted(params["runs"], key=lambda item: item["best"])]
        body = (f"<p>四組 8 輪都跑完。未重訓留出集 loss {params['baseline']:.3f}。"
                f"最好一次：{'、'.join(parts)}。四組最好值相差 {params['spread']:.3f}，"
                "第 8 輪都沒有比最好的那次更好。</p>")
    place = html.escape(str(data_root() / "yue2_review"))
    links = ('<p><a href="/review">參數、曲線和匯報摘要</a>　<a href="/listen">聽 6 首對照</a>'
             '　<a href="/suno-check">Suno 驗證</a></p>')
    place_note = f"<p>音頻不進 git。解壓到這台機器的 <code>{place}</code>，要能看到 <code>sets/manifest.json</code>。</p>"
    download = '<p><a href="/review/pack.zip">下載音頻壓縮檔</a></p>' if pack_zip() else ""
    return ('<details class="block" open data-fold="review"><summary>重訓對照（L1–L4）</summary>'
            f"{body}{links}{place_note}{download}</details>")


def downsample(xs, ys, limit):
    if len(xs) <= limit:
        return list(xs), list(ys)
    out_x, out_y = [], []
    width = len(xs) / limit
    start = 0.0
    while int(start) < len(xs):
        stop = min(len(xs), int(start + width) or int(start) + 1)
        chunk_y = ys[int(start):stop]
        out_x.append(xs[stop - 1])
        out_y.append(sum(chunk_y) / len(chunk_y))
        start += width
    return out_x, out_y


def chart_svg(title, note, drawn, x_max):
    width, height = 760, 250
    left, right, top, bottom = 56, 16, 22, 32
    ys = [y for _name, _color, _xs, series_y in drawn for y in series_y]
    if not ys:
        return ""
    low, high = min(ys), max(ys)
    if high - low < 1e-9:
        pad = abs(high) * 0.05 or 1.0
        low, high = low - pad, high + pad
    else:
        pad = (high - low) * 0.08
        low, high = low - pad, high + pad
    plot_w, plot_h = width - left - right, height - top - bottom

    def px(x, y):
        return left + (x / x_max) * plot_w, top + (1 - (y - low) / (high - low)) * plot_h

    parts = [f'<svg viewBox="0 0 {width} {height}" role="img">']
    parts.append(f'<title>{html.escape(title)}</title>')
    for tick in range(0, int(x_max) + 1, 1):
        x, _y = px(tick, low)
        parts.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top + plot_h}" stroke="#e6e2da"/>')
        parts.append(f'<text x="{x:.1f}" y="{height - 8}" text-anchor="middle" font-size="11" fill="#6b645b">{tick}</text>')
    def tick_text(value):
        if max(abs(low), abs(high)) >= 100:
            return f"{value:.0f}"
        if max(abs(low), abs(high)) < 0.05:
            return f"{value:.1e}"
        return f"{value:.3f}"

    for frac in (0, 0.5, 1):
        y_value = low + (high - low) * frac
        _x, y = px(0, y_value)
        parts.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#6b645b">{tick_text(y_value)}</text>')
    for name, color, xs, series_y in drawn:
        coords = " ".join(f"{px(x, y)[0]:.1f},{px(x, y)[1]:.1f}" for x, y in zip(xs, series_y))
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.6" points="{coords}"/>')
    legend_x = left
    for name, color, _xs, _ys in drawn:
        parts.append(f'<rect x="{legend_x}" y="2" width="10" height="10" fill="{color}"/>')
        parts.append(f'<text x="{legend_x + 14}" y="11" font-size="12" fill="#2c261f">{html.escape(name)}</text>')
        legend_x += 58
    parts.append("</svg>")
    caption = f'<p class="caption">{html.escape(note)}</p>' if note else ""
    return f'<figure><h3>{html.escape(title)}</h3>{caption}{"".join(parts)}</figure>'


def charts_html(curves):
    figures = []
    x_max = 8
    for tag, title, note, zoom in CHARTS:
        drawn = []
        for run in curves.get("runs", []):
            series = (run.get("scalars") or {}).get(tag)
            per_epoch = run.get("steps_per_epoch") or 1
            if not series or not series.get("step"):
                continue
            xs = [step / per_epoch for step in series["step"]]
            ys = series["value"]
            if zoom:
                kept = [(x, y) for x, y in zip(xs, ys) if x >= 1]
                if not kept:
                    continue
                xs, ys = [item[0] for item in kept], [item[1] for item in kept]
            xs, ys = downsample(xs, ys, 360 if tag.startswith("train/") else 2000)
            drawn.append((run["name"], run.get("color") or "#333", xs, ys))
        figures.append(chart_svg(title, note, drawn, x_max))
    return "".join(figures)


def page_html():
    report = load_report()
    curves = load_json("curves.json")
    if not report and not curves:
        body = '<p class="caption">還沒有對照資料。在 H200 上跑 public/export_review_pack.py 後，檔案會在 public/review/。</p>'
    else:
        text = content.render_markdown(report) if report else ""
        figures = charts_html(curves) if curves else ""
        body = f'<article class="md">{text}</article><h2>曲線</h2><p class="caption">橫軸是第幾輪。四組在同一輪看過的歌一樣多。</p>{figures}'
    return PAGE.replace("__BODY__", body)


PAGE = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>YuE2 重訓對照</title>
<style>
body{font-family:system-ui,-apple-system,"Noto Sans CJK TC","Microsoft JhengHei",sans-serif;margin:0;background:#f5f6f8;color:#1d2330}
header{background:#fff;border-bottom:1px solid #dde1e8;padding:12px 20px;position:sticky;top:0;z-index:2;display:flex;gap:16px;align-items:center}
header a{color:#2556c4;text-decoration:none}
main{max-width:920px;margin:0 auto;padding:16px 20px 64px}
h2{font-size:20px;margin:22px 0 8px} h3{font-size:16px;margin:0 0 4px}
p{line-height:1.55} .caption{color:#6b645b;font-size:13px;margin:0 0 6px}
figure{background:#fff;border:1px solid #dde1e8;border-radius:8px;padding:10px 12px;margin:12px 0}
svg{width:100%;height:auto}
.md-table{overflow-x:auto} table{border-collapse:collapse;font-size:14px} th,td{border:1px solid #dde1e8;padding:4px 8px;text-align:left}
ul,ol{padding-left:1.2em} code{background:#eef0f4;padding:0 4px;border-radius:4px}
</style></head><body>
<header><strong>YuE2 重訓對照</strong><a href="/">返回面板</a><a href="/listen">聽感對照</a></header>
<main>__BODY__</main>
</body></html>
"""
