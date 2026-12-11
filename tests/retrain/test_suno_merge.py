"""The merge delta matches the trainer's LoRA forward."""
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from suno12w_merge_adapter import lora_delta


def test_delta_matches_the_trainer_forward():
    rank, in_features, out_features = 8, 6, 5
    A = torch.randn(rank, in_features)
    B = torch.randn(out_features, rank)
    scale = 16 / 8
    x = torch.randn(3, in_features)
    update = (x.float() @ A.T @ B.T) * scale
    delta = lora_delta(A, B, scale)
    assert torch.allclose(x @ delta.T, update)
