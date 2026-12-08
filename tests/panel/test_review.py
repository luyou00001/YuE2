"""The L1–L4 review page: the card, the charts and the written report."""
import json

from panelapp import review


def write_pack(root):
    root.mkdir(parents=True, exist_ok=True)
    params = {
        "baseline": 3.851, "spread": 0.016,
        "runs": [
            {"key": "l1", "name": "L1", "best": 2.969, "final": 2.974},
            {"key": "l2", "name": "L2", "best": 2.952, "final": 2.968},
        ],
    }
    curves = {"runs": [{
        "key": "l1", "name": "L1", "color": "#2563eb", "steps_per_epoch": 10,
        "scalars": {"holdout/loss": {"step": [0, 10, 20], "value": [3.851, 3.1, 2.97]},
                    "train/loss": {"step": list(range(30)), "value": [3.2 - i * 0.01 for i in range(30)]}},
    }, {
        "key": "l2", "name": "L2", "color": "#dc2626", "steps_per_epoch": 10,
        "scalars": {"holdout/loss": {"step": [0, 10, 20], "value": [3.851, 3.0, 2.95]}},
    }]}
    (root / "params.json").write_text(json.dumps(params), encoding="utf-8")
    (root / "curves.json").write_text(json.dumps(curves), encoding="utf-8")
    (root / "REPORT.md").write_text("## 結論\n\n四組最好值相差 **0.016**。\n\n| 項目 | L1 |\n| --- | --- |\n| loss | 2.969 |\n", encoding="utf-8")


def test_pack_dir_prefers_the_unpacked_copy(tmp_path, monkeypatch):
    placed = tmp_path / "yue2_review"
    placed.mkdir()
    (placed / "params.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(review, "data_root", lambda: tmp_path)
    assert review.pack_dir() == placed


def test_missing_pack_shows_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "pack_dir", lambda: tmp_path / "absent")
    assert "還沒有對照資料" in review.page_html()
    assert "還沒放進倉庫" in review.render_card()


def test_card_uses_the_numbers(tmp_path, monkeypatch):
    write_pack(tmp_path)
    monkeypatch.setattr(review, "pack_dir", lambda: tmp_path)
    review._CACHE.clear()
    card = review.render_card()
    assert "L2 2.952" in card and "L1 2.969" in card
    assert 'href="/review"' in card and 'href="/listen"' in card
    assert "3.851" in card


def test_page_has_report_and_charts(tmp_path, monkeypatch):
    write_pack(tmp_path)
    monkeypatch.setattr(review, "pack_dir", lambda: tmp_path)
    review._CACHE.clear()
    page = review.page_html()
    assert "相差 <strong>0.016</strong>" in page
    assert "<table>" in page and page.count("<svg") >= 2
    assert "留出集 loss，放大" in page
    assert page.count('stroke="#2563eb"') >= 1


def test_downsample_averages_long_series():
    xs, ys = review.downsample(list(range(100)), [0.0] * 50 + [2.0] * 50, 2)
    assert len(xs) == 2
    assert ys[0] == 0.0 and ys[1] == 2.0
