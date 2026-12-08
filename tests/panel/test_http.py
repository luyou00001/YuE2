"""The real HTTP handler on a throw-away port."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from panelapp import server


@pytest.fixture
def base():
    httpd = server.PanelServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=20) as response:
        return response.status, response.headers, response.read()


def test_pages_and_assets(base):
    status, _headers, body = get(base + "/")
    assert status == 200 and b"/static/panel.js?v=" in body
    assert b'href="/review"' in body and b'href="/listen"' in body
    stamp = server.static_stamp()
    status, headers, body = get(f"{base}/static/panel.js?v={stamp}")
    assert status == 200 and "immutable" in headers["Cache-Control"] and b"refresh" in body
    status, headers, _ = get(base + "/static/panel.css")
    assert headers["Content-Type"].startswith("text/css")


def test_review_and_listen_routes(base):
    status, _headers, body = get(base + "/review")
    assert status == 200 and "重訓".encode() in body
    status, _headers, body = get(base + "/listen")
    assert status == 200 and "聽感對照".encode() in body


def test_status_json_is_small(base):
    status, _h, body = get(base + "/api/status?tree=x&wl=y")
    data = json.loads(body)
    assert status == 200 and "machines" in data and "replies" not in data
    assert len(body) < 120_000


def test_reply_api(base):
    _s, _h, body = get(base + "/api/replies")
    data = json.loads(body)
    assert data["times"] and data["latest_html"]
    _s, _h, body = get(base + "/api/reply/0")
    assert "html" in json.loads(body)


def test_suno_zip_downloads_when_present(base, tmp_path, monkeypatch):
    archive = tmp_path / "yue2_suno_check.zip"
    archive.write_bytes(b"PK\x03\x04suno")
    monkeypatch.setattr(server.listen, "suno_pack", lambda: archive)
    status, headers, body = get(base + "/suno-check/pack.zip")
    assert status == 200 and headers["Content-Type"] == "application/zip"
    assert body == b"PK\x03\x04suno"


def test_audio_zip_downloads_when_present(base, tmp_path, monkeypatch):
    archive = tmp_path / "yue2_review_pack.zip"
    archive.write_bytes(b"PK\x03\x04test-zip")
    monkeypatch.setattr(server.review, "pack_zip", lambda: archive)
    status, headers, body = get(base + "/review/pack.zip")
    assert status == 200 and headers["Content-Type"] == "application/zip"
    assert "yue2_review_pack.zip" in headers["Content-Disposition"]
    assert body == b"PK\x03\x04test-zip"


@pytest.mark.parametrize("path", ["/static/../server.py", "/static/nope.js", "/audio/x", "/api/reply/abc", "/nothing",
                                   "/review/pack.zip"])
def test_unknown_paths_404(base, path):
    with pytest.raises(urllib.error.HTTPError) as err:
        get(base + path)
    assert err.value.code == 404
