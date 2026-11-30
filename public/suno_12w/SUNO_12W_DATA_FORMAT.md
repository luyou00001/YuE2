# Suno 12w 训练数据格式说明

> 面向：负责数据处理的 agent / 写训练代码的同学
> 最后更新：2026-11-30
> 本文档描述的是**已上传到 OBS 的正式数据集**，以及它在 110 源盘上的原始形态。

---

## 1. 一句话概览

一份「歌词 → 歌曲」的条件生成数据集。每首歌是一个混音 mp3，配一条 jsonl 记录，
记录里给出这首歌的 style（风格标签串）和按段落切分的歌词（section + text）。
音频和 jsonl 通过 `{song_id}_{track_index}.mp3` 这个文件名一一对应。

- 语言：中文（`suno_cn_*`）+ 英文（`suno_en_*`）
- 规模：**58,720 首**，**116,122 个 track 文件**（每首通常 2 个 track：0 和 1）
- 音频总量：约 **560 GB**（mp3）
- 只包含**有歌词**的歌/曲目；无歌词的已剔除

---

## 2. 数据位置

### 2.1 源盘（110 服务器，只读参考）

```
/hdd/hdd_1/jzhao/wav/
├── suno_wav/                 # 混音音频，118,682 个 mp3（全量 59,341 首，含无歌词的）
├── train_cn.jsonl            # 中文训练集原始 jsonl（49,516 行）
├── train_en.jsonl            # 英文训练集原始 jsonl（66,621 行）
├── val_cn.jsonl              # 中文验证集（123 行）
└── val_en.jsonl              # 英文验证集（124 行）
```

> 注意：源盘 `suno_wav/` 里是**全量** 118,682 个文件；上传到 OBS 的只是其中有歌词的 116,122 个。

### 2.2 正式数据集（163 服务器 `/cache` → OBS）

```
/cache/suno_12w/
├── suno_12w.jsonl            # 清洗后的训练 jsonl（116,122 行）
└── suno_wav/
    ├── batch_00000/
    │   ├── batch_00000/      # 100 个 mp3
    │   ├── batch_00100/      # 100 个 mp3
    │   └── ...               # batch_09900/
    ├── batch_10000/
    │   └── ...
    └── ...
```

OBS 对应路径（base）：

```
s3://bucket-1857/z60109380/sun_data_processing/suno_12w
```

OBS 上的结构与 `/cache/suno_12w` 完全一致（`suno_12w.jsonl` 与 `suno_wav/` 同级）。

> 说明：`/cache` 是临时落地盘，每批同步到 OBS 后会被删除以节省空间；
> **OBS 才是持久副本**。训练时请从 OBS 拉取，或先 `moxing.file.copy_parallel` 到本地。

---

## 3. 目录树 / 分片规则

音频按**文件序号**（不是 song_id）做两级分片，便于分批传输和并行读取：

| 层级 | 命名 | 含义 |
|---|---|---|
| 第一层 | `batch_XXXXX` | 每 **10,000** 个文件一个顶层 batch |
| 第二层 | `batch_YYYYY` | 每 **100** 个文件一个子目录 |
| 文件 | `{song_id}_{track_index}.mp3` | 实际音频 |

规则：文件按 `(song_id, track_index)` 字典序排序后编号 `idx = 0,1,2,...`，
- 顶层 batch 名 = `idx // 10000 * 10000`
- 子目录名 = `idx // 100 * 100`

因此目录名是**全局文件序号**，不是每层从 0 重数。例如：

```
suno_wav/batch_00000/batch_00000/suno_cn_000001_0.mp3   # idx 0
suno_wav/batch_00000/batch_00100/suno_cn_000XXX_0.mp3   # idx 100~199
suno_wav/batch_10000/batch_10000/...                    # idx 10000~10099
```

分片统计：

- 顶层 batch：`batch_00000` ~ `batch_110000`，共 12 个
- 前 11 个 batch 各 100 个子目录（共 1,000 个文件）
- 最后一个 `batch_110000` 只有 62 个子目录（6,122 个文件）
- 子目录总数：1,162

> **重要**：文件名里的 `song_id` 和 `track_index` 才是唯一键；目录路径只是分片，
> 不要从路径推断任何语义。读取时建议直接遍历所有 `*.mp3`，用文件名 join jsonl。

---

## 4. 音频文件

- 格式：**mp3**（注意：目录名虽然叫 `suno_wav`，但文件实际是 mp3）
- 命名：`{song_id}_{track_index}.mp3`，例如 `suno_cn_013117_0.mp3`、`suno_en_005388_1.mp3`
- `song_id` 形如 `suno_cn_013117` / `suno_en_005388`
- `track_index` 为 `0` 或 `1`（同一首歌的两个不同生成版本/轨道）
- 每首歌通常有 2 个 track；少数只有 1 个
- 只包含**有歌词**的曲目（全空歌词的已剔除，见 §6.3）

---

## 5. jsonl 格式（正式版 `suno_12w.jsonl`）

一行一个 **track**（不是一行一首歌）。字段如下：

```json
{
  "song_id": "suno_cn_013117",
  "track_index": 0,
  "style": "Pop, Rock, Electronic, Anthemic, Uplifting, Male Vocal, Synthesizer, Drum Machine, Powerful Chorus, Motivational, Energetic",
  "sections": [
    {"section": "Intro",   "text": ""},
    {"section": "Verse 1", "text": "在喧嚣的街头 我独自踱步 心中的怒火 难以平复"},
    {"section": "Pre-Chorus1", "text": "规则我不奉行 这不是我的命运"},
    {"section": "Chorus1", "text": "..."}
  ]
}
```

### 5.1 字段定义

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `song_id` | string | 是 | 歌曲 ID，`suno_cn_*` 或 `suno_en_*` |
| `track_index` | int | 是 | 0 或 1，对应音频文件名后缀 |
| `style` | string | 是 | 英文逗号分隔的风格标签串，**不会为空** |
| `sections` | array | 是 | 段落数组，按歌曲时间顺序排列 |
| `sections[].section` | string | 是 | 段落名，见 §5.2 |
| `sections[].text` | string | 是 | 该段歌词；前奏/尾奏/纯音乐段为**空字符串** `""` |

**主键**：`(song_id, track_index)`，与音频文件一一对应。

### 5.2 section 命名

`section` 是段落类型名，共 439 种写法。常见值（按出现频次）：

```
Verse 1, Verse 2, Intro, Outro, Pre-Chorus1, Pre-Chorus2,
Chorus1, Chorus2, Bridge, Chorus (Outro), Chorus3, Pre-Chorus3,
Chorus (Outro)1, Bridge1, Chorus4, ...
```

规律：基础类型 + 可选序号。基础类型包括 `Intro`、`Verse`、`Pre-Chorus`、
`Chorus`、`Bridge`、`Outro`、`Chorus (Outro)` 等；序号可能是阿拉伯数字（`1`、`2`）
或直接拼在后面（`Bridge1`、`Chorus (Outro)2`）。

- 每 track 的 section 数：最少 0，最多 162，平均约 11.7
- 段落顺序即时间顺序（源数据里还带 `startS/endS`，但正式版已去掉，见 §6.2）
- `Intro` / `Outro` 等纯音乐段 `text` 通常为 `""`

> 训练代码若需要「段落类型」而非「带序号的段落名」，建议自定义映射（如去掉尾部数字），
> 但请保留原始 `section` 字段，不要覆盖。

### 5.3 style 与语言

- `style` 是英文风格描述串，例如 `"Pop, Rock, Electronic, Anthemic, ..."`
- **语言标记**：正式版 `style` 里**不保证**含 `Mandarin` / `Chinese` 字样。
  原始数据里只有 232 行含 `Mandarin`、764 行含 `Chinese`（绝大部分没有）。
- **约定**：下游准备脚本在 `style` 不含 `Mandarin` 或 `Chinese` 时，**自动在开头加 `Mandarin, `**。
  也就是说，中文歌（`suno_cn_*`）的最终输入 style 应以 `Mandarin, ...` 呈现；
  英文歌（`suno_en_*`）不应被加 `Mandarin`。
  > 这条规则由数据准备脚本负责实现，**jsonl 本身不做改动**。

### 5.4 语言判定

用 `song_id` 前缀判断，最可靠：

- `suno_cn_*` → 中文
- `suno_en_*` → 英文

不要用 `style` 或歌词内容去猜语言。

---

## 6. 与原始 jsonl 的差异（清洗规则）

正式版 `suno_12w.jsonl` 由源盘 `train_cn.jsonl` + `train_en.jsonl` 清洗合并而来。
如果你要看原始字段，去源盘；训练请用正式版。

### 6.1 已删除的字段

原始每行还包含以下字段，**正式版全部删除**：

| 删除字段 | 原内容 |
|---|---|
| `audio_path` | 原始相对路径（如 `suno_cn_songs/suno_cn_013117_0.mp3`）——注意目录名和实际 `suno_wav` 不一致，**不可直接使用** |
| `style_sim` | 风格相似度浮点值 |
| `sections[].desc` | 该段落的英文文字描述（很长） |
| `sections[].startS` | 段落起始秒 |
| `sections[].endS` | 段落结束秒 |

> `audio_path` 的目录前缀是 `suno_cn_songs/` / `suno_en_songs/`，与正式数据集的
> `suno_wav/batch_*/batch_*/` 完全不同。**不要用 `audio_path` 拼路径**，
> 请用 `song_id + track_index` 自己拼文件名，再在 `suno_wav/` 下按文件名查找。

### 6.2 保留的字段

只保留：`song_id`、`track_index`、`style`、`sections[{section, text}]`。

### 6.3 剔除规则

- **全空歌词的 track 被剔除**：若某行所有 `sections[].text` 都是空字符串（或 `sections` 为空），
  该 track 不进正式版，其音频也不上传。
  - 原始 116,137 行 → 剔除 15 行 → 正式版 **116,122 行**
- **无歌词的歌不上传**：源盘 `suno_wav/` 全量 118,682 个文件里，
  没有对应 jsonl 记录（或全空歌词）的约 2,560 个文件未上传。
- 验证集（`val_cn.jsonl` / `val_en.jsonl`）**本次未纳入**正式数据集。

---

## 7. 数量核对表

| 项目 | 数值 |
|---|---|
| 源盘 `suno_wav/` 全量文件 | 118,682（59,341 首） |
| 原始 train 行数（cn+en） | 116,137 |
| 其中 cn 行 / en 行 | 49,516 / 66,621 |
| 全空歌词剔除 | 15 行 |
| **正式版 jsonl 行数** | **116,122** |
| **上传音频文件数** | **116,122**（track0+1） |
| 涉及歌曲数 | 58,720 |
| track_index 分布 | 0: 58,069 / 1: 58,068（清洗前） |
| 音频总量 | ≈ 560 GB |
| 顶层 batch 数 | 12 |
| 子目录数 | 1,162 |

---

## 8. 加载示例

```python
import json, os, glob

DATA_ROOT = "/cache/suno_12w"          # 或从 OBS 拉下来的本地目录
JSONL     = os.path.join(DATA_ROOT, "suno_12w.jsonl")

# 1) 读 jsonl，建 (song_id, track_index) -> 记录 的索引
index = {}
with open(JSONL, encoding="utf-8") as f:
    for line in f:
        r = json.loads(line)
        index[(r["song_id"], r["track_index"])] = r

# 2) 遍历音频，用文件名 join
for path in glob.glob(os.path.join(DATA_ROOT, "suno_wav", "batch_*", "batch_*", "*.mp3")):
    fname = os.path.basename(path)                 # suno_cn_013117_0.mp3
    stem  = fname[:-4]                             # suno_cn_013117_0
    song_id, track_index = stem.rsplit("_", 1)
    track_index = int(track_index)
    rec = index.get((song_id, track_index))
    if rec is None:
        continue                                   # 理论上不会有（已对齐）
    style   = rec["style"]
    lang    = "Mandarin" if song_id.startswith("suno_cn") else "English"
    if lang == "Mandarin" and ("Mandarin" not in style and "Chinese" not in style):
        style = "Mandarin, " + style               # 按 §5.3 约定
    lyrics = [(s["section"], s["text"]) for s in rec["sections"]]
    # ... 你的训练逻辑
```

---

## 9. 给训练代码的注意事项（要点）

1. **主键是 `(song_id, track_index)`**，不是 song_id。同一首歌两个 track 是两条独立样本。
2. **音频是 mp3**，目录名 `suno_wav` 有误导性。
3. **不要用原始 `audio_path`**（目录名对不上），自己用 `{song_id}_{track_index}.mp3` 拼。
4. **一行 = 一个 track**，不是一首歌。
5. **`text` 为空字符串是合法的**（Intro/Outro 等），不要当缺失值丢弃整条样本；
   但若整条所有 section 都空，则该 track 本就不在正式版里。
6. **style 语言前缀由准备脚本加**：cn 缺 Mandarin/Chinese 时补 `Mandarin, `；en 不加。
7. **section 名带序号**（`Verse 1`、`Chorus2`、`Bridge1`…），如需归一化请另做映射，勿改原字段。
8. **`sections` 顺序即时间顺序**，已无时间戳，需要时间信息得回源盘取 `startS/endS`。
9. 正式版**不含验证集**；需要 val 请另行从源盘 `val_cn.jsonl` / `val_en.jsonl` 处理。
10. OBS 是持久副本，`/cache` 是临时的（会被清理），训练请从 OBS 取数。

---

## 10. 复现 / 溯源

- 源盘：`/hdd/hdd_1/jzhao/wav/`（110 服务器，只读）
- 清洗 + 分片脚本产出：`/tmp/suno_12w.jsonl`、`/tmp/map_full.json`（110 上）
- 上传流程：110 → rsync → 163 `/cache/suno_12w` → moxing → OBS
- 上传时间：2026-11-30
- 若需重新生成，按 §6 清洗规则 + §3 分片规则重跑即可。
