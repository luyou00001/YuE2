"""a/b/c songs are outside the retrain tree and keep both languages."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from h200_abc_listen import pick_songs


def test_pick_skips_trained_ids_and_takes_both_languages(tmp_path):
    valid = tmp_path / "valid"
    for ident in ("suno_cn_000001_0", "suno_cn_000002_0", "suno_en_000003_0", "suno_en_000004_0", "suno_cn_000009_0"):
        folder = valid / ident
        folder.mkdir(parents=True)
        (folder / "score.abc").write_text("X:1\n", encoding="utf-8")
        (folder / "request.json").write_text(json.dumps({"style": "pop", "lyrics": "la"}), encoding="utf-8")
    chosen = pick_songs(valid, {"suno_cn_000001_0"}, 1)
    assert len(chosen) == 2
    assert "suno_cn_000001_0" not in chosen
    assert any("_cn_" in ident for ident in chosen) and any("_en_" in ident for ident in chosen)
