"""The V100 training button starts one process per selected GPU and reads progress files."""
import json
import os

import pytest

from panelapp import jobs, progress
from panelapp.config import CURRENT, LOCK


def test_run_catalog_lists_saved_steps(tmp_path, monkeypatch):
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "full-20261209-183358"
    (folder / "tb").mkdir(parents=True)
    (folder / "adapter_step001000.pt").write_bytes(b"")
    (folder / "progress.json").write_text("{}", encoding="utf-8")
    (folder / "tb" / "train_config.json").write_text(json.dumps({"EPOCHS": 10, "RANK": 8}), encoding="utf-8")
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    run = progress.train_view()["runs"][0]
    assert run["ckpts"] == [{"step": 1000, "file": "adapter_step001000.pt"}]
    assert run["config"]["EPOCHS"] == 10 and run["config"]["RANK"] == 8


def test_base_inventory_lists_a_merged_directory(tmp_path, monkeypatch):
    merged = tmp_path / "yue2_ckpts" / "llm-suno12w" / "merged-step005501"
    merged.mkdir(parents=True)
    (merged / "config.json").write_text("{}", encoding="utf-8")
    (merged / "merge_info.json").write_text("{}", encoding="utf-8")
    canonical = tmp_path / "yue2_ckpts" / "llm-v9code-l2-merged"
    canonical.mkdir(parents=True)
    (canonical / "config.json").write_text("{}", encoding="utf-8")
    (canonical / "merge_info.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    found = progress.base_inventory()
    assert found["merged"] is True and found["original"] is False
    assert found["merged_dirs"] == [{
        "id": "ckpt|llm-suno12w/merged-step005501",
        "label": "llm-suno12w/merged-step005501",
        "source": "",
        "step": None,
    }]


def test_train_form_keeps_lora_rank_apart_from_the_process_index():
    updates = jobs.train_env_updates({
        "epochs": 10, "accum": 16, "micro": 2, "eval_every": 1000, "rank": 8, "save_best": False,
        "holdout": 500, "save_every": 500,
    })
    assert updates["YUE2_EPOCHS"] == "10" and updates["YUE2_ACCUM"] == "16"
    assert updates["YUE2_MICRO"] == "2" and updates["YUE2_EVAL_EVERY"] == "1000"
    assert updates["YUE2_LORA_RANK"] == "8" and updates["YUE2_SAVE_BEST"] == "0"
    assert updates["YUE2_HOLDOUT"] == "500" and updates["YUE2_SAVE_EVERY"] == "500"
    assert "YUE2_RANK" not in updates and "YUE2_DIST_RANK" not in updates


def test_train_output_must_stay_inside_checkpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    assert jobs.resolve_train_out("runs/a", "full") == (tmp_path / "yue2_ckpts" / "runs" / "a").resolve()
    stamped = jobs.resolve_train_out("", "full")
    assert stamped.parent == (tmp_path / "yue2_ckpts" / "llm-suno12w").resolve()
    assert len(stamped.name) == len("full-20261209-172600") and stamped.name.startswith("full-")
    with pytest.raises(ValueError):
        jobs.resolve_train_out("/tmp/elsewhere", "full")
    base = tmp_path / "yue2_ckpts" / "llm-v9code-l2-merged"
    base.mkdir(parents=True)
    (base / "config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        jobs.resolve_train_out(str(base), "full")


def test_nan_train_loss_becomes_null(tmp_path, monkeypatch):
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "full-nan"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text(
        '{"metrics": {"step": 3, "total": 10, "loss": NaN, "step_s": 2, "last_s": NaN}}', encoding="utf-8")
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    row = progress.train_view()["rows"][0]
    assert row["loss"] is None and row["last_s"] is None and row["step"] == 3


def test_saved_step_with_the_lowest_holdout_is_best(tmp_path, monkeypatch):
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "full-run"
    (folder / "tb").mkdir(parents=True)
    (folder / "adapter_step000500.pt").write_bytes(b"")
    (folder / "adapter_step000501.pt").write_bytes(b"")
    (folder / "progress.json").write_text(json.dumps({"metrics": {"step": 2, "total": 4, "loss": 1}}), encoding="utf-8")
    (folder / "tb" / "curve.jsonl").write_text(
        '{"step":500,"holdout/loss":3.2}\n{"step":1000,"holdout/loss":3.5}\n', encoding="utf-8")
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    ckpts = progress.train_view()["rows"][0]["ckpts"]
    by_step = {item["step"]: item for item in ckpts}
    assert by_step[500]["best"] is True and by_step[501]["best"] is False
    assert by_step[501]["holdout"] == 3.2


def test_listen_page_orders_base_then_steps(tmp_path):
    from panelapp import listen
    (tmp_path / "manifest.json").write_text(json.dumps({
        "tracks": ["s1000", "s500", "base"],
        "models": [
            {"key": "s1000", "name": "step 1000"},
            {"key": "s500", "name": "step 500"},
            {"key": "base", "name": "合併 L2 基模"},
        ],
        "songs": [{"order": 1, "id": "suno_cn_001406_0"}],
    }), encoding="utf-8")
    data = listen.collect(tmp_path)
    assert [item["key"] for item in data["songs"][0]["tracks"]] == ["base", "s500", "s1000"]


def test_listen_pieces_use_every_selected_gpu():
    pieces = jobs.listen_pieces(["adapter_step000500.pt", "adapter_step001000.pt"], 2)
    assert pieces == [
        "0:base", "0:adapter_step000500.pt", "0:adapter_step001000.pt",
        "1:base", "1:adapter_step000500.pt", "1:adapter_step001000.pt",
    ]
    assigned = jobs.assign_listen(pieces, list(range(8)))
    used = [gpu for gpu, items in assigned.items() if items]
    assert used == [0, 1, 2, 3, 4, 5]
    assert assigned[0] == ["0:base"]
    assert assigned[6] == []


def test_checkpoints_are_spread_across_gpus():
    assigned = jobs.assign_checkpoints(["adapter_step000500.pt", "adapter_step001000.pt"], [0, 1])
    assert assigned[0] == ["adapter_step000500.pt"]
    assert assigned[1] == ["adapter_step001000.pt"]


def test_train_listen_uses_one_gpu(tmp_path, monkeypatch):
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "full-run"
    folder.mkdir(parents=True)
    (folder / "adapter_step000500.pt").write_bytes(b"")
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(jobs.procs, "train_pids", lambda: [])
    monkeypatch.setattr(jobs.procs, "listen_pids", lambda: [])
    launched = []

    class Proc:
        pid = 5151
        returncode = 0

        def wait(self):
            return 0

    monkeypatch.setattr(jobs.subprocess, "Popen", lambda cmd, **kwargs: launched.append(kwargs["env"]) or Proc())
    monkeypatch.setattr(jobs.threading, "Thread", lambda *args, **kwargs: type("T", (), {"start": lambda self: None})())
    with LOCK:
        CURRENT["job"] = None
    code, payload = jobs.start_train_listen(str(folder), "adapter_step000500.pt", 0)
    assert code == 202, payload
    assert launched[0]["YUE2_STEPS"] == "adapter_step000500.pt"
    assert launched[0]["YUE2_WORK"] == "0:base,0:adapter_step000500.pt,1:base,1:adapter_step000500.pt"
    assert launched[0]["CUDA_VISIBLE_DEVICES"] == "0"
    with LOCK:
        CURRENT["job"] = None
        CURRENT["proc"] = None
        CURRENT["pid"] = None


def test_train_banner_lists_the_launch():
    text = jobs.train_banner({
        "YUE2_ACCUM": "16", "YUE2_MICRO": "2", "YUE2_MODEL": "/cache/m", "CUDA_VISIBLE_DEVICES": "0",
    }, [0, 3])
    assert "YUE2_ACCUM=16" in text and "YUE2_MICRO=2" in text
    assert "python public/h200_llm_train.py" in text and "# gpus 0 3" in text


def test_cuda_env_drops_the_compat_library():
    env = jobs.cuda_launch_env({"LD_LIBRARY_PATH": "/usr/local/cuda/compat:/usr/local/cuda/lib64:/usr/lib64", "LD_PRELOAD": ""})
    assert "compat" not in env["LD_LIBRARY_PATH"]
    assert "/usr/local/cuda/lib64" not in env["LD_LIBRARY_PATH"].split(":")


def test_remote_machine_is_sent_the_parameters(monkeypatch):
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(jobs.machines, "machine_id", lambda: "local")
    sent = []
    monkeypatch.setattr(jobs.fleet, "send_remote_command", lambda action, job, machine, extra=None: sent.append(extra) or (202, {}))
    code, _payload = jobs.start_train("full", [1], "base", machine="node-9", params={"epochs": 3, "rank": 32})
    assert code == 202
    assert sent[0]["params"]["epochs"] == 3 and sent[0]["gpus"] == [1]


def test_train_progress_row(tmp_path, monkeypatch):
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "smoke"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text(json.dumps({
        "metrics": {"step": 1, "total": 2, "loss": 3.5, "step_s": 3, "last_s": 12.5, "epoch": 1, "usable": 6, "batch": 8},
    }), encoding="utf-8")
    older = tmp_path / "yue2_ckpts" / "llm-suno12w" / "earlier"
    older.mkdir(parents=True)
    (older / "progress.json").write_text(json.dumps({
        "metrics": {"step": 4, "total": 9, "loss": 9.0, "step_s": 1},
    }), encoding="utf-8")
    os.utime(older / "progress.json", (1, 1))
    os.utime(folder / "progress.json", (2, 2))
    finished = tmp_path / "yue2_ckpts" / "llm-suno12w" / "old"
    finished.mkdir()
    (finished / "progress.json").write_text(json.dumps({"metrics": {"step": 2, "total": 2, "done": True}}), encoding="utf-8")
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    rows = progress.train_view()["rows"]
    assert len(rows) == 1
    row = rows[0]
    assert row["step"] == 1 and row["total"] == 2 and row["usable"] == 6 and row["batch"] == 8
    assert row["loss"] == 3.5 and row["eta"] and row["last_s"] == 12.5
    assert row["out"] == str(folder)
    curve = folder / "tb" / "curve.jsonl"
    curve.parent.mkdir()
    curve.write_text('{"step":1,"train/loss":3.7}\n{"step":2,"holdout/loss":4.1}\n', encoding="utf-8")
    curves = progress.train_view()["rows"][0]["curves"]
    assert curves[0]["train/loss"] == 3.7 and curves[1]["holdout/loss"] == 4.1
    packed = folder / "tb" / "curve.jsonl"
    lines = [json.dumps({"step": i, "train/loss": 3.0, "train/lr": 0.0001, "train/grad_norm": 1.2}) for i in range(300)]
    lines.append(json.dumps({"step": 17, "holdout/loss": 4.1, "holdout/c0_500": 4.4}))
    packed.write_text("\n".join(lines) + "\n", encoding="utf-8")
    kept = progress.train_view()["rows"][0]["curves"]
    assert any(item.get("holdout/loss") == 4.1 for item in kept)
    assert any(item.get("train/grad_norm") == 1.2 for item in kept)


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
        launched.append((
            kwargs["env"]["YUE2_TRAIN_GPU"], kwargs["env"]["YUE2_DIST_RANK"], kwargs["env"]["YUE2_WORLD"],
            kwargs["env"]["YUE2_CKPT"], kwargs["env"].get("YUE2_LORA_RANK"), "YUE2_RANK" in kwargs["env"]))
        return Proc()

    monkeypatch.setattr(jobs.subprocess, "Popen", popen)
    monkeypatch.setattr(jobs.threading, "Thread", lambda *args, **kwargs: type("T", (), {"start": lambda self: None})())
    with LOCK:
        CURRENT["job"] = None
    code, payload = jobs.start_train("smoke", [4, 0], "merged", params={"rank": 32, "out": "runs/a"})
    assert code == 202, payload
    assert [item[0] for item in launched] == ["0", "4"]
    assert [item[1] for item in launched] == ["0", "1"]
    assert launched[0][2] == "2" and launched[0][3] == launched[1][3]
    assert str(launched[0][3]).endswith("runs/a")
    assert launched[0][4] == "32" and launched[0][5] is False
    with LOCK:
        CURRENT["job"] = None
        CURRENT["proc"] = None
        CURRENT["pid"] = None
