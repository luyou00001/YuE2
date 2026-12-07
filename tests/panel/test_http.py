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
    stamp = server.static_stamp()
    status, headers, body = get(f"{base}/static/panel.js?v={stamp}")
    assert status == 200 and "immutable" in headers["Cache-Control"] and b"refresh" in body
    status, headers, _ = get(base + "/static/panel.css")
    assert headers["Content-Type"].startswith("text/css")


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


@pytest.mark.parametrize("path", ["/static/../server.py", "/static/nope.js", "/audio/x", "/api/reply/abc", "/nothing"])
def test_unknown_paths_404(base, path):
    with pytest.raises(urllib.error.HTTPError) as err:
        get(base + path)
    assert err.value.code == 404
