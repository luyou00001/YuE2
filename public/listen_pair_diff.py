#!/usr/bin/env python3
"""Compare semantic codes and audio already written by a listen run. No GPU.

  python public/listen_pair_diff.py /cache/yue2_inference_outputs/<run> [listen.log]
"""
from __future__ import annotations

import math
import sys
import wave
from pathlib import Path

import numpy as np


def code_stats(tokens):
    values = np.asarray(tokens).astype(np.int64).reshape(-1)
    repeat = float((values[1:] == values[:-1]).mean()) if values.size > 1 else 0.0
    return {"n": int(values.size), "unique": int(np.unique(values).size), "adjacent_repeat": repeat}


def read_audio(path):
    path = Path(path)
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as handle:
            raw = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
            channels = handle.getnchannels()
        audio = raw.reshape(-1, channels).mean(axis=1).astype(np.float64) / 32768.0
        return audio
    import soundfile as sf
    audio, _rate = sf.read(str(path), always_2d=False)
    audio = np.asarray(audio, dtype=np.float64)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio


def audio_diff(left, right):
    n = min(left.size, right.size)
    if n == 0:
        return {"overlap": 0, "max_abs": None, "rms": None, "snr_db": None}
    delta = left[:n] - right[:n]
    power = float(np.mean(np.square(delta)))
    signal = float(np.mean(np.square(left[:n])))
    snr = None if power == 0 else (math.inf if signal == 0 else 10.0 * math.log10(signal / power))
    return {"overlap": n, "length_left": int(left.size), "length_right": int(right.size),
            "max_abs": float(np.max(np.abs(delta))), "rms": math.sqrt(power), "snr_db": snr}


def song_dirs(root):
    root = Path(root)
    found = [path for path in sorted(root.iterdir()) if path.is_dir() and list(path.glob("*.semantic.npy"))]
    return found or [root]


def tracks_of(folder):
    tracks = {}
    for path in sorted(folder.glob("*.semantic.npy")):
        key = path.name[:-len(".semantic.npy")]
        audio = None
        for suffix in (".wav", ".flac", ".mp3"):
            candidate = folder / f"{key}{suffix}"
            if candidate.is_file():
                audio = candidate
                break
        tracks[key] = {"codes": path, "audio": audio}
    return tracks


def unavailable(paths):
    hits = []
    for path in paths:
        if path is None or not Path(path).is_file():
            continue
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            if "v9 decoder unavailable" in line:
                hits.append(line.strip())
    return hits


def main(argv):
    if len(argv) < 2:
        raise SystemExit("usage: listen_pair_diff.py <listen output> [log]")
    root = Path(argv[1])
    if not root.is_dir():
        raise SystemExit(f"not a directory: {root}")
    logs = [Path(argv[2])] if len(argv) > 2 else list(root.glob("*.log"))
    hits = unavailable(logs)
    print(f"v9_unavailable {len(hits)}")
    for line in hits[:20]:
        print(line)
    score = list(root.glob("*/score.abc")) + list(root.glob("score.abc"))
    print(f"score_abc {len(score)}")
    for folder in song_dirs(root):
        tracks = tracks_of(folder)
        print(f"song {folder.name} tracks {len(tracks)}")
        loaded = {}
        for key, item in tracks.items():
            tokens = np.load(item["codes"])
            stats = code_stats(tokens)
            loaded[key] = tokens
            print(f"  codes {key} n={stats['n']} unique={stats['unique']} adjacent_repeat={stats['adjacent_repeat']:.4f}")
        keys = list(tracks)
        for index, left in enumerate(keys):
            for right in keys[index + 1:]:
                same = bool(np.array_equal(loaded[left], loaded[right]))
                print(f"  equal {left} {right} {same}")
                if tracks[left]["audio"] and tracks[right]["audio"]:
                    diff = audio_diff(read_audio(tracks[left]["audio"]), read_audio(tracks[right]["audio"]))
                    snr = diff["snr_db"]
                    snr_text = "inf" if snr == math.inf else ("-" if snr is None else f"{snr:.2f}")
                    print(f"  audio {left} {right} max_abs={diff['max_abs']:.6g} rms={diff['rms']:.6g} "
                          f"snr_db={snr_text} overlap={diff['overlap']}")
    return 0


if __name__ == "__main__":
    main(sys.argv)
