"""yue2_retrain tests: no GPU, no OBS. Output goes to a temp folder."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "public"))

import pytest  # noqa: E402

import yue2_retrain as retrain  # noqa: E402


@pytest.fixture
def out(tmp_path, monkeypatch):
    root = tmp_path / "yue2_retrain"
    monkeypatch.setattr(retrain, "OUT", root)
    monkeypatch.setattr(retrain, "PLAN", root / "plan")
    monkeypatch.setattr(retrain, "FAILURES", root / "failures.tsv")
    monkeypatch.setattr(retrain, "WORKER_PROGRESS", root / "worker_progress")
    monkeypatch.setattr(retrain, "LEDGER", root / "uploaded.txt")
    monkeypatch.setattr(retrain, "DONE_FILE", tmp_path / "done.txt")
    return root


def make_rows(count):
    return [{"song_id": f"suno_en_{i:06d}", "style": "pop", "sections": [{"text": "la la la la la la la la la la"}]}
            for i in range(count)]
