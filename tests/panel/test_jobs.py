"""Process lookup from one ps snapshot, and the copy-everywhere button's fan-out."""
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
