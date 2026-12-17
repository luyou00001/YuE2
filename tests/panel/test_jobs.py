"""Process lookup from one ps snapshot, and the copy-everywhere button's fan-out."""
import time
from pathlib import Path

from panelapp import jobs, machines, procs, system


def test_named_pids_uses_one_snapshot(monkeypatch):
    calls = []
    monkeypatch.setattr(system, "process_table", lambda age=1.5: calls.append(age) or [
        (11, "python public/yue2_retrain.py --machine 0"), (13, "bash")])
    assert procs.retrain_pids() == [11]
    assert procs.pids_for("copy_yue2_files") == []
    assert procs.pids_for("nope") == []
    assert procs.named_pids("yue2_retrain", fresh=True) == [11] and calls[-1] == 0.0


def test_observed_job_prefers_running_one(monkeypatch):
    monkeypatch.setattr(system, "process_table", lambda age=1.5: [(5, "python public/yue2_retrain.py")])
    assert procs.observed_job() == "retrain_50k"


def test_copy_all_fans_out(monkeypatch):
    rows = [{"id": "node-1", "label": "a", "name": "a"}, {"id": "node-2", "label": "b", "name": "b"},
            {"id": "node-3", "label": "c", "name": "c"}]
    monkeypatch.setattr(machines, "machine_catalog", lambda: rows)
    monkeypatch.setattr(machines, "machine_id", lambda: "node-1")
    sent = []
    monkeypatch.setattr(jobs, "start_copy_local", lambda: (202, {"started": "copy_yue2_files"}))

    def fake_send(action, job, machine, extra=None):
        sent.append((action, job, machine))
        return (502, {"error": "obs down"}) if machine == "node-3" else (202, {})

    monkeypatch.setattr(jobs.fleet, "send_remote_command", fake_send)
    code, payload = jobs.fan_copy_all()
    assert code == 202
    assert sent == [("start", "copy_yue2_files", "node-2"), ("start", "copy_yue2_files", "node-3")]
    assert payload["machines"] == ["a", "b"] and "c（obs down）" in payload["failed"]


def test_copy_all_refused_on_h200(standalone):
    code, payload = jobs.fan_copy_all()
    assert code == 409


def test_unknown_job_is_404():
    assert jobs.start_job("transcribe7")[0] == 404
    assert jobs.rerun_job("h200_demo")[0] == 404


def test_closed_jobs_are_unknown(monkeypatch):
    for job in ("sheetsage_12w", "semantic_12w"):
        assert jobs.start_job(job)[0] == 404
        assert jobs.rerun_job(job)[0] == 404
    assert not hasattr(procs, "sheetsage_pids") and not hasattr(procs, "semantic_pids")


def test_lisi_pkgs_go_to_the_checked_machines(monkeypatch):
    rows = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(jobs.fleet, "retrain_rows", lambda: rows)
    monkeypatch.setattr(machines, "machine_id", lambda: "a")
    seen = []
    monkeypatch.setattr(jobs, "start_lisi_pkgs_local", lambda: seen.append("local") or (202, {}))
    monkeypatch.setattr(jobs.fleet, "send_remote_command", lambda action, job, machine, extra=None: seen.append((job, machine)) or (202, {}))
    code, payload = jobs.install_lisi_pkgs(["b", "a"])
    assert code == 202
    assert seen == ["local", ("lisi_pkgs", "b")]
    assert "mir_eval" in payload["note"]
    script = (Path(__file__).resolve().parents[2] / "public" / "install_lisi_pkgs.sh").read_text(encoding="utf-8")
    assert "PyTorch-2.0.0/bin/python" in script
    assert "mir_eval==0.8.2" in script and "pretty_midi==0.2.10" in script and "mido==1.3.3" in script
    assert "torch==" not in script


def test_lisi_extract_uses_the_same_machine_split(monkeypatch):
    rows = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}, {"id": "c", "name": "C"}]
    monkeypatch.setattr(jobs.fleet, "retrain_rows", lambda: rows)
    monkeypatch.setattr(machines, "machine_id", lambda: "a")
    seen = []
    monkeypatch.setattr(jobs, "apply_lisi_local", lambda action, shard, shards: seen.append(("local", action, shard, shards)) or (202, {}))
    monkeypatch.setattr(jobs.fleet, "send_remote_command", lambda action, job, machine, extra=None: seen.append((job, machine, extra)) or (202, {}))
    code, payload = jobs.route_lisi("start", chosen=["c", "a"])
    assert code == 202
    assert seen == [("local", "start", 0, 2), ("lisi_abc_v9", "c", {"shard": 1, "shards": 2})]
    assert "2 台" in payload["note"]


def test_extract_progress_is_per_gpu(tmp_path):
    from panelapp import gpuview, progress
    folder = tmp_path / "worker_progress"
    folder.mkdir()
    (folder / "gpu0-1.json").write_text('{"done": 2, "skip": 1, "fail": 0, "total": 10}', encoding="utf-8")
    (folder / "gpu0-2.json").write_text('{"done": 3, "skip": 0, "fail": 1, "total": 10}', encoding="utf-8")
    (folder / "gpu1-3.json").write_text('{"done": 4, "skip": 0, "fail": 0, "total": 9}', encoding="utf-8")
    rows = progress.lisi_gpu_rows(folder)
    assert rows[0] == {"gpu": 0, "done": 6, "failed": 1, "total": 10}
    assert rows[1]["done"] == 4
    html = gpuview.render_gpu_progress(
        [{"index": 0}, {"index": 1}], {"gpus": rows}, {}, "提取")
    assert "提取 6 / 10　60.0%" in html and "提取 4 / 9　44.4%" in html
    assert "生成" not in html


def test_lisi_progress_keeps_each_process(tmp_path):
    from panelapp import progress
    folder = tmp_path / "worker_progress"
    folder.mkdir()
    (folder / "gpu0-1.json").write_text('{"done": 3, "skip": 1, "fail": 2}', encoding="utf-8")
    (folder / "gpu0-2.json").write_text('{"done": 4, "skip": 0, "fail": 0}', encoding="utf-8")
    found = progress.lisi_local(folder)
    assert found["done"] == 8
    assert found["skip"] == 1
    assert found["failed"] == 2
    assert found["total"] == progress.LISI_TOTAL


def test_chosen_machines_are_renumbered(monkeypatch):
    rows = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}, {"id": "c", "name": "C"}]
    monkeypatch.setattr(jobs.fleet, "retrain_rows", lambda: rows)
    monkeypatch.setattr(machines, "machine_id", lambda: "a")
    seen = []
    monkeypatch.setattr(jobs, "apply_retrain_local", lambda action, shard, shards: seen.append(("local", action, shard, shards)) or (202, {}))
    monkeypatch.setattr(jobs.fleet, "send_remote_command", lambda action, job, machine, extra=None: seen.append((machine, extra)) or (202, {}))
    code, payload = jobs.route_retrain("start", chosen=["c", "a"])
    assert code == 202
    assert seen == [("local", "start", 0, 2), ("c", {"shard": 1, "shards": 2})]
    assert "2 台" in payload["note"]
    named, full = jobs.retrain_targets(rows, machine="c")
    assert named == [(2, rows[2])] and full == 3


def test_upload_reaches_every_machine(monkeypatch):
    rows = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(jobs.fleet, "retrain_rows", lambda: rows)
    monkeypatch.setattr(machines, "machine_id", lambda: "a")
    seen = []
    monkeypatch.setattr(jobs, "start_upload_local", lambda shard: seen.append(("local", shard)) or (202, {}))
    monkeypatch.setattr(jobs.fleet, "send_remote_command", lambda action, job, machine, extra=None: seen.append((action, job, machine, extra)) or (202, {}))
    code, payload = jobs.upload_retrain()
    assert code == 202
    assert seen == [("local", 0), ("upload", "retrain_upload", "b", {"shard": 1})]
    assert payload["machines"] == ["A", "B"]


def test_done_ids_come_from_ok_markers(tmp_path, monkeypatch):
    audio = tmp_path / "yue2_retrain" / "audio" / "batch_00000" / "batch_00000"
    audio.mkdir(parents=True)
    (audio / "song_b.ok").write_text("ok", encoding="utf-8")
    (audio / "song_a.ok").write_text("ok", encoding="utf-8")
    (audio / "note.txt").write_text("no", encoding="utf-8")
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    assert jobs.done_ids_text() == "song_a\nsong_b"


def test_sync_code_can_run_on_another_machine(monkeypatch):
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(machines, "machine_id", lambda: "node-34178")
    monkeypatch.setattr(machines, "machine_catalog", lambda: [{"id": "node-34178"}, {"id": "node-36398"}])
    sent = []
    monkeypatch.setattr(jobs.fleet, "send_remote_command", lambda action, job, machine, extra=None: sent.append((job, machine)) or (202, {"note": "已送出"}))
    code, payload = jobs.start_sync_code("node-36398")
    assert code == 202, payload
    assert sent == [("sync_code_north", "node-36398")]


def test_cd_is_remembered(tmp_path, monkeypatch):
    from panelapp import config, procs
    from panelapp.config import CURRENT, LOCK
    repo = tmp_path / "YuE2"
    other = tmp_path / "elsewhere"
    repo.mkdir()
    other.mkdir()
    monkeypatch.setattr(config, "panel_path", lambda name: tmp_path / name)
    monkeypatch.setattr(procs, "ROOT", repo)
    procs.write_shell_cwd(repo)
    script = tmp_path / "cmd.sh"
    script.write_text("cd '" + str(other) + "'\n", encoding="utf-8")
    with LOCK:
        CURRENT["job"] = "panel_shell"
        CURRENT["log"] = "cwd-test.log"
        CURRENT["pid"] = None
        CURRENT["proc"] = None
    procs.run_shell("cwd-test.log", script)
    assert procs.read_shell_cwd() == other.resolve()
    with LOCK:
        CURRENT["job"] = None
        CURRENT["pid"] = None
        CURRENT["proc"] = None


def test_shell_rejects_empty_and_h200(standalone):
    assert jobs.start_shell("", "   ")[0] == 400
    assert jobs.start_shell("", "echo hi")[0] == 409


def test_shell_output_lands_in_the_panel_log(monkeypatch):
    from panelapp.config import CURRENT, LOCK, LOG_DIR
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(machines, "machine_id", lambda: "local")
    monkeypatch.setattr(jobs.fleet, "retrain_rows", lambda: [{"id": "local", "name": "here"}])
    with LOCK:
        CURRENT["job"] = None
        CURRENT["proc"] = None
        CURRENT["pid"] = None
    code, payload = jobs.start_shell("", "echo panel-shell-ok")
    assert code == 202
    log = LOG_DIR / payload["log"]
    text = ""
    cleared = False
    for _ in range(50):
        if log.is_file():
            text = log.read_text(encoding="utf-8")
        with LOCK:
            cleared = CURRENT["job"] is None
        if "panel-shell-ok" in text and cleared:
            break
        time.sleep(0.05)
    assert "echo panel-shell-ok" in text and "panel-shell-ok" in text
    assert cleared


def test_retrain_card_offers_upload_and_picks():
    from panelapp import views
    html = views.pipeline_view()
    assert html.count("上傳到 OBS") == 1
    assert html.count("收集已完成 id") == 1
    assert html.count('id="retrain-pick"') == 1
    assert html.count('id="retrain-bar"') == 1
    assert "生成進度" in html
    assert html.count('type="checkbox"') >= 1
    assert "lisi-pick" not in html
    assert "提取 ABC 和 v9" not in html
    page = views.lisi_page()
    assert 'id="lisi-pick"' in page
    assert "六台提取 240 萬 ABC 和 v9" in page
