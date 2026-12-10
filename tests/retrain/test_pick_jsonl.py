"""The debug jsonl is the first 10000 lines and nothing after them."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from suno12w_pick_jsonl import copy_lines


def test_copy_lines_stops_at_the_limit(tmp_path):
    src = tmp_path / "suno_12w.jsonl"
    src.write_text("".join(f'{{"n": {i}}}\n' for i in range(12)), encoding="utf-8")
    dst = tmp_path / "picked" / "suno_12w.jsonl"
    assert copy_lines(src, dst, 10) == 10
    lines = dst.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 10
    assert lines[0] == '{"n": 0}'
    assert lines[-1] == '{"n": 9}'
