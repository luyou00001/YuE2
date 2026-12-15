"""OBS song records skip a missing ABC and pack a present one into a prefix."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from suno12w_train_data import (
    copy_or_skip, data_source, list_suno_songs, load_local_arrays, load_suno_arrays, local_song_paths, missing_abc_ids,
)
from yue2.protocol import ABC_END, EOD, MUSIC_START


class Tok:
    def encode(self, text):
        return [1, 2, 3]


def test_data_source_is_mox_on_one_machine_and_local_on_the_web(monkeypatch):
    monkeypatch.delenv("YUE2_DATA_SOURCE", raising=False)
    monkeypatch.delenv("YUE2_LAUNCH_MODE", raising=False)
    assert data_source() == "mox"
    monkeypatch.setenv("YUE2_LAUNCH_MODE", "web")
    assert data_source() == "local"
    monkeypatch.setenv("YUE2_DATA_SOURCE", "mox")
    assert data_source() == "mox"
    monkeypatch.setenv("YUE2_DATA_SOURCE", "local")
    monkeypatch.delenv("YUE2_LAUNCH_MODE", raising=False)
    assert data_source() == "local"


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


def test_web_paths_keep_the_extra_suno_wav_layer(tmp_path):
    abc, sem = local_song_paths(tmp_path, 0, "suno_cn_000020", 0)
    assert str(abc).endswith("/suno_abc/suno_wav/batch_00000/batch_00000/suno_cn_000020_0.abc")
    assert str(sem).endswith("/suno_sem/suno_wav/batch_00000/batch_00000/suno_cn_000020_0.sem.npy")
    listing = tmp_path / "suno_12w.jsonl"
    listing.write_text(json.dumps({
        "song_id": "suno_cn_000020", "track_index": 0, "style": "pop",
        "sections": [{"section": "verse", "text": "la"}],
    }) + "\n", encoding="utf-8")
    songs, no_abc = list_suno_songs(listing, local_root=tmp_path)
    assert no_abc == 0 and songs[0]["source"] == "suno_local"
    assert "abc_uri" not in songs[0]
    assert songs[0]["abc_path"] == str(abc)
    loaded = load_local_arrays(songs[0], Tok())
    assert loaded is None and "abc missing" in songs[0]["skip"]
    abc.parent.mkdir(parents=True)
    abc.write_text("X:1\nK:C\n", encoding="utf-8")
    sem.parent.mkdir(parents=True)
    np.save(sem, np.arange(40, dtype=np.int32))
    prefix, codes = load_local_arrays(songs[0], Tok())
    assert int(prefix[0]) == EOD and int(prefix[-1]) == MUSIC_START
    assert codes.shape == (40,)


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
