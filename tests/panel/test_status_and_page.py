"""status payload size rules, reply API, template placeholders."""
import json
import re
from pathlib import Path

from panelapp import content, machines, server, status, system


def test_status_json_drops_nan_loss():
    text = json.dumps(server.json_ready({"train": {"rows": [{"loss": float("nan"), "last_s": float("inf")}]}}), allow_nan=False)
    assert "NaN" not in text and "Infinity" not in text
    assert json.loads(text)["train"]["rows"][0]["loss"] is None


def test_page_has_no_unfilled_placeholders():
    page = server.page_html()
    assert not re.findall(r"__[A-Z]+__", page)
    assert '/static/panel.js?v=' in page and '/static/panel.css?v=' in page
    assert "載入固定三首" in page and 'value="0.00008"' in page and 'id="train-warmup"' in page


def test_status_omits_tree_when_page_already_has_it():
    first = status.status_payload({})
    assert first["tree_html"] and first["tree_mark"]
    again = status.status_payload({"tree": first["tree_mark"]})
    assert "tree_html" not in again and again["tree_mark"] == first["tree_mark"]


def test_status_has_no_reply_text():
    payload = status.status_payload({})
    assert "replies" not in payload and payload["reply_stamp"] == content.reply_stamp()


def test_status_has_only_keys_the_page_uses():
    js = (server.STATIC_DIR / "panel.js").read_text(encoding="utf-8")
    used = set(re.findall(r"\bdata\.(\w+)", js))
    for key in status.status_payload({}):
        if key in ("tree_mark", "reply_stamp"):
            continue
        assert key in used, f"{key} is sent but panel.js never reads it"


def test_replies_cached_and_lazy():
    items = content.reply_items()
    assert items and content.reply_items() is items
    assert content.reply_html(-1) == content.reply_html(len(items) - 1)
    assert len(content.reply_times()) == len(items)


def test_git_summary_shape():
    info = system.git_summary()
    assert set(info) == {"head_full", "head", "branch", "dirty"}


def test_gpu_rows_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(system, "read_gpu_rows", lambda: calls.append(1) or [{"index": "0"}])
    system.GPU_CACHE["at"] = 0.0
    system.gpu_rows()
    system.gpu_rows()
    assert len(calls) == 1


def test_machine_catalog_is_json_list():
    rows = machines.machine_catalog()
    assert rows and all(row["id"].startswith("node-") for row in rows)


def test_retrain_total_reads_shard_note(tmp_path, monkeypatch):
    from panelapp import progress
    note = tmp_path / "shard.txt"
    note.write_text("2/6 plan\nremaining=49409 mine=8240 kept=140 per_worker=1029-1030 workers=48 sha256=abc\n", encoding="utf-8")
    real = progress.Path
    monkeypatch.setattr(progress, "Path", lambda value: note if str(value).endswith("shard.txt") else real(value))
    assert progress.retrain_total() == 8380


def test_memory_info_sums_worker_rss():
    import os
    from panelapp import system
    info = system.memory_info([os.getpid()])
    assert info["total"] > 0 and info["avail"] > 0
    assert info["workers"] == 1 and info["workers_rss"] > 0 and info["biggest"] == info["workers_rss"]


def test_ram_bar_segments_and_missing_memory():
    from panelapp import gpuview
    assert gpuview.render_ram({}) == ""
    out = gpuview.render_ram({"total": 500.0, "avail": 100.0, "workers_rss": 250.0})
    assert "內存: 400/500 GB · 80%" in out and 'class="own" style="width:50.0%"' in out and 'class="rest" style="width:30.0%"' in out
    over = gpuview.render_ram({"total": 100.0, "avail": 90.0, "workers_rss": 50.0})
    assert 'class="own" style="width:10.0%"' in over  # workers capped at what is used


def test_progress_and_gpu_bars_have_same_height():
    css = (Path(__file__).resolve().parents[2] / "public/panelapp/static/panel.css").read_text(encoding="utf-8")
    heights = {re.search(r"height:(\d+px)", line).group(1) for line in css.splitlines()
               if (".prog-line > .bar {" in line or ".gpu-line > .bar {" in line)}
    assert heights == {"6px"}
