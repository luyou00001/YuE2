"""Panel tests run against a throw-away data directory. No GPU, no OBS, no network."""
import os
import sys
import tempfile
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="yue2_panel_test_"))
os.environ["YUE2_DATA"] = str(DATA)
os.environ.pop("YUE2_STANDALONE", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

import pytest  # noqa: E402


@pytest.fixture
def data_dir():
    return DATA


@pytest.fixture
def standalone(monkeypatch):
    monkeypatch.setenv("YUE2_STANDALONE", "1")
    yield
