"""The training monitor: runs come from the plan, numbers from `metrics` (or from the log for old runs)."""
import json

from panelapp import h200


def write_plan(root, runs):
    (root / "pipeline_plan.json").write_text(json.dumps({"reference_text": "ref", "runs": runs}), encoding="utf-8")


def test_metrics_row(tmp_path):
    write_plan(tmp_path, [{"name": "r1", "label": "R1 對照", "epochs": 4, "eval_every": 100}])
    metrics = {"step": 250, "total": 1000, "epoch": 1, "epochs": 4, "loss": 2.9, "lr": 1e-4, "skipped": 2, "step_s": 5.0,
               "elapsed": 1250.0, "base": 3.85, "latest": 3.0, "best": 2.99, "epoch_holdout": {"1": 3.01}, "done": False}
    (tmp_path / "progress_r1.json").write_text(json.dumps({"metrics": metrics}), encoding="utf-8")
    rows = h200.long_run_stats(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["label"] == "R1 對照" and row["pct"] == 25.0 and row["epoch"] == 1 and row["epochs"] == 4
    assert row["remain"] == 750 * 5.0  # step_s already includes evaluation time
    assert row["best"] == 2.99 and row["epoch_holdout"] == {"1": 3.01}


def test_done_row_is_complete(tmp_path):
    write_plan(tmp_path, [{"name": "r1", "epochs": 2}])
    metrics = {"step": 10, "total": 10, "epochs": 2, "step_s": 1.0, "done": True, "latest": 2.5, "best": 2.4}
    (tmp_path / "progress_r1.json").write_text(json.dumps({"metrics": metrics}), encoding="utf-8")
    row = h200.long_run_stats(tmp_path)[0]
    assert row["done"] and row["pct"] == 100.0 and row["remain"] == 0.0
    assert row["label"] == "r1"  # no label and no note: falls back to the name


def test_old_run_falls_back_to_log(tmp_path):
    write_plan(tmp_path, [{"name": "old", "label": "舊", "epochs": 8}])
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "train_old.log").write_text(
        "baseline holdout=3.8509 x=1\n"
        "step=5/100 loss=3.0000 lr=1.0e-04 gnorm=0.10 skipped=0 step_s=4.00 peak_gb=12.5\n"
        "step=10/100 loss=2.8000 lr=1.0e-04 gnorm=0.10 skipped=1 step_s=4.50 peak_gb=12.5\n"
        "eval step=10 holdout=3.1000 a=1\n"
        "saved_best step=10 holdout=3.1000\n",
        encoding="utf-8")
    row = h200.long_run_stats(tmp_path)[0]
    assert row["step"] == 10 and row["total"] == 100 and row["skipped"] == 1
    assert abs(row["step_s"] - 4.25) < 1e-9 and row["base"] == 3.8509 and row["best"] == 3.1


def test_run_without_files_is_skipped(tmp_path):
    write_plan(tmp_path, [{"name": "ghost"}])
    assert h200.long_run_stats(tmp_path) == []


def test_missing_plan_is_empty(tmp_path):
    assert h200.long_run_stats(tmp_path) == []
