"""The one launch script accepts /cache paths and refuses the web form's OBS prefix."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "public" / "run_yue2_train.sh"


def run(args, **env):
    merged = os.environ.copy()
    merged["IN_ROOT"] = "/no/such/modelarts/inputs"
    merged.update(env)
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=ROOT, env=merged, text=True, capture_output=True, check=False,
    )


def test_dry_run_prints_the_cache_paths(tmp_path):
    weights = tmp_path / "yue2_files"
    data = tmp_path / "yue2_retrain"
    out = tmp_path / "out"
    result = run([
        "--dry-run",
        f"--weights_root={weights}",
        f"--train_data={data}",
        f"--train_output_dir={out}",
        "--codes=sampled",
        "--gpu=2",
    ])
    assert result.returncode == 0, result.stderr
    text = result.stdout
    assert f"model        = {weights}/YuE2-3B" in text
    assert f"train_data   = {data}" in text
    assert f"output       = {out}/llm-full-v100" in text
    assert "codes        = sampled" in text
    assert "gpu          = 2" in text
    assert "h200_llm_train.py" in text
    assert "ttsingsh" not in text


def test_web_mounts_fill_empty_arguments(tmp_path):
    inputs = tmp_path / "inputs"
    (inputs / "weights_root_0").mkdir(parents=True)
    (inputs / "train_data_0").mkdir()
    (inputs / "songbench_files_0").mkdir()
    out = tmp_path / "outputs"
    out.mkdir()
    result = run(["--dry-run"], IN_ROOT=str(inputs), OUT_ROOT=str(out))
    assert result.returncode == 0, result.stderr
    assert f"weights_root = {inputs}/weights_root_0" in result.stdout
    assert f"train_data   = {inputs}/train_data_0" in result.stdout
    assert "not used by this LM run" in result.stdout


def test_suno_jsonl_does_not_need_the_retrain_tree(tmp_path):
    weights = tmp_path / "yue2_files"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    result = run([
        "--dry-run",
        f"--weights_root={weights}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
    ])
    assert result.returncode == 0, result.stderr
    assert f"suno_jsonl   = {jsonl}" in result.stdout
    assert "missing ABC is skipped" in result.stdout


def test_model_flag_points_at_the_merged_checkpoint(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    result = run([
        "--dry-run",
        f"--model={merged}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
    ])
    assert result.returncode == 0, result.stderr
    assert f"model        = {merged}" in result.stdout


def test_holdout_and_the_step_knobs_are_command_flags(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    result = run([
        "--dry-run",
        f"--model={merged}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
        "--holdout=320",
        "--micro=1",
        "--eval_every=500",
        "--save_every=500",
        "--warmup=20",
    ])
    assert result.returncode == 0, result.stderr
    assert "holdout      = 320" in result.stdout
    assert "micro        = 1" in result.stdout
    assert "eval_every   = 500" in result.stdout
    assert "save_every   = 500" in result.stdout


def test_modelarts_lib_file_becomes_a_directory(tmp_path):
    lib = tmp_path / "lib"
    lib.write_text("not a directory", encoding="utf-8")
    script = ROOT / "public" / "run_yue2_train_web_launch.sh"
    env = os.environ.copy()
    env["YUE2_MODELARTS_LIB"] = str(lib)
    result = subprocess.run(
        ["bash", "-c", f'source "{script}"; prepare_modelarts_lib'],
        env=env, text=True, capture_output=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert lib.is_dir()
    assert "removed file" in result.stdout


def test_local_other_nodes_still_leave(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    result = run([
        "--dry-run",
        f"--model={merged}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
    ], VC_TASK_INDEX="1")
    assert result.returncode == 0, result.stderr
    assert "node 1 exits" in result.stderr
    assert "world=" not in result.stdout


def test_web_launch_uses_every_node_and_gpu(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    hosts = ",".join(f"h{i}" for i in range(8))
    result = run([
        "--dry-run",
        f"--model={merged}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
        "--holdout=320",
        "--micro=1",
    ], YUE2_LAUNCH_MODE="web", VC_TASK_INDEX="3", VC_WORKER_NUM="8",
       VC_WORKER_HOSTS=hosts, YUE2_WEB_GPUS="8")
    assert result.returncode == 0, result.stderr
    text = result.stdout
    assert "world=64" in text
    assert "node=3/8" in text
    assert "local_gpus=8" in text
    assert "ranks on this node: 24,25,26,27,28,29,30,31" in text
    assert "master=h0" in text
    assert "--nnodes=8 --node_rank=3 --master_addr=h0" in text
    assert "--nproc_per_node=8 --no_python bash" in text
    assert "/usr/local/cuda/lib64" in text
    assert "/usr/local/nvidia/lib64" in text
    assert "node 3 exits" not in result.stderr
    assert "suno_read" in text and "no mox" in text
    assert str(tmp_path) in text
    assert "suno_obs" not in text


def test_local_suno_still_names_the_obs_fetch(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    result = run([
        "--dry-run", "--suno",
        f"--model={merged}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
    ])
    assert result.returncode == 0, result.stderr
    assert "suno_obs" in result.stdout
    assert "suno_read" not in result.stdout


def test_top_layers_flag_is_printed(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    data = tmp_path / "suno"
    result = run([
        "--dry-run",
        f"--model={merged}",
        f"--train_data={data}",
        f"--train_output_dir={out}",
        "--top-layers=8",
        "--lr-layers=2e-5",
        "--warmup=500",
        "--micro=2",
    ])
    assert result.returncode == 0, result.stderr
    assert "top_layers   = last 8" in result.stdout
    assert "lr_layers=2e-5" in result.stdout
    assert "warmup       = 500" in result.stdout
    assert "micro        = 2" in result.stdout


def test_web_refuses_a_silent_single_process(tmp_path):
    merged = tmp_path / "llm-v9code-l2-merged"
    out = tmp_path / "out"
    jsonl = tmp_path / "suno_12w.jsonl"
    result = run([
        "--dry-run",
        f"--model={merged}",
        f"--suno_jsonl={jsonl}",
        f"--train_output_dir={out}",
    ], YUE2_LAUNCH_MODE="web", VC_WORKER_NUM="", MA_NUM_HOSTS="", VC_WORKER_HOSTS="", YUE2_WEB_GPUS="8")
    assert result.returncode != 0
    assert "VC_WORKER_NUM" in result.stderr


def test_obs_form_path_is_rejected_on_the_command_line():
    result = run([
        "--dry-run",
        "--weights_root=/ttsingsh/sun_data_processing/yue2_files",
        "--train_data=/cache/yue2_retrain",
        "--train_output_dir=/cache/yue2_ckpts/llm-full-v100",
    ])
    assert result.returncode != 0
    assert "ttsingsh" in result.stderr
