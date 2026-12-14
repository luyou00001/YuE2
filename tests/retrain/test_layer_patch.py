"""A top-layers checkpoint replaces those weights and puts the old ones back."""
import sys
from pathlib import Path

import torch
from torch import nn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from h200_listen_pairs import LayerPatch


class Toy(nn.Module):
    def __init__(self):
        super().__init__()
        self.model = nn.Module()
        self.model.layers = nn.ModuleList()
        layer = nn.Module()
        layer.input_layernorm = nn.LayerNorm(4)
        layer.self_attn = nn.Linear(4, 4)
        layer.post_attention_layernorm = nn.LayerNorm(4)
        layer.mlp = nn.Linear(4, 4)
        self.model.layers.append(layer)


def test_layer_patch_restores_the_old_weight(tmp_path):
    model = Toy()
    original = model.model.layers[0].mlp.weight.detach().clone()
    changed = torch.ones_like(original)
    path = tmp_path / "adapter_step000010.pt"
    torch.save({"recipe": "top-layers", "step": 10, "layers": {"layer0.mlp.weight": changed}}, path)
    patch = LayerPatch(model, path)
    patch.on()
    assert torch.equal(model.model.layers[0].mlp.weight, changed)
    patch.off()
    assert torch.equal(model.model.layers[0].mlp.weight, original)


def test_layer_patch_rejects_a_lora_file(tmp_path):
    path = tmp_path / "adapter_step000010.pt"
    torch.save({"lora": {}}, path)
    try:
        LayerPatch(Toy(), path)
    except ValueError as exc:
        assert "top-layers" in str(exc)
    else:
        raise AssertionError("expected a rejection")
