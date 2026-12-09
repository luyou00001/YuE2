"""OBS paths for the 12w Suno check follow the V100 upload layout."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

import suno12w_obs_check as check


def test_track_uris_use_the_two_batch_levels():
    uris = check.track_uris(30391, "suno_cn_015344", 0)
    assert uris["audio"].endswith("/suno_wav/batch_30000/batch_30300/suno_cn_015344_0.mp3")
    assert uris["abc"].endswith("/suno_abc/suno_wav/batch_30000/batch_30300/suno_cn_015344_0.abc")
    assert uris["v9"].endswith("/suno_sem/suno_wav/batch_30000/batch_30300/suno_cn_015344_0.sem.npy")


def test_find_jsonl_uses_a_local_file(tmp_path, monkeypatch):
    path = tmp_path / "suno_12w.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(check, "JSONL_CANDIDATES", (path,))
    assert check.find_jsonl("") == path


def test_obs_jsonl_sits_beside_the_four_folders():
    assert check.OBS_JSONL == "s3://bucket-1857/z60109380/sun_data_processing/suno_12w/suno_12w.jsonl"


def test_first_row_is_batch_zero():
    top, sub = check.batch_of(0)
    assert top == "batch_00000" and sub == "batch_00000"
