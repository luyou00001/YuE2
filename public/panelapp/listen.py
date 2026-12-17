"""Listening page: original Suno, base YuE2 and the trained models side by side, per song.

Audio is not in git. The page plays <data>/yue2_review/sets when that folder has a manifest: on a V100
that is /cache/yue2_review/sets, which is where the zip is unpacked. Otherwise it uses a repo copy that
actually contains mp3s, then <data>/yue2_listen/sets from h200_listen_sets.py. A track with no mp3 yet
shows as pending.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from .config import data_root

FOLDER_RE = re.compile(r"^\d{2}_[A-Za-z0-9_]+$")
FILE_RE = re.compile(r"^[A-Za-z0-9_]+\.mp3$")

TRACK_TEXT = {
    "suno": ("原版 Suno", "這首歌本來的音訊，也是 YuE2 這次要重現的對象。"),
    "base": ("YuE2 原版", "沒有重訓的 YuE2-3B：官方碼，官方 NAR。"),
    "target": ("目標碼還原", "YuE2 原版那條音頻的 v9 碼，再用 v9 NAR 解回來。訓練學的是這套碼，不是原版 Suno。"),
    "suno_v9": ("Suno 的 v9 還原", "這首 Suno 原曲編成 v9 碼，再用 v9 NAR 解回來。"),
    "base_v9": ("原版基模", "用這首的風格、歌詞和樂譜重抽語意碼，v9 NAR 解碼。沒有重訓。"),
    "l2_v9": ("L2", "同一份樂譜和種子，語意碼改用 L2，v9 NAR 解碼。"),
    "l1_offnar": ("L1 + 官方 NAR", "和 L1 同一串碼，只把 v9 NAR 換成官方 NAR，聽 v9 NAR 的作用。"),
    "a": ("a 開源自己生成", "baseline。開源 YuE2 自己抽碼，再用自己的 decoder。"),
    "b": ("b 開源另抽一串 + v9 decoder", "開源 YuE2 用另一個 seed 再抽一串，不是 a 那一串。再用 v9 decoder。"),
    "c": ("c L2 自己生成 + v9 decoder", "H200 上約 1 萬首自蒸餾的 L2 自己抽碼，再用開源 v9 decoder。"),
}


def placed_sets():
    """Where a person unpacks yue2_review_pack.zip. V100: /cache/yue2_review/sets."""
    return data_root() / "yue2_review" / "sets"


def repo_sets():
    return Path(__file__).resolve().parents[1] / "review" / "sets"


def sets_dir():
    placed = placed_sets()
    if (placed / "manifest.json").is_file():
        return placed
    repo = repo_sets()
    if (repo / "manifest.json").is_file() and any(repo.glob("*/*.mp3")):
        return repo
    generated = data_root() / "yue2_listen" / "sets"
    if (generated / "manifest.json").is_file():
        return generated
    if (repo / "manifest.json").is_file():
        return repo
    return generated


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def track_text(key, models):
    if key in TRACK_TEXT:
        return TRACK_TEXT[key]
    info = models.get(key) or {}
    epochs = info.get("epochs")
    title = f"{info.get('name', key.upper())}（{info.get('epoch_label', '')}）".replace("（）", "")
    parts = [str(info.get("note") or "")]
    if info.get("holdout") is not None:
        baseline = info.get("baseline")
        if isinstance(baseline, dict):
            baseline = baseline.get("all")
        text = f"留出集 loss {float(info['holdout']):.3f}"
        if baseline is not None:
            text += f"（未重訓 {float(baseline):.3f}）"
        parts.append(text)
    if epochs:
        parts.append(f"計畫 {epochs} 輪")
    return title, "　".join(part for part in parts if part)


def track_sort_key(key):
    """Base first, then step 500 before step 1000. Plain text order puts s1000 above s500."""
    if key == "base":
        return (0, 0)
    text = str(key)
    if text.startswith("s") and text[1:].isdigit():
        return (1, int(text[1:]))
    return (2, text)


def collect(root=None):
    """The manifest plus, per song, which tracks already have audio."""
    root = Path(root) if root is not None else sets_dir()
    manifest = read_json(root / "manifest.json")
    if not manifest:
        return None
    models = {item["key"]: item for item in manifest.get("models", [])}
    epoch = int(manifest.get("epoch", 0) or 0)
    for item in models.values():
        if item["key"] == "w2":
            item["epoch_label"] = "4 輪訓完"
        elif epoch > 0:
            item["epoch_label"] = f"第 {epoch} 輪"
    songs = []
    for song in manifest.get("songs", []):
        folder = root / f"{song['order']:02d}_{song['id']}"
        tracks = []
        for key in sorted(manifest.get("tracks", []), key=track_sort_key):
            title, note = track_text(key, models)
            meta = read_json(folder / f"{key}.json") or {}
            tracks.append({"key": key, "title": title, "note": note,
                           "ready": (folder / f"{key}.mp3").is_file(), "meta": meta})
        lyrics = str(song.get("lyrics") or "")
        if not lyrics:
            spec = read_json(root / "spec.json") or {}
            for item in spec.get("songs") or []:
                if item.get("id") == song.get("id"):
                    lyrics = str(item.get("lyrics") or "")
                    break
        songs.append({**song, "lyrics": lyrics, "folder": folder.name, "tracks": tracks})
    return {"created": manifest.get("created", ""), "songs": songs}


def suno_check_dir():
    return data_root() / "yue2_listen" / "suno_check"


def suno_pack():
    path = data_root() / "yue2_suno_check.zip"
    return path if path.is_file() else None


def render_track(song, track, file_prefix="/listen/file"):
    meta = track["meta"]
    extra = []
    if meta.get("seconds"):
        extra.append(f"{float(meta['seconds']):.0f} 秒")
    if meta.get("truncated"):
        extra.append("碼被截斷")
    head = f'<strong>{html.escape(track["title"])}</strong>'
    if track["ready"]:
        src = f"{file_prefix}/{html.escape(song['folder'], quote=True)}/{html.escape(track['key'], quote=True)}.mp3"
        ident = html.escape(f"{song['folder']}__{track['key']}", quote=True)
        player = (
            f'<div class="wave"><audio data-id="{ident}" preload="metadata" src="{src}"></audio>'
            f'<div class="transport"><button class="play-btn" type="button" data-id="{ident}">播放</button>'
            f'<button class="restart-btn" type="button" data-id="{ident}">從頭</button>'
            f'<span class="play-time" data-id="{ident}">00:00.0/00:00.0</span></div>'
            f'<div class="spec-wrap"><div class="spec-box" data-id="{ident}">'
            f'<canvas class="spec" data-id="{ident}" data-src="{src}"></canvas>'
            f'<div class="playhead" hidden></div><div class="spec-loading">載入波形</div>'
            f"</div></div></div>"
        )
    else:
        player = '<span class="pending">還沒生成</span>'
    note = html.escape(track["note"])
    if extra:
        note += "　" + html.escape("，".join(extra))
    return f'<div class="row"><div class="label">{head}<small>{note}</small></div>{player}</div>'


def abc_dir():
    return data_root() / "yue2_listen" / "abc"


def train_steps_dir():
    return data_root() / "yue2_listen" / "train_steps"


def infer_outputs_dir():
    return data_root() / "yue2_inference_outputs"


def infer_run_dir(name):
    """One output folder under yue2_inference_outputs, or None."""
    text = str(name or "")
    if not text or "/" in text or "\\" in text or text in (".", ".."):
        return None
    root = infer_outputs_dir().resolve()
    path = (root / text).resolve()
    if path != root and root not in path.parents:
        return None
    return path if path.is_dir() else None


def page_html(root=None, file_prefix="/listen/file", title="YuE2 聽感對照"):
    data = collect(root)
    if data is None:
        if file_prefix.startswith("/suno-check"):
            body = '<p class="pending">Suno 驗證還沒生成。public/h200_suno_check.py 跑完後會出現在這裡。</p>'
        else:
            body = '<p class="pending">還沒有對照音頻。腳本 public/h200_listen_sets.py 跑完 prepare 與 run 後會出現在這裡。</p>'
        songs_html = body
        stamp = ""
        ready_total = 0
    else:
        cards = []
        for song in data["songs"]:
            rows = "".join(render_track(song, track, file_prefix) for track in song["tracks"])
            ready = sum(1 for track in song["tracks"] if track["ready"])
            heading = f'{song["order"]}. {html.escape(song["id"])}'
            cards.append(
                f'<section class="song"><h2>{heading}<small>{ready}/{len(song["tracks"])} 軌</small></h2>'
                f'<p class="style">{html.escape(song.get("style", ""))}</p>{rows}</section>')
        songs_html = f'<div class="stage"><div class="play">{"".join(cards)}</div>{lyric_column(data["songs"])}</div>'
        ready_total = sum(1 for song in data["songs"] for track in song["tracks"] if track["ready"])
        if ready_total == 0:
            place = html.escape(str(placed_sets()))
            songs_html = (f'<p class="pending">音頻不在 git 裡。把壓縮檔解壓到這台機器，使 <code>{place}</code> '
                          "裡有 manifest.json 和每首歌的 mp3，然後重新整理。</p>" + songs_html)
        stamp = f'<p class="meter">清單建立於 {html.escape(data["created"])}。重新整理頁面可看到新生成的軌。</p>'
    download = download_note(file_prefix, ready_total)
    note = ""
    if root is not None:
        loss = read_json(Path(root) / "loss.json")
        if loss and loss.get("base") is not None and loss.get("l2") is not None:
            note += (f'<p class="meter">Suno 原曲的 v9 碼，{int(loss["songs"])} 首，這些歌不在 L1–L4 的訓練裡。'
                     f'原版基模 loss {float(loss["base"]):.3f}，L2 {float(loss["l2"]):.3f}。'
                     "只算語意碼，不含歌曲結束符號。</p>")
    return (PAGE.replace("__SONGS__", songs_html).replace("__STAMP__", stamp)
            .replace("__NOTE__", note).replace("__DOWNLOAD__", download)
            .replace("YuE2 聽感對照", html.escape(title)))


def lyric_column(songs):
    """One scrollable column to the right of the whole player. Each song keeps its own line breaks."""
    blocks = []
    for song in songs:
        lines = str(song.get("lyrics") or "").splitlines()
        if lines:
            body = "".join(
                f'<p class="lyric-line">{html.escape(line) if line.strip() else "&#160;"}</p>' for line in lines)
        else:
            body = '<p class="lyric-line pending">沒有歌詞</p>'
        title = f'{song.get("order", "")}. {html.escape(str(song.get("id") or ""))}'
        blocks.append(f'<section class="lyric-song"><h3>{title}</h3><div class="lyric-scroll">{body}</div></section>')
    return f'<aside class="lyric-col">{"".join(blocks)}</aside>'


def download_note(file_prefix, ready_total):
    """A header button on every listening page that already has audio to pack."""
    prefix = str(file_prefix or "")
    if prefix.startswith("/infer-listen/file/"):
        if not ready_total:
            return ""
        run = prefix.split("/file/", 1)[1].strip("/")
        href = "/infer-listen/pack.zip?run=" + html.escape(run, quote=True)
    elif prefix.startswith("/train-listen"):
        if not ready_total:
            return ""
        if "/file/" in prefix:
            run = prefix.split("/file/", 1)[1].strip("/")
            href = "/train-listen/pack.zip?run=" + html.escape(run, quote=True)
        else:
            href = "/train-listen/pack.zip"
    elif prefix.startswith("/suno-check"):
        if not ready_total and suno_pack() is None:
            return ""
        href = "/suno-check/pack.zip"
    elif prefix.startswith("/abc"):
        if not ready_total:
            return ""
        href = "/abc/pack.zip"
    elif prefix.startswith("/listen"):
        if not ready_total:
            return ""
        href = "/listen/pack.zip"
    else:
        return ""
    return f'<a class="pack" href="{href}">批量下載全部 mp3</a>'


def write_mp3_zip(root, dest):
    """Pack every song mp3 under root. Names that are not a listening track are left out."""
    import zipfile
    count = 0
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(Path(root).glob("*/*.mp3")):
            if not FOLDER_RE.match(path.parent.name) or not FILE_RE.match(path.name):
                continue
            archive.write(path, f"{path.parent.name}/{path.name}")
            count += 1
    return count


def resolve_file(folder, name, root=None):
    """The mp3 for /listen/file/<folder>/<name>, or None. Only names of the expected shape are served."""
    if not FOLDER_RE.match(folder) or not FILE_RE.match(name):
        return None
    root = Path(root) if root is not None else sets_dir()
    path = root / folder / name
    return path if path.is_file() else None


def parse_range(header, size):
    """(start, end) for a single 'bytes=a-b' range, None for no range, False for an unsatisfiable one."""
    if not header or not header.startswith("bytes="):
        return None
    spec = header[6:].split(",")[0].strip()
    first, _, last = spec.partition("-")
    try:
        if first == "":
            length = int(last)
            if length <= 0:
                return False
            return max(0, size - length), size - 1
        start = int(first)
        end = int(last) if last else size - 1
    except ValueError:
        return None
    end = min(end, size - 1)
    if start >= size or start > end:
        return False
    return start, end


PAGE = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>YuE2 聽感對照</title>
<link rel="icon" type="image/png" href="/website_pic.png">
<style>
body{font-family:system-ui,-apple-system,"Noto Sans CJK TC","Microsoft JhengHei",sans-serif;margin:0;background:#f5f6f8;color:#1d2330}
header{background:#fff;border-bottom:1px solid #dde1e8;padding:12px 20px;position:sticky;top:0;z-index:2;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header img.brand{width:36px;height:36px;display:block;flex:none}
header a{color:#2556c4;text-decoration:none}
main{max-width:1360px;margin:0 auto;padding:16px 20px 60px}
.stage{display:flex;align-items:flex-start;gap:16px}
.play{flex:1 1 980px;min-width:0;max-width:980px}
.lyric-col{flex:0 0 320px;width:320px;position:sticky;top:64px;max-height:calc(100vh - 80px);overflow:auto;display:flex;flex-direction:column;gap:12px}
.lyric-song{background:#fff;border:1px solid #dde1e8;border-radius:8px;padding:10px 12px}
.lyric-song h3{margin:0 0 6px;font-size:14px}
.lyric-scroll{max-height:240px;overflow:auto}
.lyric-line{margin:0;font-size:13px;line-height:1.5;min-height:1.5em}
.song{background:#fff;border:1px solid #dde1e8;border-radius:8px;padding:12px 16px;margin:14px 0}
.song h2{font-size:17px;margin:0 0 4px}.song h2 small{color:#6b7280;font-weight:400;margin-left:10px;font-size:13px}
.style{color:#6b7280;font-size:13px;margin:0 0 8px}
.row{display:flex;align-items:flex-start;gap:14px;padding:8px 0;border-top:1px solid #eef0f4}
.label{flex:0 0 280px;width:280px;min-width:280px;max-width:280px;font-size:14px}
.label strong,.label small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.label small{color:#6b7280;font-size:12px;line-height:1.35;margin-top:2px}
.wave{flex:1;min-width:0;display:flex;gap:8px;align-items:center}
audio{display:none}
.transport{display:flex;flex-direction:column;gap:4px;flex:none;width:78px}
.transport button{appearance:none;border:0;background:#2556c4;color:#fff;border-radius:8px;padding:6px 0;font:600 13px/1 sans-serif;cursor:pointer}
.transport .restart-btn{background:#e8edf5;color:#1d2330}
.play-time{font:600 11px/1.2 ui-monospace,Menlo,Consolas,monospace;color:#6b7280;text-align:center}
.spec-wrap{flex:1;min-width:0}
.spec-box{position:relative;max-width:100%;cursor:pointer;touch-action:none}
canvas.spec{display:block;width:100%;height:96px;background:#1c1915;border-radius:8px}
.spec-loading{position:absolute;left:0;top:0;right:0;height:96px;display:flex;align-items:center;justify-content:center;color:#f7f4ee;background:#1c1915;border-radius:8px;font-size:13px}
.spec-loading[hidden]{display:none}
.playhead{position:absolute;top:0;bottom:0;width:16px;margin-left:-8px;cursor:ew-resize}
.playhead[hidden]{display:none}
.playhead::after{content:"";position:absolute;left:7px;top:0;bottom:0;width:2px;background:#fffdf9}
header button.tool{appearance:none;border:1px solid #dde1e8;background:#fff;border-radius:8px;padding:4px 8px;cursor:pointer}
header a.pack{background:#2556c4;color:#fff;border-radius:8px;padding:6px 12px;font:600 13px/1 sans-serif;text-decoration:none}
.pending{color:#9aa1ad;font-size:13px}
.meter{color:#6b7280;font-size:13px;margin:6px 0}
.row.playing{background:#eef4ff}
@media(max-width:760px){.row{flex-direction:column}.label,.wave{flex:none;width:100%}.stage{flex-direction:column}.play,.lyric-col{flex:none;width:100%;max-width:none;position:static;max-height:none}}
</style></head><body>
<header><img class="brand" src="/website_pic.png" alt=""><strong>YuE2 聽感對照</strong><a href="/">返回面板</a>
__DOWNLOAD__
<button class="tool" id="view-mode" type="button">圖形：波形</button>
<button class="tool" id="spec-mode" type="button">寬度：等寬</button>
<label><input type="checkbox" id="sync" checked> 按播放時接著同一個時間點</label></header>
<main>__STAMP__
__NOTE__
<p class="meter">點波形或拖曳白線，會從那個位置開始播放。同一首歌的波形等寬對齊；改成「按長度」後，相同的橫向位置是相同的時間。</p>
__SONGS__
</main>
<script>
(function(){
  var SPEC_FFT = 512, SPEC_ROWS = 96, SPEC_HANN = new Float32Array(SPEC_FFT);
  for (var i = 0; i < SPEC_FFT; i++) SPEC_HANN[i] = 0.5 * (1 - Math.cos(2 * Math.PI * i / (SPEC_FFT - 1)));
  var cache = {}, specMode = "equal", viewMode = "wave", dragging = "", queue = [], busy = false;
  function fft(real, imag) {
    var n = real.length, i, j, bit, len, ang, wrLen, wiLen, wr, wi, k, ur, ui, vr, vi, next;
    for (i = 1, j = 0; i < n; i++) {
      bit = n >> 1;
      for (; j & bit; bit >>= 1) j ^= bit;
      j ^= bit;
      if (i < j) { ur = real[i]; real[i] = real[j]; real[j] = ur; ui = imag[i]; imag[i] = imag[j]; imag[j] = ui; }
    }
    for (len = 2; len <= n; len <<= 1) {
      ang = -2 * Math.PI / len; wrLen = Math.cos(ang); wiLen = Math.sin(ang);
      for (i = 0; i < n; i += len) {
        wr = 1; wi = 0;
        for (k = 0; k < len / 2; k++) {
          ur = real[i + k]; ui = imag[i + k];
          vr = real[i + k + len / 2] * wr - imag[i + k + len / 2] * wi;
          vi = real[i + k + len / 2] * wi + imag[i + k + len / 2] * wr;
          real[i + k] = ur + vr; imag[i + k] = ui + vi;
          real[i + k + len / 2] = ur - vr; imag[i + k + len / 2] = ui - vi;
          next = wr * wrLen - wi * wiLen; wi = wr * wiLen + wi * wrLen; wr = next;
        }
      }
    }
  }
  function analyze(buffer) {
    var i, rate = buffer.sampleRate, left = buffer.getChannelData(0);
    var right = buffer.numberOfChannels > 1 ? buffer.getChannelData(1) : null;
    var stride = Math.max(1, Math.round(rate / 12000)), count = Math.floor(left.length / stride);
    var mono = new Float32Array(count), at, col, start, end, low, high, sample;
    for (i = 0; i < count; i++) { at = i * stride; mono[i] = right ? (left[at] + right[at]) * 0.5 : left[at]; }
    var waveCols = 1400, wave = new Float32Array(waveCols * 2), chunk = Math.max(1, Math.floor(count / waveCols));
    for (col = 0; col < waveCols; col++) {
      start = col * chunk; end = Math.min(count, start + chunk); low = 0; high = 0;
      if (end > start) {
        low = high = mono[start];
        for (i = start + 1; i < end; i++) { sample = mono[i]; if (sample < low) low = sample; if (sample > high) high = sample; }
      }
      wave[col * 2] = low; wave[col * 2 + 1] = high;
    }
    var maxCols = 960, hop = Math.floor((count - SPEC_FFT) / maxCols); if (hop < 128) hop = 128;
    var cols = Math.max(1, Math.floor((Math.max(count, SPEC_FFT) - SPEC_FFT) / hop));
    var map = new Float32Array(cols * SPEC_ROWS), real = new Float32Array(SPEC_FFT), imag = new Float32Array(SPEC_FFT);
    var half = SPEC_FFT / 2, peak = 1e-8, row, b0, b1, bin, acc, mag;
    for (col = 0; col < cols; col++) {
      start = col * hop;
      for (i = 0; i < SPEC_FFT; i++) { real[i] = (start + i < count ? mono[start + i] : 0) * SPEC_HANN[i]; imag[i] = 0; }
      fft(real, imag);
      for (row = 0; row < SPEC_ROWS; row++) {
        b0 = Math.floor(row * half / SPEC_ROWS); b1 = Math.max(b0 + 1, Math.floor((row + 1) * half / SPEC_ROWS)); acc = 0;
        for (bin = b0; bin < b1; bin++) acc += real[bin] * real[bin] + imag[bin] * imag[bin];
        mag = Math.sqrt(acc / (b1 - b0)); map[col * SPEC_ROWS + row] = mag; if (mag > peak) peak = mag;
      }
    }
    return { map: map, cols: cols, rows: SPEC_ROWS, duration: buffer.duration, peak: peak, wave: wave, waveCols: waveCols };
  }
  function paintWave(canvas, spec, cssWidth) {
    var height = 96, dpr = window.devicePixelRatio || 1, width = Math.max(80, Math.floor(cssWidth));
    canvas.style.width = width + "px"; canvas.style.height = height + "px";
    canvas.width = Math.floor(width * dpr); canvas.height = Math.floor(height * dpr);
    var ctx = canvas.getContext("2d"), mid = canvas.height / 2, x, c, top, bottom;
    ctx.fillStyle = "#1c1915"; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "rgba(247,244,238,.28)"; ctx.beginPath(); ctx.moveTo(0, mid); ctx.lineTo(canvas.width, mid); ctx.stroke();
    ctx.fillStyle = "#d7efe4";
    for (x = 0; x < canvas.width; x++) {
      c = Math.min(spec.waveCols - 1, Math.floor(x / canvas.width * spec.waveCols));
      top = mid - spec.wave[c * 2 + 1] * mid * 0.9; bottom = mid - spec.wave[c * 2] * mid * 0.9;
      ctx.fillRect(x, top, 1, Math.max(1, bottom - top));
    }
  }
  function paintSpec(canvas, spec, cssWidth) {
    var height = 96, dpr = window.devicePixelRatio || 1, width = Math.max(80, Math.floor(cssWidth));
    canvas.style.width = width + "px"; canvas.style.height = height + "px";
    canvas.width = Math.floor(width * dpr); canvas.height = Math.floor(height * dpr);
    var ctx = canvas.getContext("2d"), image = ctx.createImageData(canvas.width, canvas.height), data = image.data;
    var y, x, row, col, mag, level, offset;
    for (y = 0; y < canvas.height; y++) {
      row = spec.rows - 1 - Math.min(spec.rows - 1, Math.floor(y / canvas.height * spec.rows));
      for (x = 0; x < canvas.width; x++) {
        col = Math.min(spec.cols - 1, Math.floor(x / canvas.width * spec.cols));
        mag = spec.map[col * spec.rows + row] / spec.peak;
        level = Math.max(0, Math.min(1, (Math.log10(mag + 1e-6) * 20 + 72) / 72));
        offset = (y * canvas.width + x) * 4;
        data[offset] = Math.min(255, level * 250);
        data[offset + 1] = Math.min(255, Math.max(0, level - 0.18) * 300);
        data[offset + 2] = Math.min(255, Math.max(0, level - 0.55) * 220);
        data[offset + 3] = 255;
      }
    }
    ctx.putImageData(image, 0, 0);
  }
  function layout() {
    [].slice.call(document.querySelectorAll(".song")).forEach(function(song) {
      var canvases = [].slice.call(song.querySelectorAll("canvas.spec"));
      var maxDuration = 1, full = 640, host = song.querySelector(".spec-wrap");
      canvases.forEach(function(canvas) { var spec = cache[canvas.dataset.id]; if (spec) maxDuration = Math.max(maxDuration, spec.duration); });
      if (host) full = host.clientWidth || full;
      canvases.forEach(function(canvas) {
        var spec = cache[canvas.dataset.id]; if (!spec) return;
        var width = specMode === "equal" ? full : Math.max(80, full * spec.duration / maxDuration);
        var box = canvas.parentElement, loading = box.querySelector(".spec-loading");
        if (loading) loading.hidden = true;
        box.style.width = width + "px";
        if (viewMode === "wave") paintWave(canvas, spec, width); else paintSpec(canvas, spec, width);
      });
    });
  }
  function pump() {
    if (busy) return; busy = true;
    var context = new AudioContext();
    (async function next() {
      var canvas = queue.shift();
      if (!canvas) { if (context.close) context.close(); busy = false; return; }
      try {
        var response = await fetch(canvas.dataset.src);
        cache[canvas.dataset.id] = analyze(await context.decodeAudioData(await response.arrayBuffer()));
        layout();
      } catch (error) {
        var loading = canvas.parentElement.querySelector(".spec-loading");
        if (loading) loading.textContent = "波形沒有算出來";
      }
      next();
    })();
  }
  function enqueue(song) {
    [].slice.call(song.querySelectorAll("canvas.spec")).forEach(function(canvas) {
      if (cache[canvas.dataset.id] || canvas.dataset.queued) return;
      canvas.dataset.queued = "1"; queue.push(canvas);
    });
    pump();
  }
  function audioOf(id) { return document.querySelector('audio[data-id="' + id + '"]'); }
  function buttonOf(id) { return document.querySelector('.play-btn[data-id="' + id + '"]'); }
  function clock(seconds) {
    var value = seconds && !isNaN(seconds) ? seconds : 0, minutes = Math.floor(value / 60), remain = value - minutes * 60;
    return String(minutes).padStart(2, "0") + ":" + remain.toFixed(1).padStart(4, "0");
  }
  function durationOf(audio) {
    if (audio.duration && !isNaN(audio.duration)) return audio.duration;
    var spec = cache[audio.dataset.id]; return spec ? spec.duration : 0;
  }
  function stopOthers(audio) {
    var from = null;
    [].slice.call(document.querySelectorAll("audio[data-id]")).forEach(function(other) {
      if (other === audio) return;
      if (!other.paused) { from = other; other.pause(); }
      var button = buttonOf(other.dataset.id); if (button) button.textContent = "播放";
      var row = other.closest(".row"); if (row) row.classList.remove("playing");
    });
    return from;
  }
  function playFrom(audio, copyTime) {
    var from = stopOthers(audio);
    var sync = document.getElementById("sync");
    if (copyTime && from && sync && sync.checked && audio.closest(".song") === from.closest(".song")) {
      try { audio.currentTime = from.currentTime; } catch (error) {}
    }
    var pending = audio.play(); if (pending && pending.catch) pending.catch(function(){});
    var button = buttonOf(audio.dataset.id); if (button) button.textContent = "暫停";
    var row = audio.closest(".row"); if (row) row.classList.add("playing");
  }
  function seekTo(canvas, clientX) {
    var audio = audioOf(canvas.dataset.id); if (!audio) return;
    var rect = canvas.getBoundingClientRect();
    var ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    var duration = durationOf(audio); if (!duration) return;
    try { audio.currentTime = ratio * duration; } catch (error) {}
    var head = canvas.parentElement.querySelector(".playhead");
    if (head) { head.style.left = (ratio * 100) + "%"; head.hidden = false; }
  }
  [].slice.call(document.querySelectorAll(".play-btn")).forEach(function(button) {
    button.onclick = function() {
      var audio = audioOf(button.dataset.id); if (!audio) return;
      if (!audio.paused) { audio.pause(); button.textContent = "播放"; var row = audio.closest(".row"); if (row) row.classList.remove("playing"); return; }
      playFrom(audio, true);
    };
  });
  [].slice.call(document.querySelectorAll(".restart-btn")).forEach(function(button) {
    button.onclick = function() {
      var audio = audioOf(button.dataset.id); if (!audio) return;
      stopOthers(audio); try { audio.currentTime = 0; } catch (error) {}
      playFrom(audio, false);
    };
  });
  [].slice.call(document.querySelectorAll(".spec-box")).forEach(function(box) {
    var canvas = box.querySelector("canvas");
    box.onpointerdown = function(event) {
      if (event.button !== 0) return;
      var audio = audioOf(canvas.dataset.id);
      box._paused = !audio || audio.paused;
      dragging = canvas.dataset.id; box.setPointerCapture(event.pointerId); seekTo(canvas, event.clientX);
    };
    box.onpointermove = function(event) { if (dragging === canvas.dataset.id) seekTo(canvas, event.clientX); };
    box.onpointerup = function() {
      if (dragging !== canvas.dataset.id) return; dragging = "";
      var audio = audioOf(canvas.dataset.id);
      if (audio && box._paused) playFrom(audio, false);
    };
    box.onpointercancel = function() { if (dragging === canvas.dataset.id) dragging = ""; };
  });
  document.getElementById("view-mode").onclick = function() {
    viewMode = viewMode === "wave" ? "spec" : "wave";
    this.textContent = viewMode === "wave" ? "圖形：波形" : "圖形：頻譜";
    layout();
  };
  document.getElementById("spec-mode").onclick = function() {
    specMode = specMode === "equal" ? "relative" : "equal";
    this.textContent = specMode === "equal" ? "寬度：等寬" : "寬度：按長度";
    layout();
  };
  window.addEventListener("resize", function() { if (Object.keys(cache).length) layout(); });
  setInterval(function() {
    [].slice.call(document.querySelectorAll("canvas.spec")).forEach(function(canvas) {
      var audio = audioOf(canvas.dataset.id), head = canvas.parentElement.querySelector(".playhead");
      var stamp = document.querySelector('.play-time[data-id="' + canvas.dataset.id + '"]');
      if (!audio) return;
      var duration = durationOf(audio);
      if (stamp) stamp.textContent = clock(audio.currentTime) + "/" + clock(duration);
      if (!head || !duration || dragging === canvas.dataset.id) return;
      head.style.left = (audio.currentTime / duration * 100) + "%"; head.hidden = false;
    });
  }, 100);
  if ("IntersectionObserver" in window) {
    var observer = new IntersectionObserver(function(entries) {
      entries.forEach(function(entry) { if (entry.isIntersecting) enqueue(entry.target); });
    }, { rootMargin: "300px" });
    [].slice.call(document.querySelectorAll(".song")).forEach(function(song) { observer.observe(song); });
  } else {
    [].slice.call(document.querySelectorAll(".song")).forEach(enqueue);
  }
})();
</script></body></html>
"""
