"""Packed songs must not see each other's padding, and attention stays causal."""
import importlib.util
from pathlib import Path

import torch

path = Path(__file__).resolve().parents[2] / "public" / "h200_llm_train.py"
spec = importlib.util.spec_from_file_location("h200_llm_train", path)
train = importlib.util.module_from_spec(spec)
spec.loader.exec_module(train)


def test_trim_curve_drops_steps_after_the_checkpoint(tmp_path):
    path = tmp_path / "curve.jsonl"
    path.write_text(
        '{"step": 500, "holdout/loss": 3.5}\n'
        '{"step": 1000, "train/loss": 3.4}\n'
        '{"step": 1016, "train/loss": 3.3}\n',
        encoding="utf-8")
    assert train.trim_curve(path, 1000) == 1
    text = path.read_text(encoding="utf-8")
    assert "1016" not in text and "1000" in text
    best, at = train.best_holdout(path, 1000, 9)
    assert best == 3.5 and at == 500


def test_flop_line_matches_the_old_job_format():
    import re
    line = train.flop_log_line(12.5)
    assert re.fullmatch(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] throughput per GPU \(TFLOP/s/GPU\): 12\.50", line)


def test_two_songs_keep_their_own_causal_span():
    mask = train.batch_attention_mask([3, 5], 5, "cpu")
    keep = mask[:, 0]
    assert keep.shape == (2, 5, 5)
    assert bool(keep[0, 2, 2]) and not bool(keep[0, 2, 3])
    assert not bool(keep[0, 0, 1])
    assert bool(keep[1, 4, 4]) and not bool(keep[1, 0, 4])
    assert not bool(keep[0, 1, 4])
    assert bool(keep[0, 3, 3]) and bool(keep[0, 4, 4])
    assert not bool(keep[0, 3, 2])
    assert keep.any(dim=-1).all()
