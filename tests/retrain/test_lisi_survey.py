"""The in-house survey classifies columns and path lists without touching OBS."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

import lisi_data_survey as survey


def test_a_list_of_lyric_structs_counts_as_present():
    import pyarrow as pa
    values = pa.array([[{"beg": "0", "end": "1", "text": "hello"}], []], pa.list_(pa.struct([
        ("beg", pa.string()), ("end", pa.string()), ("text", pa.string()),
    ])))
    assert survey.nonempty_count(values) == 1
    assert survey.example_value([{"beg": "0", "end": "1", "text": "hello"}]) == "hello"


def test_lyric_and_wav_columns_are_recognized():
    roles_lyric = survey.role_names(["song_id", "lyrics", "wav_path"], survey.LYRIC_NAMES)
    roles_wav = survey.role_names(["song_id", "lyrics", "wav_path"], survey.WAV_NAMES)
    assert roles_lyric == ["lyrics"]
    assert roles_wav == ["wav_path"]
    suno = survey.role_names(
        ["id", "filepath", "input_tags", "file_size_bytes"],
        survey.WAV_NAMES,
    )
    assert suno == ["filepath"]


def test_v210_folder_keeps_text_indexes_and_drops_blobs():
    names = [
        "200w-001.txt",
        "failed_items.txt",
        "mert_all.txt",
        "mhubert_all.txt",
        "pt_001.txt",
        "pt_all.txt",
        "rmvpe_all.txt",
        "wav2len.txt",
        "wav2len1.txt",
        "song.wav",
        "embed.npy",
    ]
    chosen, other = survey.text_index_names(names)
    assert chosen == names[:9]
    assert other == ["song.wav", "embed.npy"]
    assert any(item[0] == "v210_canonical" and item[1].endswith("/canonical/") for item in survey.SOURCES)


def test_text_list_counts_s3_lines_without_downloading(tmp_path):
    path = tmp_path / "pt_all.txt"
    path.write_text(
        "s3://ttsingnorth/lisi/a.pt\n"
        "s3://ttsingnorth/lisi/b.abc\n"
        "local.wav\n",
        encoding="utf-8",
    )
    found = survey.survey_text(path, lambda uri: uri.endswith(".abc"), 2)
    assert found["lines"] == 3
    assert found["kinds"]["s3"] == 2
    assert found["kinds"][".wav"] == 1
    assert found["probed"][0].endswith("exists=False")
    assert found["probed"][1].endswith("exists=True")
