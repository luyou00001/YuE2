"""Shard and path rules for the 64-card ABC and v9 extract. No GPU and no OBS."""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

import lisi_abc_v9 as extract

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "public" / "run_lisi_abc_v9_web.sh"


def test_six_machines_give_every_row_one_owner():
    owners = []
    for row in range(60):
        found = [
            (machine, gpu)
            for machine in range(6)
            for gpu in range(8)
            if extract.owned_local(row, machine, 6, gpu, 8)
        ]
        assert len(found) == 1
        owners.append(found[0])
    assert len(set(owners)) == 48
    assert extract.SONG_TOTAL == 938761 + 1345137 + 104363


def test_one_gpu_share_covers_its_rows():
    total = 60
    covered = 0
    for machine in range(6):
        for gpu in range(8):
            share = extract.owned_count(machine, 6, gpu, 8, total)
            found = sum(1 for row in range(total) if extract.owned_local(row, machine, 6, gpu, 8))
            assert share == found
            covered += share
    assert covered == total


def test_sources_run_94w_then_134w_then_10w():
    names = [item[0] for item in extract.SOURCES]
    assert names == ["canonical_94w", "suno_134w", "suno_10w"]
    assert extract.SOURCES[2][2] == "music_10w_duration_aq.parquet"


def test_each_rank_owns_its_rows_and_names_are_stable():
    assert extract.owned(0, 0, 64)
    assert not extract.owned(1, 0, 64)
    assert extract.owned(65, 1, 64)
    abc_path, token_path = extract.output_paths("/out", "canonical_94w", 120, "song/id a")
    assert abc_path.as_posix() == "/out/canonical_94w/abc/batch_00000/batch_00100/0000120_song_id_a.abc"
    assert token_path.as_posix() == "/out/canonical_94w/token/batch_00000/batch_00100/0000120_song_id_a.semantic.npy"
    assert extract.safe_stem("", 3) == "0000003_row"
    assert "240w" in str(extract.default_output())


def test_merge_keeps_one_row_from_every_machine(tmp_path, capsys):
    folder = tmp_path / "canonical_94w"
    folder.mkdir()
    (folder / "machine_0.jsonl").write_text(
        '{"row": 2, "id": "a"}\n{"row": 0, "id": "old"}\n', encoding="utf-8")
    (folder / "machine_1.jsonl").write_text(
        '{"row": 0, "id": "new"}\n{"row": 1, "id": "b"}\n', encoding="utf-8")
    extract.merge_jsonls(tmp_path)
    lines = (folder / "canonical_94w.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["new", "b", "a"]


def test_iter_rows_reads_id_and_filepath(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    path = tmp_path / "tiny.parquet"
    pq.write_table(pa.table({"id": ["a", "b"], "filepath": ["s3://bucket/a.flac", ""], "lyric": ["x", "y"]}), path)
    rows = list(extract.iter_rows(path))
    assert rows == [(0, "a", "s3://bucket/a.flac"), (1, "b", "")]


def _weights(path):
    (path / "MERT-v2-FullSong").mkdir(parents=True)
    (path / "SheetSage2").mkdir()
    head = path / "yue2-mothersuperior-realaudio-tokenizer-v4"
    head.mkdir()
    (head / "tokenizer_head_joint_v9.safetensors").write_bytes(b"x")


def test_web_dry_run_prints_64_cards_and_the_order(tmp_path):
    inputs = tmp_path / "inputs"
    weights = inputs / "weights_root_0"
    _weights(weights)
    out = tmp_path / "out"
    env = os.environ.copy()
    env.update({
        "IN_ROOT": str(inputs),
        "OUT_ROOT": str(out),
        "DRY_RUN": "1",
        "VC_TASK_INDEX": "3",
        "VC_WORKER_NUM": "8",
        "VC_WORKER_HOSTS": ",".join(f"h{i}" for i in range(8)),
        "YUE2_WEB_GPUS": "8",
    })
    result = subprocess.run(
        ["bash", str(SCRIPT)], cwd=ROOT, env=env, text=True, capture_output=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    text = result.stdout
    assert "world=64" in text
    assert "node=3/8" in text
    assert "order        = canonical_94w suno_134w suno_10w" in text
    assert "--nnodes=8 --node_rank=3 --master_addr=h0" in text
    assert "--nproc_per_node=8 --no_python bash" in text
    assert "run_lisi_abc_v9_rank.sh" in text
    assert "ttsingsh" not in text


def test_command_refuses_an_obs_path():
    result = subprocess.run(
        ["bash", str(SCRIPT), "--weights_root=/ttsingsh/yue2_files"],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    assert result.returncode == 1
    assert "ttsingsh" in result.stderr
