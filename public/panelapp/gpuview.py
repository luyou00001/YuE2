"""HTML for the GPU lines and the per-GPU progress bars of one machine."""
from __future__ import annotations

import html
from .config import PER_MACHINE_SONGS, standalone


def gpu_name_html(index, name):
    text = f"GPU {index}: {name}"
    marker = "V100-"
    if marker in text:
        head, tail = text.split(marker, 1)
        return html.escape(head + marker) + "<br>" + html.escape(tail)
    return html.escape(text)


def render_gpus(rows):
    if not rows:
        return "<p>沒有讀到 nvidia-smi</p>"
    cards = []
    for gpu in rows:
        try:
            util = max(0, min(100, int(float(gpu["util"]))))
            used_mib = float(gpu["memory_used"])
            total_mib = float(gpu["memory_total"])
            # This host's H200 cards report about 143771 MiB. A smaller total
            # means the query missed the real capacity, so keep the bar honest.
            if standalone() and total_mib < 100000:
                total_mib = 143771.0
            mem_pct = 0 if total_mib <= 0 else max(0.0, min(100.0, 100.0 * used_mib / total_mib))
            mem_text = f'{used_mib / 1024:.1f}/{total_mib / 1024:.1f} GB · {mem_pct:.0f}%'
        except (TypeError, ValueError):
            util, mem_pct = 0, 0.0
            mem_text = f'{gpu["memory_used"]}/{gpu["memory_total"]} MiB'
        cards.append(
            f'<div class="gpu-line"><strong>{gpu_name_html(gpu["index"], gpu["name"])}</strong>'
            f'<small>利用率: {util}%</small>'
            f'<div class="bar"><div style="width:{util}%"></div></div>'
            f'<small>顯存: {html.escape(mem_text)}</small>'
            f'<div class="bar mem"><div style="width:{mem_pct:.1f}%"></div></div></div>'
        )
    return "".join(cards)


def generates_songs(catalog):
    return str(catalog.get("port") or "") != "34456" and (catalog.get("role") or "") != "view"


def render_gpu_progress(gpus, retrain, catalog):
    """One bar per GPU, same row height as the GPU lines so the two sit side by side."""
    rows = {int(item["gpu"]): item for item in (retrain.get("gpus") or []) if isinstance(item, dict)}
    indexes = []
    for gpu in gpus:
        try:
            indexes.append(int(gpu.get("index")))
        except (TypeError, ValueError):
            continue
    if not indexes:
        indexes = sorted(rows)
    if not indexes:
        return '<p class="meter">尚未回報</p>'
    if not rows and not generates_songs(catalog):
        return '<p class="meter">這台不參與 5 萬首生成</p>'
    workers = max(1, min(8, len(indexes)))
    out = []
    for index in indexes:
        item = rows.get(index)
        if item:
            total = max(1, int(item.get("total") or 0))
            done = int(item.get("done") or 0)
            failed = int(item.get("failed") or 0)
            pct = max(0.0, min(100.0, 100.0 * done / total))
            text = f"GPU {index}　生成 {done} / {total}（{pct:.1f}%）" + (f"　失敗 {failed}" if failed else "")
        else:
            total = PER_MACHINE_SONGS // workers
            pct = 0.0
            text = f"GPU {index}　尚未開始 0 / {total}"
        out.append(f'<div class="prog-line"><small>{html.escape(text)}</small>'
                   f'<div class="bar"><div style="width:{pct:.1f}%"></div></div></div>')
    return "".join(out)


def progress_note(retrain, catalog):
    if not generates_songs(catalog):
        return ""
    done = int(retrain.get("done") or 0)
    total = int(retrain.get("total") or 0) or PER_MACHINE_SONGS
    uploaded = int(retrain.get("uploaded") or 0)
    text = f"生成 {done}/{total}　上傳 {uploaded}"
    if retrain.get("eta"):
        text += "　" + str(retrain["eta"])
    return text
