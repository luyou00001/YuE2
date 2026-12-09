"""The V100 training button starts one process per selected GPU and reads progress files."""
import json

from panelapp import jobs, progress
from panelapp.config import CURRENT, LOCK


def test_train_progress_row(tmp_path, monkeypatch):
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "smoke" / "gpu0"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text(json.dumps({
        "metrics": {"step": 1, "total": 2, "loss": 3.5, "step_s": 3, "epoch": 1},
    }), encoding="utf-8")
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    row = progress.train_view()["rows"][0]
    assert row["gpu"] == "0" and row["step"] == 1 and row["total"] == 2
    assert row["loss"] == 3.5 and row["eta"]


def test_start_train_needs_the_merged_files(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    with LOCK:
        CURRENT["job"] = None
    code, payload = jobs.start_train("smoke", [0], "merged")
    assert code == 409 and "找不到基模" in payload["error"]


def test_start_train_one_process_per_gpu(tmp_path, monkeypatch):
    model = tmp_path / "yue2_ckpts" / "llm-v9code-l2-merged"
    model.mkdir(parents=True)
    (model / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(jobs.procs, "train_pids", lambda: [])
    launched = []

    class Proc:
        pid = 4242
        returncode = 0

        def wait(self):
            return 0

    def popen(cmd, **kwargs):
        launched.append((kwargs["env"]["YUE2_TRAIN_GPU"], kwargs["env"].get("YUE2_SMOKE"), kwargs["start_new_session"]))
        return Proc()

    monkeypatch.setattr(jobs.subprocess, "Popen", popen)
    monkeypatch.setattr(jobs.threading, "Thread", lambda *args, **kwargs: type("T", (), {"start": lambda self: None})())
    with LOCK:
        CURRENT["job"] = None
    code, payload = jobs.start_train("smoke", [4, 0], "merged")
    assert code == 202, payload
    assert launched == [("0", "1", True), ("4", "1", True)]
    with LOCK:
        CURRENT["job"] = None
        CURRENT["proc"] = None
        CURRENT["pid"] = None
