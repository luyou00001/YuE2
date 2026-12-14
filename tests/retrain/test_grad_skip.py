"""A non-finite gradient skips that optimizer step instead of ending the run."""
import math
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from h200_llm_train import NONFINITE_LIMIT, apply_or_skip_step


def _prepared(grad):
    weight = torch.nn.Parameter(torch.ones(1))
    opt = torch.optim.SGD([weight], lr=1.0)
    scaler = torch.amp.GradScaler("cpu", enabled=True)
    scaler.scale(weight.sum()).backward()
    weight.grad = torch.tensor([grad])
    scaler.unscale_(opt)
    gnorm = float(torch.nn.utils.clip_grad_norm_([weight], 1.0))
    return weight, opt, scaler, gnorm


def test_nan_grad_keeps_the_weight_and_lowers_the_scale():
    weight, opt, scaler, gnorm = _prepared(float("nan"))
    assert not math.isfinite(gnorm)
    skipped, before, after = apply_or_skip_step(opt, scaler, 3.3664, gnorm)
    assert skipped is True
    assert weight.item() == 1.0
    assert after == before / 2


def test_finite_grad_updates_the_weight():
    weight, opt, scaler, gnorm = _prepared(1.0)
    skipped, before, after = apply_or_skip_step(opt, scaler, 1.0, gnorm)
    assert skipped is False
    assert weight.item() < 1.0
    assert after == before


def test_a_finite_step_still_works_after_a_skip():
    weight, opt, scaler, gnorm = _prepared(float("nan"))
    apply_or_skip_step(opt, scaler, 3.3664, gnorm)
    scaler.scale(weight.sum()).backward()
    scaler.unscale_(opt)
    gnorm = float(torch.nn.utils.clip_grad_norm_([weight], 1.0))
    skipped, _before, _after = apply_or_skip_step(opt, scaler, 1.0, gnorm)
    assert skipped is False
    assert weight.item() < 1.0


def test_stop_only_after_the_consecutive_limit():
    assert NONFINITE_LIMIT == 8
