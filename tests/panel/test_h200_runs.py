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


def test_abc_v9_progress_bars_and_eta(tmp_path):
    h200.ABC_CACHE["logs"] = {}
    h200.ABC_CACHE["counts"] = {}
    h200.ABC_CACHE["total"] = None
    (tmp_path / "suno_12w.jsonl").write_text("\n".join(["{}"] * 100) + "\n", encoding="utf-8")
    abc = tmp_path / "suno_abc" / "batch_00000" / "batch_00000"
    v9 = tmp_path / "suno_v9" / "batch_00000" / "batch_00000"
    abc.mkdir(parents=True)
    v9.mkdir(parents=True)
    (abc / "suno_cn_000001_0.abc").write_text("X:1\n", encoding="utf-8")
    (v9 / "suno_cn_000001_0.npy").write_bytes(b"x")
    logs = tmp_path / "logs_abc_v9"
    logs.mkdir()
    (logs / "group4.log").write_text(
        "worker=0 gpu=4 assigned=50\n"
        "gpu=4 worker=0 done=1 skip=0 fail=0 abc_s=40.0 v9_s=2.0 song_s=42.0 elapsed_s=42 song=suno_cn_000001_0\n"
        "worker=1 gpu=4 assigned=50\n"
        "gpu=4 worker=1 done=1 skip=1 fail=1 abc_s=50.0 v9_s=1.0 song_s=60.0 elapsed_s=60 song=suno_cn_000001_1\n",
        encoding="utf-8")
    view = h200.abc_v9_view(tmp_path)
    assert view["summary"].startswith("ABC 1 / 100　v9 1 / 100")
    assert "GPU 4　處理 3 / 100" in view["html"]
    assert "失敗 1" in view["html"]
    assert "剩餘約" in view["summary"]
    again = h200.abc_v9_view(tmp_path)
    assert again["summary"] == view["summary"]


def test_missing_plan_is_empty(tmp_path):
    assert h200.long_run_stats(tmp_path) == []
