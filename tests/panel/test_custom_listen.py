"""Custom lyrics can be compared across a LoRA step and a top-8 step."""
import json

from panelapp import jobs, progress
from panelapp.config import CURRENT, LOCK


def test_infer_outputs_and_listen_progress_read_the_output_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    folder = tmp_path / "yue2_inference_outputs" / "infer_demo"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    (folder / "progress.json").write_text(json.dumps({
        "gpus": {"2": {"done": 1, "total": 4, "label": "song"}},
    }), encoding="utf-8")
    found = progress.infer_outputs()
    assert found[0]["name"] == "infer_demo" and found[0]["ready"] is True
    assert found[0]["done"] == 1 and found[0]["total"] == 4 and found[0]["complete"] is False
    info = progress.listen_progress()
    assert info["run"] == "infer_demo" and info["done"] == 1 and info["total"] == 4


def test_extract_infer_archive_stays_inside_the_output_root(tmp_path, monkeypatch):
    import tarfile
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    archive = tmp_path / "pack.tar.gz"
    with tarfile.open(archive, "w:gz") as handle:
        payload = tmp_path / "a.mp3"
        payload.write_bytes(b"mp3")
        handle.add(payload, arcname="01_song/a.mp3")
        handle.add(payload, arcname="../outside.mp3")
    dest = jobs.extract_infer_archive(archive, "infer_demo")
    assert (dest / "01_song" / "a.mp3").read_bytes() == b"mp3"
    assert not (tmp_path / "yue2_inference_outputs" / "outside.mp3").exists()
    assert not (tmp_path / "outside.mp3").exists()


def test_infer_out_stays_under_the_outputs_root(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    path = jobs.resolve_infer_out(str(tmp_path / "yue2_inference_outputs" / "rose_20261214-113600"))
    assert path == (tmp_path / "yue2_inference_outputs" / "rose_20261214-113600").resolve()
    try:
        jobs.resolve_infer_out("/tmp/elsewhere")
    except ValueError as exc:
        assert "yue2_inference_outputs" in str(exc)
    else:
        raise AssertionError("expected a rejection")


def test_raw_prompt_fills_missing_tags_and_lyrics():
    tags, lyrics = jobs.split_raw_prompt(
        "Generate music from the given user prompt.\n[Tags] 搞怪,Male Vocals\n[start_of_user_prompt]\n玫瑰开得")
    assert tags == "搞怪,Male Vocals"
    assert lyrics == "玫瑰开得"
    filled, words = jobs.prompt_fields({"raw_prompt": "x\n[Tags] piano ballad\n[start_of_user_prompt]\nline"})
    assert filled == "piano ballad" and words == "line"
    prompt, words = jobs.prompt_fields({"prompt": "a long style sentence", "lyrics": "verse"})
    assert prompt == "a long style sentence" and words == "verse"


def test_prompt_dir_reads_tags_lyrics_and_seed(tmp_path, monkeypatch):
    folder = tmp_path / "test_prompts"
    folder.mkdir()
    (folder / "wsb_000.json").write_text(json.dumps({
        "tags": "搞怪,Male Vocals", "lyrics": "玫瑰开得 娇艳又芬芳", "seed": 831001,
        "raw_prompt": "ignored",
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    songs = jobs.read_prompt_dir()
    assert songs == [{"file": "wsb_000.json", "id": "wsb_000", "tags": "搞怪,Male Vocals",
                      "lyrics": "玫瑰开得 娇艳又芬芳", "seed": 831001}]


def test_top_step_uses_the_recorded_base(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    base = tmp_path / "yue2_ckpts" / "llm-suno12w" / "merged-step005501"
    base.mkdir(parents=True)
    (base / "config.json").write_text("{}", encoding="utf-8")
    run = tmp_path / "yue2_ckpts" / "llm-suno12w" / "top8-run"
    (run / "tb").mkdir(parents=True)
    (run / "adapter_step004001.pt").write_bytes(b"pt")
    (run / "tb" / "train_config.json").write_text(json.dumps({
        "model": str(base), "TOP_LAYERS": 8,
    }), encoding="utf-8")
    targets = jobs.normalize_listen_targets([
        {"kind": "step", "out": str(run), "file": "adapter_step004001.pt"},
    ])
    assert targets[0]["kind"] == "top"
    assert targets[0]["model"] == str(base.resolve())
    assert targets[0]["decoder"] == "v9"
    assert targets[0]["name"] == "top8-run step 4001 · v9 decoder"
    assert "最後 8 層" in targets[0]["note"]


def test_custom_listen_writes_the_spec(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "data_root", lambda: tmp_path)
    monkeypatch.setattr(jobs, "standalone", lambda: False)
    monkeypatch.setattr(jobs.procs, "train_pids", lambda: [])
    monkeypatch.setattr(jobs.procs, "listen_pids", lambda: [])
    merged = tmp_path / "yue2_ckpts" / "llm-v9code-l2-merged"
    merged.mkdir(parents=True)
    (merged / "config.json").write_text("{}", encoding="utf-8")
    launched = []

    class Proc:
        pid = 6161
        returncode = 0

        def wait(self):
            return 0

    monkeypatch.setattr(jobs.subprocess, "Popen", lambda cmd, **kwargs: launched.append(kwargs["env"]) or Proc())
    monkeypatch.setattr(jobs.threading, "Thread", lambda *args, **kwargs: type("T", (), {"start": lambda self: None})())
    with LOCK:
        CURRENT["job"] = None
    code, payload = jobs.start_custom_listen({
        "gpus": [0],
        "targets": [{"kind": "base", "model": "merged"}],
        "songs": [{"id": "wsb_000", "tags": "搞怪", "lyrics": "玫瑰", "seed": 831001}],
    })
    assert code == 202, payload
    spec_path = launched[0]["YUE2_SPEC"]
    spec = json.loads(open(spec_path, encoding="utf-8").read())
    assert spec["songs"][0]["id"] == "wsb_000"
    assert spec["targets"][0]["kind"] == "base"
    assert launched[0]["YUE2_WORK"] == "0:m00"
    assert payload["run"].startswith("infer_")
    assert str(tmp_path / "yue2_inference_outputs") in payload["out"]
    with LOCK:
        CURRENT["job"] = None
        CURRENT["proc"] = None
        CURRENT["pid"] = None


def test_each_weight_gets_its_own_seed():
    songs = [{"id": "wsb_000", "seed": 831001}, {"id": "wsb_001", "seed": 831001}]
    targets = [{"key": "m00"}, {"key": "m01"}, {"key": "m02"}]
    jobs.assign_combo_seeds(songs, targets)
    seen = []
    for song in songs:
        assert song["seed"] == 831001
        assert set(song["seeds"]) == {"m00", "m01", "m02"}
        seen.extend(song["seeds"].values())
    assert len(set(seen)) == 6
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))
    import train_step_listen as listen
    from yue2.pipeline import SymbolicPlan
    from yue2.protocol import SongRequest
    plan = SymbolicPlan(SongRequest(style="pop", lyrics="la", seed=7, id="wsb_000"), "X:1", [1], [3])
    other = listen.plan_for_seed(plan, 99)
    assert other.request.seed == 99 and other.abc == "X:1" and other.prefix == [3]
    assert plan.request.seed == 7
    assert listen.plan_for_seed(plan, None) is plan


def test_suno12w_adapters_are_listed_on_merged_l2(tmp_path, monkeypatch):
    monkeypatch.setattr(progress, "data_root", lambda: tmp_path)
    folder = tmp_path / "yue2_ckpts" / "llm-suno12w" / "20261210_v4_copy_1"
    folder.mkdir(parents=True)
    for name in ("adapter_step000501.pt", "adapter_step001001.pt", "adapter_step005501.pt"):
        (folder / name).write_bytes(b"pt")
    other = tmp_path / "yue2_ckpts" / "other-run"
    other.mkdir()
    (other / "adapter_step000100.pt").write_bytes(b"pt")
    found = {item["rel"]: item for item in progress.step_runs()}
    suno = found["llm-suno12w/20261210_v4_copy_1"]
    assert suno["name"] == "suno12w" and suno["base"] == "merged"
    assert [item["step"] for item in suno["steps"]] == [501, 1001, 5501]
    assert found["other-run"]["name"] == "other-run"
    js = __import__("pathlib").Path(__file__).resolve().parents[2] / "public" / "panelapp" / "static" / "panel.js"
    text = js.read_text(encoding="utf-8")
    assert 'padStart(6, "0")' in text and "loadFixedSongs();" in text
