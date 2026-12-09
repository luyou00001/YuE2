"""Packed songs must not see each other's padding, and attention stays causal."""
import importlib.util
from pathlib import Path

import torch

path = Path(__file__).resolve().parents[2] / "public" / "h200_llm_train.py"
spec = importlib.util.spec_from_file_location("h200_llm_train", path)
train = importlib.util.module_from_spec(spec)
spec.loader.exec_module(train)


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
