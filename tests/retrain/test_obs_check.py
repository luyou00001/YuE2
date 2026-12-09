"""OBS paths for the 12w Suno check follow the V100 upload layout."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

import suno12w_obs_check as check


def test_track_uris_use_the_two_batch_levels():
    uris = check.track_uris(30391, "suno_cn_015344", 0)
    assert uris["audio"].endswith("/suno_wav/batch_30000/batch_30300/suno_cn_015344_0.mp3")
    assert uris["abc"].endswith("/suno_abc/suno_wav/batch_30000/batch_30300/suno_cn_015344_0.abc")
    assert uris["v9"].endswith("/suno_sem/suno_wav/batch_30000/batch_30300/suno_cn_015344_0.sem.npy")


def test_first_row_is_batch_zero():
    top, sub = check.batch_of(0)
    assert top == "batch_00000" and sub == "batch_00000"
