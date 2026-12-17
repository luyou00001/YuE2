"""Offline adapter scan, listen diff, and the adapter on/off hook."""
import json
import sys
import wave
from pathlib import Path

import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "public"))

import listen_pair_diff
import listen_redecode
import suno12w_adapter_scan as scan
from h200_listen_pairs import Adapter


def save_adapter(path, blow_row=0):
    embed = torch.zeros(8, 4)
    embed[blow_row] = 10.0
    torch.save({
        "step": 5501, "rank": 2, "alpha": 4, "max_len": 16,
        "holdout": {"all": 3.3664},
        "lora": {"layer0.q_proj.A": torch.ones(2, 4), "layer0.q_proj.B": torch.ones(4, 2)},
        "codec_embed": embed,
        "codec_head": embed.clone(),
    }, path)


def test_scaled_lora_and_row_norm_are_visible(tmp_path):
    path = tmp_path / "adapter_step005501.pt"
    save_adapter(path, blow_row=3)
    payload = scan.load_payload(path)
    stats = scan.lora_stats(payload)
    # scale = 4/2 = 2. B and A are ones, B @ A is 2s, times scale is 4s. Frobenius of a 4x4 of 4s.
    assert stats["scale"] == 2
    assert abs(stats["max_abs"] - 4) < 1e-5
    codec = scan.codec_stats(payload["codec_embed"])
    assert codec["row_max"] > codec["row_p99"]
    assert codec["nan"] == 0
    curve = tmp_path / "curve.jsonl"
    curve.write_text(json.dumps({"step": 5501, "train/loss": 3.3664, "train/grad_norm": 12.5, "train/lr": 1e-4}) + "\n",
                     encoding="utf-8")
    log = tmp_path / "train.log"
    log.write_text("skip_not_finite step=5515 loss=nan gnorm=nan scale=512->256 consecutive=1\n", encoding="utf-8")
    assert scan.main([scan.__file__, str(tmp_path), str(curve), str(log)]) == 0


class Linear(nn.Module):
    def __init__(self):
        super().__init__()
        self.weight = nn.Parameter(torch.randn(4, 4))

    def forward(self, x):
        return x @ self.weight.T


class Tiny(nn.Module):
    def __init__(self):
        super().__init__()
        self.model = nn.Module()
        self.model.layers = nn.ModuleList([nn.Module()])
        self.model.layers[0].self_attn = nn.Module()
        for name in ("q_proj", "k_proj", "v_proj", "o_proj"):
            setattr(self.model.layers[0].self_attn, name, Linear())
        self.model.embed_tokens = nn.Embedding(8, 4)
        self.lm_head = Linear()


def test_adapter_off_clears_hooks_and_repeat_on_off(tmp_path):
    path = tmp_path / "adapter.pt"
    embed = torch.zeros(32768, 4)
    embed[0, 0] = 0.25
    torch.save({
        "step": 1, "rank": 2, "alpha": 4,
        "lora": {f"layer0.{name}.{side}": torch.zeros(2, 4) if side == "A" else torch.zeros(4, 2)
                 for name in ("q_proj", "k_proj", "v_proj", "o_proj") for side in ("A", "B")},
        "codec_embed": embed, "codec_head": embed.clone(),
    }, path)
    model = Tiny()
    original = model.model.layers[0].self_attn.q_proj
    adapter = Adapter(model, path, lora_scale=0.0, codec_scale=0.0)
    adapter.on()
    adapter.on()
    assert model.model.embed_tokens._forward_hooks
    adapter.off()
    assert model.model.layers[0].self_attn.q_proj is original
    assert not model.model.embed_tokens._forward_hooks
    assert not model.lm_head._forward_hooks
    adapter.on()
    adapter.off()
    assert model.model.layers[0].self_attn.q_proj is original
    assert not model.model.embed_tokens._forward_hooks


def test_pair_diff_prints_unique_and_repeat(tmp_path, capsys):
    song = tmp_path / "01_wsb_000"
    song.mkdir()
    left = np.array([1, 1, 2, 3], dtype=np.int32)
    right = np.array([4, 5, 6, 7], dtype=np.int32)
    np.save(song / "l2.semantic.npy", left)
    np.save(song / "m5501.semantic.npy", right)
    for name, tone in (("l2", 1000), ("m5501", 5000)):
        with wave.open(str(song / f"{name}.wav"), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(48000)
            handle.writeframes((np.full(1000, tone, dtype=np.int16)).tobytes())
    assert listen_pair_diff.main([listen_pair_diff.__file__, str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "unique=3" in out and "adjacent_repeat=" in out
    assert "equal l2 m5501 False" in out
    assert "max_abs=" in out and "snr_db=" in out


def test_fixed_songs_share_one_seed_and_have_no_abc_yet():
    folder = ROOT / "public" / "listen_fixed"
    songs = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("wsb_*.json"))]
    assert [item["id"] for item in songs] == ["wsb_000", "wsb_001", "wsb_002"]
    assert all(item["seed"] == 831001 and item["abc"] is None and item["cot"] == "full" for item in songs)
    assert songs[0]["tags"].startswith("搞怪")


def test_redecode_plan_names_both_bases(tmp_path, capsys):
    codes = tmp_path / "codes.semantic.npy"
    np.save(codes, np.arange(4, dtype=np.int32))
    request = tmp_path / "wsb_000.json"
    request.write_text(json.dumps({"id": "wsb_000", "tags": "pop", "lyrics": "la", "seed": 831001, "abc": None}),
                       encoding="utf-8")
    merged = tmp_path / "merged"
    source = tmp_path / "l2"
    merged.mkdir()
    source.mkdir()
    (merged / "merge_info.json").write_text(json.dumps({"source_model": str(source)}), encoding="utf-8")
    code = listen_redecode.main([
        "--codes", str(codes), "--request", str(request), "--out", str(tmp_path / "out"),
        "--model", f"merged={merged}", "--model", f"l2={source}", "--model", f"yue={tmp_path / 'YuE2-3B'}",
    ])
    assert code == 0
    text = capsys.readouterr().out
    assert "dry plan only" in text and "model l2" in text and "model yue" in text
    assert str(source) in text
