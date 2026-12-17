"""The listening page: manifest to page, file lookup, Range parsing and the served audio."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from panelapp import listen, server


def make_sets(root):
    folder = root / "01_suno_en_000001_0"
    folder.mkdir(parents=True)
    manifest = {
        "created": "2026-12-07 17:40:00", "epoch": "04", "tracks": ["suno", "base", "l2"],
        "songs": [{"order": 1, "id": "suno_en_000001_0", "codes": 100, "style": "Pop, Upbeat"}],
        "models": [{"key": "l2", "name": "L2", "holdout": 2.95, "baseline": 3.85, "epochs": 8, "note": "rank 32"}],
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "suno.mp3").write_bytes(bytes(range(256)) * 4)
    (folder / "l2.json").write_text(json.dumps({"seconds": 12.4, "truncated": True}), encoding="utf-8")
    return folder


def test_placed_pack_wins_over_the_repo(tmp_path, monkeypatch):
    placed = tmp_path / "placed"
    placed.mkdir()
    (placed / "manifest.json").write_text("{}", encoding="utf-8")
    repo = tmp_path / "repo" / "01_song"
    repo.mkdir(parents=True)
    (repo.parent / "manifest.json").write_text("{}", encoding="utf-8")
    (repo / "suno.mp3").write_bytes(b"ID3")
    monkeypatch.setattr(listen, "placed_sets", lambda: placed)
    monkeypatch.setattr(listen, "repo_sets", lambda: repo.parent)
    assert listen.sets_dir() == placed


def test_repo_without_mp3_does_not_hide_generated_audio(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "manifest.json").write_text("{}", encoding="utf-8")
    generated = tmp_path / "yue2_listen" / "sets"
    generated.mkdir(parents=True)
    (generated / "manifest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(listen, "data_root", lambda: tmp_path)
    monkeypatch.setattr(listen, "repo_sets", lambda: repo)
    assert listen.sets_dir() == generated


def test_page_without_audio_names_the_unpack_path(tmp_path, monkeypatch):
    folder = tmp_path / "01_suno_en_000001_0"
    folder.mkdir()
    (tmp_path / "manifest.json").write_text(json.dumps({
        "created": "2026-12-08 09:50:00", "tracks": ["suno"],
        "songs": [{"order": 1, "id": "suno_en_000001_0", "style": "Pop"}], "models": [],
    }), encoding="utf-8")
    monkeypatch.setattr(listen, "placed_sets", lambda: tmp_path / "yue2_review" / "sets")
    page = listen.page_html(tmp_path)
    assert "yue2_review/sets" in page and "音頻不在 git" in page
    assert page.count("<audio") == 0


def test_suno_page_uses_its_own_audio_prefix(tmp_path):
    make_sets(tmp_path)
    (tmp_path / "loss.json").write_text(json.dumps({"songs": 100, "base": 4.1, "l2": 3.4}), encoding="utf-8")
    page = listen.page_html(tmp_path, "/suno-check/file")
    assert "/suno-check/file/01_suno_en_000001_0/suno.mp3" in page
    assert "/listen/file/" not in page
    assert "原版基模 loss 4.100" in page and "L2 3.400" in page


def test_sets_dir_prefers_the_repo_copy(tmp_path, monkeypatch):
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(listen, "repo_sets", lambda: tmp_path)
    assert listen.sets_dir() == tmp_path


def test_sets_dir_falls_back_without_a_repo_copy(tmp_path, monkeypatch):
    from panelapp.config import data_root
    monkeypatch.setattr(listen, "repo_sets", lambda: tmp_path / "missing")
    assert listen.sets_dir() == data_root() / "yue2_listen" / "sets"


def test_missing_manifest_shows_hint(tmp_path):
    assert listen.collect(tmp_path) is None
    assert "還沒有對照音頻" in listen.page_html(tmp_path)


def test_page_lists_ready_and_pending_tracks(tmp_path):
    make_sets(tmp_path)
    page = listen.page_html(tmp_path)
    assert "/listen/file/01_suno_en_000001_0/suno.mp3" in page
    assert page.count("<audio") == 1 and 'class="spec"' in page and ">播放</button>" in page
    assert page.count("還沒生成") == 2 and "點波形" in page
    assert "留出集 loss 2.950" in page and "1/3 軌" in page and "Pop, Upbeat" in page
    assert 'href="/listen/pack.zip"' in page and "批量下載全部 mp3" in page
    assert page.index("批量下載全部 mp3") < page.index("</header>")
    infer = listen.page_html(tmp_path, "/infer-listen/file/demo-run", "推理對聽")
    assert 'href="/infer-listen/pack.zip?run=demo-run"' in infer
    assert infer.index("批量下載全部 mp3") < infer.index("</header>")
    (tmp_path / "spec.json").write_text(json.dumps({"songs": [{
        "id": "suno_en_000001_0", "lyrics": "第一行\n第二行",
    }]}), encoding="utf-8")
    shown = listen.page_html(tmp_path)
    assert '<p class="lyric-line">第一行</p><p class="lyric-line">第二行</p>' in shown
    assert 'class="lyric-col"' in shown and "song-head" not in shown
    play, _, side = shown.partition('class="lyric-col"')
    assert "suno_en_000001_0" in play and "第一行" not in play and "第一行" in side


def test_baseline_may_be_a_dict(tmp_path):
    make_sets(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    manifest["models"][0]["baseline"] = {"all": 3.8509, "end": 3.26}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert "未重訓 3.851" in listen.page_html(tmp_path)


def test_resolve_file_only_serves_expected_names(tmp_path):
    make_sets(tmp_path)
    assert listen.resolve_file("01_suno_en_000001_0", "suno.mp3", tmp_path) is not None
    assert listen.resolve_file("01_suno_en_000001_0", "base.mp3", tmp_path) is None
    for folder, name in (("..", "suno.mp3"), ("01_suno_en_000001_0", "../manifest.json"),
                         ("01_suno_en_000001_0", "manifest.json")):
        assert listen.resolve_file(folder, name, tmp_path) is None


@pytest.mark.parametrize("header,expected", [
    ("", None), ("bytes=0-9", (0, 9)), ("bytes=10-", (10, 99)), ("bytes=-20", (80, 99)),
    ("bytes=50-5000", (50, 99)), ("bytes=200-", False), ("bytes=-0", False), ("items=1-2", None),
])
def test_parse_range(header, expected):
    assert listen.parse_range(header, 100) == expected


@pytest.fixture
def base(tmp_path, monkeypatch):
    make_sets(tmp_path)
    monkeypatch.setattr(listen, "sets_dir", lambda: tmp_path)
    httpd = server.PanelServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def fetch(url, headers=None):
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.status, response.headers, response.read()


def test_served_page_and_audio_ranges(base):
    status, _h, body = fetch(base + "/listen")
    assert status == 200 and b"suno.mp3" in body
    url = base + "/listen/file/01_suno_en_000001_0/suno.mp3"
    status, headers, body = fetch(url)
    assert status == 200 and headers["Accept-Ranges"] == "bytes" and headers["Content-Type"] == "audio/mpeg"
    assert len(body) == 1024
    status, headers, body = fetch(url, {"Range": "bytes=10-19"})
    assert status == 206 and headers["Content-Range"] == "bytes 10-19/1024" and body == bytes(range(10, 20))
    with pytest.raises(urllib.error.HTTPError) as err:
        fetch(url, {"Range": "bytes=5000-"})
    assert err.value.code == 416
    with pytest.raises(urllib.error.HTTPError) as err:
        fetch(base + "/listen/file/01_suno_en_000001_0/missing.mp3")
    assert err.value.code == 404
