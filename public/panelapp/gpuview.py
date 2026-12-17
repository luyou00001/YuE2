"""HTML for the GPU lines and the per-GPU progress bars of one machine."""
from __future__ import annotations

import html
from .config import standalone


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


def render_ram(memory):
    """One line under the GPUs: used host memory as a bar. The dark part is the generation workers' RSS."""
    if not memory or not memory.get("total"):
        return ""
    total = float(memory["total"])
    used = max(0.0, total - float(memory.get("avail") or 0))
    workers = max(0.0, min(used, float(memory.get("workers_rss") or 0)))
    used_pct = max(0.0, min(100.0, 100.0 * used / total))
    workers_pct = 100.0 * workers / total
    other_pct = max(0.0, used_pct - workers_pct)
    tip = f"已用 {used:.0f} / {total:.0f} GB，生成進程 {workers:.0f} GB"
    return (
        f'<div class="gpu-line ram" title="{html.escape(tip)}"><strong>主機</strong>'
        f'<small>內存: {used:.0f}/{total:.0f} GB · {used_pct:.0f}%</small>'
        f'<div class="bar ram"><div class="own" style="width:{workers_pct:.1f}%"></div>'
        f'<div class="rest" style="width:{other_pct:.1f}%"></div></div></div>'
    )


def render_gpu_progress(gpus, progress, catalog, label="生成"):
    """One bar per GPU, same row height as the GPU lines so the two sit side by side."""
    rows = {int(item["gpu"]): item for item in (progress.get("gpus") or []) if isinstance(item, dict)}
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
    out = []
    for index in indexes:
        item = rows.get(index)
        if item:
            total = int(item.get("total") or 0)
            done = int(item.get("done") or 0)
            failed = int(item.get("failed") or 0)
            if total > 0:
                pct = max(0.0, min(100.0, 100.0 * done / total))
                text = f"GPU {index}　{label} {done} / {total}（{pct:.1f}%）"
            else:
                pct = 0.0
                text = f"GPU {index}　{label} {done}"
            if failed:
                text += f"　失敗 {failed}"
        else:
            pct = 0.0
            text = f"GPU {index}　尚未開始"
        out.append(f'<div class="prog-line"><small>{html.escape(text)}</small>'
                   f'<div class="bar"><div style="width:{pct:.1f}%"></div></div></div>')
    return "".join(out)


def progress_note(progress, catalog, label="生成"):
    if label == "提取":
        rows = progress.get("gpus") or []
        done = sum(int(item.get("done") or 0) for item in rows)
        total = sum(int(item.get("total") or 0) for item in rows)
        failed = sum(int(item.get("failed") or 0) for item in rows)
        text = f"提取 {done}/{total}" if total else f"提取 {done}"
        if failed:
            text += f"　失敗 {failed}"
        return text
    done = int(progress.get("done") or 0)
    total = int(progress.get("total") or 0)
    uploaded = int(progress.get("uploaded") or 0)
    text = f"生成 {done}/{total}" if total else f"生成 {done}"
    text += f"　上傳 {uploaded}"
    if progress.get("eta"):
        text += "　" + str(progress["eta"])
    return text
