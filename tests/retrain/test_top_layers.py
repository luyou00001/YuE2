"""The last-layer finetune names the AR modules and leaves NAR frozen."""
import sys
from pathlib import Path

import torch
from torch import nn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from h200_llm_train import enable_top_layers, top_parameter_names


class Toy(nn.Module):
    def __init__(self):
        super().__init__()
        self.model = nn.Module()
        self.model.layers = nn.ModuleList()
        for _ in range(4):
            layer = nn.Module()
            layer.input_layernorm = nn.LayerNorm(4)
            layer.self_attn = nn.Linear(4, 4)
            layer.post_attention_layernorm = nn.LayerNorm(4)
            layer.mlp = nn.Linear(4, 4)
            layer.nar_self_attn = nn.Linear(4, 4)
            layer.nar_mlp = nn.Linear(4, 4)
            self.model.layers.append(layer)


def test_last_two_layers_skip_nar_and_the_front():
    model = Toy()
    names = top_parameter_names(model, 2)
    assert any(name.startswith("layer2.") for name in names)
    assert any(name.startswith("layer3.mlp.") for name in names)
    assert not any(name.startswith("layer0.") or name.startswith("layer1.") for name in names)
    assert not any("nar_" in name for name in names)
    for param in model.parameters():
        param.requires_grad_(False)
    params, named = enable_top_layers(model, 2)
    assert set(named) == set(names)
    assert all(param.requires_grad and param.dtype == torch.float32 for param in params)
    assert not model.model.layers[0].mlp.weight.requires_grad
    assert not model.model.layers[3].nar_mlp.weight.requires_grad
