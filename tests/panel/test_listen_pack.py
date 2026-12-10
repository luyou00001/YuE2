"""The training listen page can pack the mp3s it is showing."""
from panelapp import listen


def test_zip_contains_only_song_mp3s(tmp_path):
    song = tmp_path / "01_suno_cn_000001_0"
    song.mkdir()
    (song / "base.mp3").write_bytes(b"aaa")
    (song / "s500.mp3").write_bytes(b"bbb")
    (song / "notes.txt").write_text("no", encoding="utf-8")
    other = tmp_path / "not-a-song"
    other.mkdir()
    (other / "base.mp3").write_bytes(b"no")
    dest = tmp_path / "out.zip"
    assert listen.write_mp3_zip(tmp_path, dest) == 2
    import zipfile
    names = zipfile.ZipFile(dest).namelist()
    assert names == ["01_suno_cn_000001_0/base.mp3", "01_suno_cn_000001_0/s500.mp3"]
