"""The 數據報告 button: one request makes every machine run the data report, the panel joins the answers."""
import time

from panelapp import diag, fleet, machines, server


def make_song(root, ident, rel="batch_00000/batch_00000", kinds=True):
    files = {"audio": [".mp3", ".flac", ".ok"], "prompt": [".json"], "abc": [".abc"],
             "token": [".semantic.npy", ".abc_tokens.npy", ".prefix.npy"], "latent": [".npy"], "meta": [".result.json"]}
    for kind, suffixes in files.items():
        for suffix in suffixes:
            if not kinds and kind == "latent":
                continue
            folder = root / kind / rel
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{ident}{suffix}").write_bytes(b"x" * 50)


def test_data_report_text_counts_songs(data_dir):
    root = data_dir / "yue2_retrain"
    make_song(root, "suno_en_000001_0")
    make_song(root, "suno_en_000002_0", kinds=False)
    text = diag.data_report_text()
    assert "有 .ok 完成標記的歌：2 首" in text and "檔案齊全" in text and "：1 首" in text
    assert "batch_00000/batch_00000: suno_en_000001_0 suno_en_000002_0" in text


def test_data_mode_end_to_end_on_this_machine(data_dir, monkeypatch):
    make_song(data_dir / "yue2_retrain", "suno_cn_000009_0")
    monkeypatch.setattr(machines, "machine_id", lambda: "node-1")
    monkeypatch.setattr(machines, "machine_catalog", lambda: [{"id": "node-1", "label": "one", "name": "one", "port": "1"}])
    monkeypatch.setattr(fleet, "retrain_rows", lambda: [{"id": "node-1", "label": "one", "name": "one"}])
    monkeypatch.setattr(machines, "remote_snapshots", lambda: [])
    code, payload = diag.start_diag("data")
    assert code == 202
    for _ in range(100):
        if (diag.panel_path("diag.txt")).is_file():
            break
        time.sleep(0.1)
    view = diag.diag_view()
    assert view["done"] and view["ready"] == ["one"]
    assert view["text"].startswith("YuE2 V100 數據報告") and "suno_cn_000009_0" in view["text"]


def test_unknown_mode_falls_back_to_short(monkeypatch):
    monkeypatch.setattr(diag, "diag_targets", lambda: [])
    assert diag.start_diag("nonsense")[0] == 409


def test_button_only_on_v100(standalone):
    assert 'data-diag="data"' not in diag.diag_block()


def test_button_present_on_v100():
    assert 'data-diag="data"' in diag.diag_block()
    assert "mode=" in (server.STATIC_DIR / "panel.js").read_text(encoding="utf-8")


def test_old_panel_answer_is_not_taken_as_a_data_report(monkeypatch):
    monkeypatch.setattr(machines, "machine_id", lambda: "node-1")
    row = {"id": "node-2", "label": "two", "name": "two"}
    monkeypatch.setattr(machines, "remote_snapshots", lambda: [])
    diag.DIAG.update(stamp="S", mode="data", at=0.0, machines=[row], got={}, errors={})
    monkeypatch.setattr(diag, "diag_fetch", lambda r, s: "request S\ncollected x\n【摘要】機器 two\n")
    view = diag.diag_view()
    assert view["waiting"] == ["two"] and "舊程式" in view["text"]


def test_snapshot_line_says_how_old_and_which_version():
    from datetime import datetime
    snap = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "job": "idle", "gpus": [], "retrain": {},
            "panel": {"head": "abc1234", "since": "2026-12-07 15:40:00", "python": "3.9.2"}}
    line = diag.snapshot_line(snap)
    assert "秒前" in line and "abc1234" in line and "Python 3.9.2" in line
    snap.pop("panel")
    assert "舊程式" in diag.snapshot_line(snap)


class FakeMox:
    """A tiny stand-in for moxing: one request file, copy and remove can be made to fail."""
    def __init__(self, data_dir):
        self.root = data_dir
        self.files = {}
        self.fail_upload = False
        self.removed = []
        self.file = self

    def exists(self, uri):
        return uri in self.files

    def copy(self, src, dst):
        if dst.endswith("diag.txt") and self.fail_upload:
            raise OSError("obs down")
        if src.startswith("obs://"):
            open(dst, "w", encoding="utf-8").write(self.files[src])
        else:
            self.files[dst] = open(src, encoding="utf-8").read()

    def remove(self, uri):
        self.removed.append(uri)
        self.files.pop(uri, None)


def serve_with(monkeypatch, data_dir, fake):
    import json
    import sys
    monkeypatch.setitem(sys.modules, "moxing", fake)
    monkeypatch.setattr(machines, "machine_id", lambda: "node-9")
    monkeypatch.setattr(machines, "OBS_MACHINES", "obs://m")
    monkeypatch.setattr(diag, "write_diag", lambda stamp, mode, note="": _write(data_dir, stamp))
    seen = diag.panel_path("diag_seen.txt")
    if seen.exists():
        seen.unlink()
    fake.files["obs://m/node-9/diag_request.json"] = json.dumps({"request": "S1", "mode": "data"})
    return seen


def _write(data_dir, stamp):
    path = data_dir / "yue2_panel" / "diag.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"request {stamp}\ncollected x\nbody\n", encoding="utf-8")
    return path


def test_failed_upload_keeps_the_request_for_a_retry(data_dir, monkeypatch):
    fake = FakeMox(data_dir)
    seen = serve_with(monkeypatch, data_dir, fake)
    fake.fail_upload = True
    diag.serve_diag_request()
    assert not seen.exists() and "obs://m/node-9/diag_request.json" in fake.files
    assert "上傳答案" in diag.system.service_info()["error"]
    fake.fail_upload = False
    diag.serve_diag_request()
    assert seen.read_text() == "S1" and "obs://m/node-9/diag.txt" in fake.files
    assert fake.removed == ["obs://m/node-9/diag_request.json"]
    assert diag.system.service_info()["error"] == ""


def test_hung_obs_call_is_reported_not_waited_for(data_dir, monkeypatch):
    fake = FakeMox(data_dir)
    serve_with(monkeypatch, data_dir, fake)
    monkeypatch.setattr(diag.system, "with_timeout", lambda seconds, func, *args: (None, f"超過 {seconds} 秒沒有回應"))
    diag.serve_diag_request()
    assert "查有沒有請求" in diag.system.service_info()["error"]


def test_status_line_shows_a_stuck_service():
    from datetime import datetime
    snap = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "job": "idle", "gpus": [], "retrain": {},
            "panel": {"head": "h", "since": "s", "python": "3.9",
                      "diag": {"stage": "上傳答案", "busy_s": 90, "error": "", "error_at": "", "last_stamp": "S1", "last_done": ""}}}
    line = diag.snapshot_line(snap)
    assert "卡在「上傳答案」已 90 秒" in line and "S1" in line
