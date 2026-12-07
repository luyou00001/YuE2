"""The six-machine plan, the recycle rules and the supervisor, with fake workers."""
import json
import types

import pytest

import yue2_retrain as retrain
from conftest import make_rows


def ids(bucket):
    return [retrain.song_id(row) for _index, row in bucket]


def test_plan_deals_remaining_songs_evenly_and_skips_done():
    rows = make_rows(50000)
    done = {retrain.song_id(row) for row in rows[:591]}
    buckets, remaining = retrain.make_plan(rows, done, 6)
    assert len(buckets) == 48 and len(remaining) == 49409
    sizes = {len(bucket) for bucket in buckets}
    assert sizes == {1029, 1030}
    flat = [ident for bucket in buckets for ident in ids(bucket)]
    assert len(flat) == len(set(flat)) == 49409 and not set(flat) & done
    for bucket in buckets:
        assert [index for index, _row in bucket] == sorted(index for index, _row in bucket)


def test_every_machine_computes_the_same_plan(out, monkeypatch):
    monkeypatch.setattr(retrain, "choose_rows", lambda: make_rows(480))
    notes = [retrain.write_plan(machine, 6) for machine in range(6)]
    hashes = {note.split("sha256=")[1] for note in notes}
    assert len(hashes) == 1
    files = sorted(path.name for path in retrain.PLAN.glob("w*.jsonl"))
    assert files == [f"w{n}.jsonl" for n in range(40, 48)]   # only the last machine's files remain
    assert len(retrain.plan_rows(47)) == 10


def test_plan_files_of_other_machines_are_not_written(out, monkeypatch):
    monkeypatch.setattr(retrain, "choose_rows", lambda: make_rows(96))
    retrain.write_plan(2, 6)
    assert sorted(path.name for path in retrain.PLAN.glob("w*.jsonl")) == [f"w{n}.jsonl" for n in range(16, 24)]


def test_frozen_done_file_is_read_and_left_out(out, monkeypatch):
    monkeypatch.setattr(retrain, "choose_rows", lambda: make_rows(96))
    retrain.DONE_FILE.write_text("# note\nsuno_en_000000_0\nsuno_en_000001_0\n\n", encoding="utf-8")
    note = retrain.write_plan(0, 6)
    assert "remaining=94" in note and "kept=0" in note
    listed = [json.loads(line)["song_id"] for n in range(8) for line in (retrain.PLAN / f"w{n}.jsonl").read_text().splitlines()]
    assert "suno_en_000000" not in listed and "suno_en_000001" not in listed


def test_real_done_list_matches_the_machines_reports():
    done = [line for line in (retrain.DONE_FILE.parent / "retrain_done_ids.txt").read_text().splitlines()
            if line and not line.startswith("#")]
    assert len(done) == len(set(done)) == 591


def test_new_songs_keep_the_batch_layout():
    assert str(retrain.batch_rel(0)) == "batch_00000/batch_00000"
    assert str(retrain.batch_rel(12345)) == "batch_10000/batch_12300"
    assert str(retrain.batch_rel(49999)) == "batch_40000/batch_49900"


def test_recycle_reasons():
    assert retrain.recycle_reason(6, 10, 40, 400).startswith("songs=")
    assert retrain.recycle_reason(2, 41, 40, 400).startswith("rss=")
    assert retrain.recycle_reason(2, 20, 40, 50).startswith("avail=")
    assert retrain.recycle_reason(2, 5, 40, 50) == ""      # low free memory is not this worker's doing
    assert retrain.recycle_reason(2, 20, 40, 400) == ""


class FakePipe:
    calls = []

    @classmethod
    def from_pretrained(cls, *args, **kwargs):
        return cls()

    def __call__(self, id, **kwargs):
        FakePipe.calls.append(id)
        if id in FakePipe.bad:
            raise RuntimeError("cuda error")
        return types.SimpleNamespace(timing={"e2e_seconds": 1.0}, save_artifacts=lambda folder: _artifacts(folder))


FakePipe.bad = set()


def _artifacts(folder):
    for name in ("audio.mp3", "audio.flac", "request.json", "score.abc", "semantic.npy", "abc_tokens.npy",
                 "prefix.npy", "latent.npy", "result.json"):
        (folder / name).write_bytes(b"x")


@pytest.fixture
def worker_env(out, monkeypatch):
    import yue2.pipeline
    monkeypatch.setattr(yue2.pipeline, "YuE2Pipeline", FakePipe)
    FakePipe.calls = []
    FakePipe.bad = set()
    monkeypatch.setattr(retrain, "MODEL", "m")
    monkeypatch.setattr(retrain, "VAE", "v")
    monkeypatch.setattr(retrain, "mem_available_gb", lambda: 400.0)
    monkeypatch.setattr(retrain, "choose_rows", lambda: make_rows(48 * 5))
    retrain.write_plan(0, 6)
    return out


def test_worker_recycles_then_resumes_without_redoing(worker_env, monkeypatch):
    monkeypatch.setattr(retrain, "RECYCLE_SONGS", 2)
    first = retrain.generate_shard(0, 8, 0, 6)
    assert first == retrain.RECYCLE_CODE and len(FakePipe.calls) == 2
    second = retrain.generate_shard(0, 8, 0, 6)
    assert second == retrain.RECYCLE_CODE and len(FakePipe.calls) == 4
    third = retrain.generate_shard(0, 8, 0, 6)
    assert third == 0 and len(FakePipe.calls) == 5 and len(set(FakePipe.calls)) == 5
    assert retrain.generate_shard(0, 8, 0, 6) == 0 and len(FakePipe.calls) == 5   # nothing left: no model load
    markers = sorted(path.name for path in (worker_env / "audio").rglob("*.ok"))
    assert len(markers) == 5
    progress = json.loads((worker_env / "worker_progress" / "w0.json").read_text())
    assert progress["done"] == 5 and progress["total"] == 5


def test_worker_leaves_other_workers_songs_alone(worker_env, monkeypatch):
    monkeypatch.setattr(retrain, "RECYCLE_SONGS", 99)
    retrain.generate_shard(3, 8, 0, 6)
    mine = {json.loads(line)["song_id"] + "_0" for line in (retrain.PLAN / "w3.jsonl").read_text().splitlines()}
    assert set(FakePipe.calls) == mine


def test_three_failures_in_a_row_ask_for_a_new_process_and_failed_songs_are_not_retried_forever(worker_env, monkeypatch):
    monkeypatch.setattr(retrain, "RECYCLE_SONGS", 99)
    plan = [json.loads(line)["song_id"] + "_0" for line in (retrain.PLAN / "w0.jsonl").read_text().splitlines()]
    FakePipe.bad = set(plan[:3])
    assert retrain.generate_shard(0, 8, 0, 6) == retrain.CRASH_CODE
    assert retrain.generate_shard(0, 8, 0, 6) == retrain.CRASH_CODE     # second try of the same three
    counts = retrain.failure_counts()
    assert all(counts[ident] == 2 for ident in plan[:3])
    assert retrain.generate_shard(0, 8, 0, 6) == 0                    # failed twice: skipped, the rest is made
    assert set(FakePipe.calls[6:]) == set(plan[3:])


def test_done_songs_from_the_old_run_are_not_in_the_plan_but_local_markers_still_count(worker_env):
    ident = "suno_en_000000_0"
    marker = retrain.local_file(retrain.batch_rel(0), "audio", ident + ".ok")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok\n")
    assert [ident for ident, _rel in retrain.machine_songs()] == [ident]


class FakeChild:
    def __init__(self, codes):
        self.codes = list(codes)

    def poll(self):
        return self.codes.pop(0) if self.codes else 0

    def terminate(self):
        pass


def test_supervisor_restarts_recycled_workers_and_gives_up_on_crashes(monkeypatch):
    scripts = {0: [[None, retrain.RECYCLE_CODE], [None, retrain.RECYCLE_CODE], [0]], 1: [[1]] * 10}
    started = {0: 0, 1: 0}

    def fake_start(worker, workers, machine, machines):
        script = scripts[worker][min(started[worker], len(scripts[worker]) - 1)]
        started[worker] += 1
        return FakeChild(script)

    monkeypatch.setattr(retrain, "start_worker", fake_start)
    monkeypatch.setattr(retrain.time, "sleep", lambda seconds: None)
    clock = [0.0]
    monkeypatch.setattr(retrain.time, "time", lambda: clock.__setitem__(0, clock[0] + 30) or clock[0])
    codes = retrain.supervise(0, 6, 2)
    assert started[0] == 3          # started, recycled twice, then finished
    assert started[1] == retrain.MAX_CRASHES + 1   # first start plus MAX_CRASHES retries, then it gives up
    assert codes == [0, 1]
