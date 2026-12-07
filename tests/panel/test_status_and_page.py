"""status payload size rules, reply API, template placeholders."""
import re

from panelapp import content, machines, server, status, system


def test_page_has_no_unfilled_placeholders():
    page = server.page_html()
    assert not re.findall(r"__[A-Z]+__", page)
    assert '/static/panel.js?v=' in page and '/static/panel.css?v=' in page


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
