"""Jukebox-path online crop/aug → MuCodec tokens → Muse messages entry.

Training no longer reads the offline messages JSONL. File lists match
FilesAudioDataset.init_dataset_memory (NAR wav path). Crops are random
40–90 s windows (no section manifest). Style npy is collected but unused.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torchaudio
from torch.utils.data import Dataset

import contextlib
import os
import moxing as mox
import io
import uuid
import multiprocessing as mp

from .data import V2ACollator, ids_to_audio_str, messages_to_pair
from .tokens import CODEC_FRAME_RATE, NUM_AUDIO_TOKENS, VOCAL_PAD_ID, ACC_PAD_ID
from jukebox.utils.io import s3_process, load_audio
_load_audio = s3_process(load_audio, None)

# Muse jsonl wrapping (same as sun_build_train_test_jsonl_parallel.py)
V5_PROMPT = (
    "Please generate the corresponding song fragment with accompaniment "
    "according to the provided vocal reference.\n"
)
VOCAL_SOA, VOCAL_EOA = "[VOCAL_SOA]", "[VOCAL_EOA]"
SOA, EOA = "[SOA]", "[EOA]"

SR = 48000
HOP = SR // CODEC_FRAME_RATE  # 1920 samples / token


# --------------------------------------------------------------------------- index
@dataclass
class SongRecord:
    song_id: str
    acc_wav: str
    vocal_wav: str
    duration_sec: float
    style_npy_path: Optional[str] = None


def _strip_id(raw: str) -> str:
    return raw.strip().removeprefix("huawei_music-")


def _load_id2path(txt: Path) -> Dict[str, str]:
    out = {}
    with txt.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            k, v = line.split(" ", 1)
            out[_strip_id(k)] = v.strip()
    return out


def _load_wav2len(txt: Path) -> Dict[str, float]:
    out = {}
    with txt.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            k, v = line.split()
            out[_strip_id(k)] = float(v)
    return out


# def _load_metadata_jsonl(cfg_dir: Path, glob_pat: str = "200w*.txt") -> Dict[str, dict]:
#     """Best-effort 200w jsonl. Key = huawei_music-<id> or song_id/id field."""
#     meta: Dict[str, dict] = {}
#     for path in sorted(cfg_dir.rglob(glob_pat)):
#         with path.open("r", encoding="utf-8") as f:
#             for line in f:
#                 line = line.strip()
#                 if not line:
#                     continue
#                 rec = json.loads(line)
#                 keys = []
#                 for field in ("id", "song_id", "track_id"):
#                     if rec.get(field):
#                         keys.append(str(rec[field]))
#                 if "mix_path" in rec:
#                     stem = Path(rec["mix_path"]).stem
#                     keys.append(stem)
#                     keys.append("huawei_music-" + _strip_id(stem))
#                 for k in keys:
#                     meta[k] = rec
#                     meta[_strip_id(k)] = rec
#                     meta["huawei_music-" + _strip_id(k)] = rec
#     return meta
def _load_metadata_jsonl(cfg_dir: Path, glob_pat: str = "200w*.txt") -> Dict[str, dict]:
    """Best-effort 200w jsonl. 支援扁平結構與 {"k": "...", "v": {...}} 嵌套結構。"""
    import json
    meta: Dict[str, dict] = {}
    for path in sorted(cfg_dir.rglob(glob_pat)):
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec_raw = json.loads(line)
                except Exception:
                    continue
                
                # 兼容處理：如果格式是 {"k": ..., "v": {...}}，就把 v 抽出來作為實際數據
                rec = rec_raw.get("v", rec_raw)
                
                keys = []
                # 1. 抓取可能的 ID
                if "k" in rec_raw:
                    keys.append(str(rec_raw["k"]))
                for field in ("id", "song_id", "track_id"):
                    if rec.get(field):
                        keys.append(str(rec[field]))
                
                # 2. 如果有 mix_path，利用檔名作為備用 key
                if "mix_path" in rec:
                    stem = Path(rec["mix_path"]).stem
                    keys.append(stem)
                    keys.append("huawei_music-" + _strip_id(stem))
                
                # 3. 註冊所有可能的 keys 到 meta 字典中
                for k in keys:
                    meta[k] = rec
                    meta[_strip_id(k)] = rec
                    meta["huawei_music-" + _strip_id(k)] = rec
                    
    return meta


def build_jukebox_index(
    audio_files_dir: str,
    audio_config_dir: str,
    audio_subset_name: str,
    suffix: str = ".mp3",
    min_duration: float = 40.0,
) -> List[SongRecord]:
    """Same files as jukebox NAR: subset + vocal_wav_all.txt + mix_path + wav2len."""
    cfg_dir = Path(audio_config_dir)
    subset = cfg_dir / audio_subset_name
    mp3s = [_strip_id(x) for x in subset.read_text().split() if x.strip()]

    vocal_map = _load_id2path(cfg_dir / "vocal_wav_all.txt")
    wav2len = _load_wav2len(cfg_dir / "wav2len.txt")
    metadata = _load_metadata_jsonl(cfg_dir)

    records: List[SongRecord] = []
    skipped = 0
    for sid in mp3s:
        meta = metadata.get(sid) or metadata.get("huawei_music-" + sid) or {}
        acc = meta.get("mix_path") or str(Path(audio_files_dir) / f"{sid}{suffix}")
        vocal = vocal_map.get(sid)
        dur = wav2len.get(sid)
        if vocal is None or dur is None or dur < min_duration:
            skipped += 1
            continue
        style = meta.get("clamp3_path") or meta.get("style_npy") or meta.get("style_npy_path")
        records.append(
            SongRecord(
                song_id=sid,
                acc_wav=acc,
                vocal_wav=vocal,
                duration_sec=float(dur),
                style_npy_path=style,
            )
        )
    if not records:
        raise RuntimeError(
            f"empty jukebox index from {subset} (skipped={skipped}). "
            "Check vocal_wav_all.txt / wav2len.txt / mix_path."
        )
    return records


def load_stereo_crop(path: str, start_sec: float, end_sec: float, sr: int = SR) -> torch.Tensor:
    offset = int(start_sec * sr)
    duration = snap_hop(int((end_sec - start_sec) * sr), HOP)
    sig, _, alen = _load_audio(
        path,
        sr=sr,
        offset=offset,
        duration=duration,
        check_duration=False,
        raw_to_tokens=HOP,
        use_mucodec=True,
    )
    n = int(alen) if np.ndim(alen) == 0 else int(np.asarray(alen).reshape(-1)[0])
    n = snap_hop(max(n, HOP), HOP)
    wav = torch.from_numpy(np.asarray(sig[:, :n], dtype=np.float32)).contiguous()
    if wav.shape[0] == 1:
        wav = wav.repeat(2, 1)
    elif wav.shape[0] > 2:
        wav = wav[:2]
    return wav


def snap_hop(n_samples: int, hop: int = HOP) -> int:
    return max(hop, (n_samples // hop) * hop)


def random_crop_window(
    duration_sec: float,
    min_sec: float,
    max_sec: float,
    rng: random.Random,
    sr: int = SR,
) -> Tuple[float, float]:
    lo, hi = min(min_sec, duration_sec), min(max_sec, duration_sec)
    if duration_sec < min_sec:
        raise ValueError(f"song shorter than min_sec ({duration_sec:.1f} < {min_sec})")
    dur = rng.uniform(lo, hi)
    dur = snap_hop(int(dur * sr), HOP) / sr
    max_start = max(0.0, duration_sec - dur)
    start = rng.uniform(0.0, max_start) if max_start > 0 else 0.0
    start = (int(start * sr) // HOP) * HOP / sr
    end = start + dur
    return start, end


def slice_wav(wav: torch.Tensor, start_sec: float, end_sec: float, sr: int = SR) -> torch.Tensor:
    s = int(start_sec * sr)
    e = int(end_sec * sr)
    e = min(e, wav.shape[-1])
    s = min(s, max(0, e - HOP))
    n = snap_hop(e - s, HOP)
    return wav[:, s : s + n].contiguous()


# ------------------------------------------------------------------------ aug
def apply_jukebox_aug(
    vocal: torch.Tensor,   # (2, T)
    acc: torch.Tensor,
    sr: int,
    rng: random.Random,
    *,
    time_stretch_rate: float,
    pitch_shift_rate: float,
    speed_mode: str,
    speed_low: float,
    speed_up: float,
    semitone_low: float,
    semitone_up: float,
    use_volume_clip: bool,
    vocal_max: float,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Same ops as FilesAudioDataset wav branch. sections=[] → local stretch may no-op."""
    from jukebox.utils.io import (
        augment_dynamic_time_stretch,
        augment_local_pitch_shift,
        augment_local_time_stretch,
        joint_scale_for_vocal_acc,
    )

    # local stretch needs section labels; empty list → function returns original.
    sections: List[dict] = []
    beg, end = 0.0, vocal.shape[-1] / sr
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))

    speed_factor = 1.0
    speed_list = None
    if rng.random() < time_stretch_rate:
        speed_factor = rng.uniform(speed_low, speed_up)
        if speed_mode == "plus":
            acc, _, _ = augment_local_time_stretch(
                acc, sr, beg, end, sections, speed_factor, rng=np_rng
            )
            vocal, _, _ = augment_local_time_stretch(
                vocal, sr, beg, end, sections, speed_factor, rng=np_rng
            )
        elif speed_mode == "pro":
            acc, speed_list = augment_dynamic_time_stretch(acc, sr, speed_list=None, rng=rng)
            vocal, _ = augment_dynamic_time_stretch(vocal, sr, speed_list=speed_list, rng=rng)
        else:
            raise ValueError(speed_mode)

    if rng.random() < pitch_shift_rate:
        n_steps = rng.uniform(semitone_low, semitone_up)
        vocal, _, _ = augment_local_pitch_shift(
            vocal, sr, beg, end, sections, n_steps, rng=np_rng
        )

    # (2, T) → (T, 2) for joint_scale, then back
    v_np = vocal.transpose(0, 1).numpy()
    a_np = acc.transpose(0, 1).numpy()
    if use_volume_clip:
        v_np, a_np = joint_scale_for_vocal_acc(v_np, a_np, target_scale=vocal_max)
    vocal = torch.from_numpy(np.asarray(v_np)).transpose(0, 1).contiguous()
    acc = torch.from_numpy(np.asarray(a_np)).transpose(0, 1).contiguous()
    # 🌟 【新增】：強制清理掉中間過渡的 Numpy 陣列
    del v_np, a_np
    return vocal, acc


# --------------------------------------------------------------- style hook
def collect_style(
    style_npy_path: Optional[str],
    ori_acc: torch.Tensor,
    extractor=None,
) -> Tuple[Optional[torch.Tensor], Optional[str]]:
    """Always return (vector_or_None, path). extractor is reserved; default unused."""
    vec = None
    if style_npy_path:
        try:
            arr = np.load(style_npy_path)
            vec = torch.from_numpy(np.nan_to_num(arr.astype(np.float32))).reshape(-1)
        except Exception:
            vec = None
    if extractor is not None:
        vec = extractor(ori_acc)  # later: MuQ-MuLan on unaugmented crop
    return vec, style_npy_path


# ---------------------------------------------------------- muse jsonl entry
def tokens_to_muse_entry(
    song_id: str,
    vocal_ids: torch.Tensor,
    acc_ids: torch.Tensor,
    start_time_sec: float,
    end_time_sec: float,
) -> dict:
    """One jsonl line, identical schema to sun_build get_entry_dict_list()."""
    n = min(int(vocal_ids.numel()), int(acc_ids.numel()))
    vocal_ids = vocal_ids.reshape(-1)[:n].long()
    acc_ids = acc_ids.reshape(-1)[:n].long()
    vocal_str = ids_to_audio_str(vocal_ids, soa=VOCAL_SOA, eoa=VOCAL_EOA)
    # ids_to_audio_str defaults to [SOA]; vocal needs VOCAL_* so build manually if needed
    vocal_body = "".join(f"<AUDIO_{int(x)}>" for x in vocal_ids.tolist())
    acc_body = "".join(f"<AUDIO_{int(x)}>" for x in acc_ids.tolist())
    return {
        "song_id": song_id,
        "segment_string_results": {
            "start_time_sec": start_time_sec,
            "end_time_sec": end_time_sec,
            "duration_sec": end_time_sec - start_time_sec,
            "structure": "random_crop",
            "token_length": n,
        },
        "messages": [
            {"role": "user", "content": f"{V5_PROMPT}{VOCAL_SOA}{vocal_body}{VOCAL_EOA}"},
            {"role": "assistant", "content": f"{SOA}{acc_body}{EOA}"},
        ],
    }


# ----------------------------------------------------------------- dataset
class OnlineJukeboxV2ADataset(Dataset):
    """CPU stage: jukebox paths → 40–90 s crop → aug → wav tensors + style hook."""

    def __init__(
        self,
        records: Sequence[SongRecord],
        *,
        is_train: bool = True,
        min_sec: float = 40.0,
        max_sec: float = 90.0,
        sr: int = SR,
        seed: int = 42,
        time_stretch_rate: float = 0.0,
        pitch_shift_rate: float = 0.0,
        speed_mode: str = "plus",
        speed_low: float = 0.93,
        speed_up: float = 1.07,
        semitone_low: float = -1.0,
        semitone_up: float = 1.0,
        use_volume_clip: bool = False,
        vocal_max: float = 0.7,
        style_extractor=None,  # unused for now
    ):
        self.records = list(records)
        self.is_train = is_train
        self.min_sec = min_sec
        self.max_sec = max_sec
        self.sr = sr
        self.base_seed = seed
        # persistent_workers 下 worker 進程要靠這塊共享記憶體看到新 epoch
        self._epoch = torch.zeros((), dtype=torch.int64)
        self._n_got = mp.Value("q", 0)  # 這個 rank 已經 __getitem__ 幾次
        self._skip_n = 0                # resume 時要丟棄的前幾次，不解 S3
        self.aug_kw = dict(
            time_stretch_rate=time_stretch_rate if is_train else 0.0,
            pitch_shift_rate=pitch_shift_rate if is_train else 0.0,
            speed_mode=speed_mode,
            speed_low=speed_low,
            speed_up=speed_up,
            semitone_low=semitone_low,
            semitone_up=semitone_up,
            use_volume_clip=use_volume_clip if is_train else False,
            vocal_max=vocal_max,
        )
        self.style_extractor = style_extractor  # keep the hook

    def set_epoch(self, epoch: int) -> None:
        self._epoch.fill_(int(epoch))

    def set_resume_skip(self, n: int) -> None:
        self._skip_n = int(n)
        with self._n_got.get_lock():
            self._n_got.value = 0

    def __len__(self):
        return len(self.records)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        with self._n_got.get_lock():
            k = self._n_got.value
            self._n_got.value = k + 1
        if k < self._skip_n:
            n = self.sr  # 1 秒全 0，只為了讓 collate 不炸
            return {
                "song_id": "__resume_skip__",
                "start_time_sec": 0.0,
                "end_time_sec": 1.0,
                "vocal_wav": torch.zeros(2, n),
                "acc_wav": torch.zeros(2, n),
                "style": None,
                "style_npy_path": None,
                "pipeline_trace": "",
            }
        nrec = len(self.records)
        for hop in range(nrec):
            j = (idx + hop) % nrec
            rec = self.records[j]
            # rng = random.Random(self.base_seed + j * 1_000_003)
            epoch = int(self._epoch.item()) if self.is_train else 0
            rng = random.Random((self.base_seed + epoch * 1_000_003 + j * 1_000_033) & 0x7FFFFFFF)
            try:
                start, end = random_crop_window(
                    rec.duration_sec, self.min_sec, self.max_sec, rng, self.sr
                )
                vocal = load_stereo_crop(rec.vocal_wav, start, end, self.sr)
                acc = load_stereo_crop(rec.acc_wav, start, end, self.sr)
                n = snap_hop(min(vocal.shape[-1], acc.shape[-1]), HOP)
                vocal, acc = vocal[:, :n], acc[:, :n]
                if self.is_train and (
                    self.aug_kw["time_stretch_rate"] > 0 or self.aug_kw["pitch_shift_rate"] > 0
                    or self.aug_kw["use_volume_clip"]
                ):
                    vocal, acc = apply_jukebox_aug(vocal, acc, self.sr, rng, **self.aug_kw)
                    n = snap_hop(min(vocal.shape[-1], acc.shape[-1]), HOP)
                    vocal, acc = vocal[:, :n], acc[:, :n]
                    aug_status = "Applied (Stretch/Pitch/Vol)"
                else:
                    aug_status = "None"
                if vocal.shape[-1] < self.sr or acc.shape[-1] < self.sr:
                    raise RuntimeError(f"decoded too short vocal={tuple(vocal.shape)} acc={tuple(acc.shape)}")
                # 這裡的 style vec 和 style_path 都是線上提好的全曲 style，因此不會採用
                # style_vec, style_path = collect_style(rec.style_npy_path, ori_acc, self.style_extractor)
                style_vec, style_path = None, None
                # 🌟 建立追蹤紀錄 (Pipeline Trace)
                duration = end - start
                est_tokens = int(duration * CODEC_FRAME_RATE) # CODEC_FRAME_RATE 應該是 25
                trace_info = (
                    f"1. [Read] {rec.song_id} | {start:.1f}s - {end:.1f}s (Total: {duration:.1f}s, Est. Tokens: {est_tokens})\n"
                    f"2. [Augment] {aug_status} | shape: {acc.shape}\n"
                    # f"3. [Style] Extractor: {'Ready' if style_vec is not None else 'Pending/Null'} (extracted from {style_path if style_path is not None else 'Null'})"
                )
                return {
                    "song_id": rec.song_id,
                    "start_time_sec": start,
                    "end_time_sec": end,
                    "vocal_wav": vocal,   # (2, T)
                    "acc_wav": acc,
                    # "ori_acc": ori_acc,    # unaugmented crop; style extractor later
                    "style": style_vec,  # may be None; NOT used yet
                    "style_npy_path": style_path,
                    "pipeline_trace": trace_info,
                }
                # except Exception:
                #     return self.__getitem__((idx + 1) % len(self))
            except Exception as e:
                print(
                    f"[online_data skip] idx={j} song_id={rec.song_id} "
                    f"vocal={rec.vocal_wav} acc={rec.acc_wav} err={e!r}",
                    flush=True,
                )
                continue
        raise RuntimeError(f"all retries failed around idx={idx}")


def collate_online_wavs(batch: List[dict]) -> Dict[str, Any]:
    """Pad waveforms only. Encode happens on the training rank."""
    batch = [b for b in batch if b is not None]
    T = max(b["vocal_wav"].shape[-1] for b in batch)
    B = len(batch)
    vocal = torch.zeros(B, 2, T)
    acc = torch.zeros(B, 2, T)
    wav_mask = torch.zeros(B, T, dtype=torch.bool)
    for i, b in enumerate(batch):
        # n = b["vocal_wav"].shape[-1]
        n = snap_hop(min(b["vocal_wav"].shape[-1], b["acc_wav"].shape[-1]), HOP)
        vocal[i, :, :n] = b["vocal_wav"][:, :n]
        acc[i, :, :n] = b["acc_wav"][:, :n]
        wav_mask[i, :n] = True
    return {
        "vocal_wav": vocal,
        "acc_wav": acc,
        "wav_mask": wav_mask,
        "song_id": [b["song_id"] for b in batch],
        "start_time_sec": [b["start_time_sec"] for b in batch],
        "end_time_sec": [b["end_time_sec"] for b in batch],
        "style": [b["style"] for b in batch],
        "style_npy_path": [b["style_npy_path"] for b in batch],
        # "ori_acc": [b["ori_acc"] for b in batch],
        "pipeline_trace": [b["pipeline_trace"] for b in batch],
    }


@torch.no_grad()
def encode_codes(mucodec, wav_b2t: torch.Tensor, hop: int = HOP) -> torch.Tensor:
    """(B, 2, T) @ 48 kHz → (B, T_tok) long, same as Muse .pt after squeeze."""
    # 🌟 加上這行：將執行期間的 stdout (標準輸出) 導向到 /dev/null
    with open(os.devnull, 'w') as f, contextlib.redirect_stdout(f):
        codes = mucodec.sound2code(wav_b2t)
    # codes = mucodec.sound2code(wav_b2t)
    if not isinstance(codes, torch.Tensor):
        codes = torch.as_tensor(codes)
    while codes.dim() > 2:
        codes = codes.squeeze(1) if codes.shape[1] == 1 else codes.reshape(codes.shape[0], -1)
    return codes.long()


def wav_batch_to_muse_tensors(
    raw: Dict[str, Any],
    mucodec,
    device,
    id_collator: Optional[V2ACollator] = None,
    style_model=None,
) -> Dict[str, torch.Tensor]:
    """GPU encode → muse jsonl dict → messages_to_pair → padded ids.

    Style is copied through as `style` / `style_npy_path` but not as `cond`.
    """
    collator = id_collator or V2ACollator()
    vocal_wav = raw["vocal_wav"].to(device, non_blocking=True)
    acc_wav = raw["acc_wav"].to(device, non_blocking=True)
    wav_mask = raw["wav_mask"].to(device, non_blocking=True)

    # Extract mucodecs
    try:
        v_codes = encode_codes(mucodec, vocal_wav)
        a_codes = encode_codes(mucodec, acc_wav)
    except torch.cuda.OutOfMemoryError:
        torch.cuda.empty_cache()
        raise
    # except Exception as e:
    #     print(f"[mucodec skip] {e!r}", flush=True)
    #     T = max(1, int(wav_mask.sum(dim=-1).max().item()) // HOP)
    #     B = vocal_wav.size(0)
    #     v_codes = torch.zeros(B, T, dtype=torch.long, device=device)
    #     a_codes = torch.zeros(B, T, dtype=torch.long, device=device)
    except Exception as e:
        print(
            f"[mucodec-invalid] songs={raw.get('song_id')} err={e!r}",
            flush=True,
        )
        return None

    pairs = []
    for i in range(v_codes.size(0)):
        n = int(raw["wav_mask"][i].sum().item() // HOP)
        n = max(1, min(n, v_codes.size(1), a_codes.size(1)))
        raw["pipeline_trace"][i] += f"3. [Encode] Tokens: {n} frames (MuCodec)\n"
        pairs.append({
            "vocal": v_codes[i, :n].detach().cpu(),
            "acc": a_codes[i, :n].detach().cpu(),
        })
    
    # Extract MuqMulan style
    cond = None
    if style_model is not None:
        B = acc_wav.size(0)
        wav_lengths = wav_mask.sum(dim=-1).long().tolist()  # 有效採樣點 = jukebox 的 z_lens * hop
        vec = style_model.extract_style_feat(
            target_wavs=acc_wav,          # (B, 2, T) crop+aug+pad，對齊 ori_x=x
            info=[{} for _ in range(B)],
            wav_lengths=wav_lengths,      # 不要用 pad 後的 T，否則 MuLan 吃到尾部 0
        )
        if not torch.isfinite(vec).all():
            print(f"[style-invalid] songs={raw.get('song_id')}", flush=True)
            return None
        cond = torch.nan_to_num(vec, nan=0.0, posinf=0.0, neginf=0.0)
        cond = cond.reshape(B, -1).float()   # [B, 512]
        c0 = cond[0].detach()
        raw["pipeline_trace"][i] += (
            f"4. [Style] online MuLan | shape={tuple(cond.shape)} | "
            f"L2={c0.norm().item():.4f} | mean={c0.mean().item():.4f} | "
            f"[0, :8]={[round(v, 4) for v in c0[:8].cpu().tolist()]}\n----------------------------------------\n"
        )

    del vocal_wav, acc_wav

    # pairs = []
    # entries = []
    # for i in range(v_codes.size(0)):
    #     n = int(raw["wav_mask"][i].sum().item() // HOP)
    #     n = max(1, min(n, v_codes.size(1), a_codes.size(1)))
    #     v, a = v_codes[i, :n].cpu(), a_codes[i, :n].cpu()
    #     # 🌟 補上 GPU Encode 的追蹤
    #     raw["pipeline_trace"][i] += f"\n4. [Encode] Tokens: {n} frames (MuCodec)\n----------------------------------------"
    #     entry = tokens_to_muse_entry(
    #         raw["song_id"][i], v, a,
    #         raw["start_time_sec"][i], raw["end_time_sec"][i],
    #     )
    #     entries.append(entry)
    #     vv, aa = messages_to_pair(entry["messages"])  # round-trip through jsonl schema
    #     pairs.append({"vocal": vv, "acc": aa})

    # v_codes = encode_codes(mucodec, vocal_wav)
    # a_codes = encode_codes(mucodec, acc_wav)
    # del vocal_wav, acc_wav

    out = collator(pairs)
    out["cond"] = cond
    # interface only — do not feed model until use_condition_prefix is on
    out["style"] = raw["style"]
    out["style_npy_path"] = raw["style_npy_path"]
    # out["muse_entries"] = entries
    out["pipeline_trace"] = raw["pipeline_trace"]
    return out
