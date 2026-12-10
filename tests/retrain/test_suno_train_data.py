"""OBS song records skip a missing ABC and pack a present one into a prefix."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from suno12w_train_data import copy_or_skip, list_suno_songs, load_suno_arrays, missing_abc_ids
from yue2.protocol import ABC_END, EOD, MUSIC_START


class Tok:
    def encode(self, text):
        return [1, 2, 3]


def test_index_points_at_the_obs_abc_and_codes(tmp_path):
    path = tmp_path / "suno_12w.jsonl"
    path.write_text(json.dumps({
        "song_id": "suno_cn_000001",
        "track_index": 0,
        "style": "pop",
        "sections": [{"section": "verse", "text": "la"}],
    }) + "\n", encoding="utf-8")
    songs, no_abc = list_suno_songs(path)
    assert no_abc == 0 and len(songs) == 1
    assert songs[0]["id"] == "suno_cn_000001_0"
    assert songs[0]["abc_uri"].endswith("/suno_abc/suno_wav/batch_00000/batch_00000/suno_cn_000001_0.abc")
    assert songs[0]["sem_uri"].endswith("/suno_sem/suno_wav/batch_00000/batch_00000/suno_cn_000001_0.sem.npy")


def test_missing_abc_file_drops_those_songs(tmp_path):
    listing = tmp_path / "suno_12w.jsonl"
    listing.write_text(
        json.dumps({"song_id": "suno_cn_000001", "track_index": 0, "style": "pop",
                    "sections": [{"section": "verse", "text": "la"}]}) + "\n"
        + json.dumps({"song_id": "suno_en_021693", "track_index": 1, "style": "pop",
                      "sections": [{"section": "verse", "text": "la"}]}) + "\n",
        encoding="utf-8")
    missing = tmp_path / "missing.tsv"
    missing.write_text("index\tsong\tmissing\n1\tsuno_en_021693_1\tabc\n", encoding="utf-8")
    songs, no_abc = list_suno_songs(listing, missing_abc_ids(missing))
    assert no_abc == 1 and [item["id"] for item in songs] == ["suno_cn_000001_0"]


def test_exists_false_still_keeps_a_successful_copy(tmp_path):
    dest = tmp_path / "song.abc"

    def copy():
        dest.write_text("X:1\n", encoding="utf-8")

    got, reason = copy_or_skip(dest, False, copy)
    assert got == dest and reason == ""


def test_copy_error_is_reported(tmp_path):
    dest = tmp_path / "song.abc"

    def copy():
        raise FileNotFoundError("no such key")

    got, reason = copy_or_skip(dest, False, copy)
    assert got is None
    assert "exists=False" in reason and "FileNotFoundError" in reason and "no such key" in reason


def test_missing_abc_is_skipped(tmp_path):
    song = {
        "id": "suno_cn_000001_0", "style": "pop", "lyrics": "[Verse]\nla\n",
        "abc_uri": "s3://bucket/a.abc", "sem_uri": "s3://bucket/a.sem.npy",
    }
    assert load_suno_arrays(song, Tok(), fetch=lambda uri, dest: None, cache=tmp_path) is None


def test_present_abc_and_codes_become_a_prefix(tmp_path):
    codes = np.arange(40, dtype=np.int32)
    npy = tmp_path / "codes.sem.npy"
    np.save(npy, codes)
    abc = tmp_path / "score.abc"
    abc.write_text("X:1\nK:C\n", encoding="utf-8")

    def fetch(uri, dest):
        src = abc if str(uri).endswith(".abc") else npy
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())
        return dest

    song = {
        "id": "suno_cn_000001_0", "style": "Mandarin, pop", "lyrics": "[Verse]\nla\n",
        "abc_uri": "s3://bucket/a.abc", "sem_uri": "s3://bucket/a.sem.npy",
    }
    prefix, loaded = load_suno_arrays(song, Tok(), fetch=fetch, cache=tmp_path / "cache")
    assert int(prefix[0]) == EOD
    assert int(prefix[-2]) == ABC_END and int(prefix[-1]) == MUSIC_START
    assert loaded.shape == (40,)
