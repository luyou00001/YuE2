"""Page content: replies (Markdown), the Git sync steps and the code tree."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from . import system
from .config import ROOT, panel_path


def reply_text():
    path = ROOT / "agent_instructions.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return "尚無回答。"


SYNC_STEPS = (
    ("ssh", "SSH"),
    ("pull", "拉取"),
    ("dirty", "檢查"),
    ("repo", "建庫"),
    ("remote", "遠端"),
    ("push", "推送"),
    ("verify", "核對"),
    ("done", "完成"),
)


TREE_CACHE = {"head": None, "html": "", "count": ""}
SHOW_CACHE = {"head": None, "text": ""}


def sync_record():
    path = panel_path("sync_status.json")
    if not path.is_file():
        return {}
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return info if isinstance(info, dict) else {}


def sync_parts():
    info = sync_record()
    state = str(info.get("state") or "unknown")
    step = str(info.get("step") or "")
    sha = str(info.get("sha") or "")
    when = str(info.get("time") or "")
    labels = {"syncing": "正在同步", "synced": "已同步", "unknown": "尚無同步記錄"}
    head = f"{labels.get(state, state)}    {when or '無'}    {sha}".strip()
    order = [key for key, _title in SYNC_STEPS]
    if state == "synced" or step == "done":
        cursor = len(order)
    elif step in order:
        cursor = order.index(step)
    else:
        cursor = -1
    rows = []
    for index, (_key, title) in enumerate(SYNC_STEPS):
        if index < cursor:
            klass = "done"
        elif index == cursor:
            klass = "current"
        else:
            klass = "wait"
        rows.append(
            f'<li class="sync-step {klass}">{html.escape(title)}</li>'
        )
    return head, "".join(rows)


def change_map():
    info = sync_record()
    state = str(info.get("state") or "unknown")
    raw = info.get("files") if isinstance(info.get("files"), list) else None
    lines = [str(item) for item in raw if str(item).strip()] if raw else []
    if not lines and state != "syncing":
        head = system.git_summary()["head_full"]
        if SHOW_CACHE["head"] != head:
            SHOW_CACHE.update(head=head, text=system.git_text(["show", "--name-status", "--pretty=format:", "-1"]))
        lines = [line for line in SHOW_CACHE["text"].splitlines() if line.strip()]
    marks = {}
    for line in lines:
        parts = [part.strip() for part in line.split("\t") if part.strip()]
        if len(parts) < 2:
            continue
        letter = parts[0][0]
        if letter == "R" and len(parts) >= 3:
            marks[parts[2]] = "R"
            marks.setdefault(parts[1], "D")
        elif letter in {"A", "M", "D", "R", "C"}:
            marks[parts[-1]] = letter
        else:
            marks[parts[-1]] = "M"
    return marks


def render_file_tree(listing, marks):
    files = [line.strip() for line in listing.splitlines() if line.strip()]
    root = {}

    def ensure(path, letter):
        node = root
        parts = path.split("/")
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = letter

    seen = set(files)
    for path in files:
        ensure(path, marks.get(path, ""))
    for path, letter in marks.items():
        if path not in seen:
            ensure(path, letter)
    if not root:
        return "<p class='meter'>沒有讀到代碼樹</p>", "沒有讀到代碼樹"

    def tally(node):
        counts = {}
        for value in node.values():
            if isinstance(value, dict):
                for key, count in tally(value).items():
                    counts[key] = counts.get(key, 0) + count
            elif value:
                counts[value] = counts.get(value, 0) + 1
        return counts

    def file_count(node):
        total = 0
        for value in node.values():
            total += file_count(value) if isinstance(value, dict) else 1
        return total

    def tags(counts):
        return "".join(
            f'<span class="tag tag-{html.escape(letter)}">{html.escape(letter)} {counts[letter]}</span>'
            for letter in ("A", "M", "D", "R", "C")
            if counts.get(letter)
        )

    def walk(node, root=False):
        def sort_key(name):
            value = node[name]
            changed = bool(tally(value)) if isinstance(value, dict) else bool(value)
            return (not isinstance(value, dict), not changed, name.lower())

        chunks = []
        for name in sorted(node, key=sort_key):
            value = node[name]
            safe = html.escape(name)
            if isinstance(value, dict):
                counts = tally(value)
                hit = " hit" if counts else ""
                opened = " open" if counts else ""
                chunks.append(
                    "<li><details class=\"dir{hit}\"{opened}>"
                    "<summary><i class=\"chev\"></i><span class=\"name\">{name}/</span>{tags}"
                    "<span class=\"meta\">{count}</span></summary>{children}</details></li>".format(
                        hit=hit,
                        opened=opened,
                        name=safe,
                        tags=tags(counts),
                        count=file_count(value),
                        children=walk(value),
                    )
                )
            else:
                hit = " hit" if value else ""
                tag = f'<span class="tag tag-{html.escape(value)}">{html.escape(value)}</span>' if value else ""
                chunks.append(
                    f'<li><div class="file{hit}">{tag}<span class="name">{safe}</span></div></li>'
                )
        klass = ' class="tree"' if root else ""
        return f"<ul{klass}>{''.join(chunks)}</ul>"

    chips = "".join(
        f'<span class="chip tag-{html.escape(letter)}">{html.escape(f"{letter} {Path(path).name}")}</span>'
        for path, letter in sorted(marks.items())
    )
    caption = (
        f'<span class="tree-label">代碼樹 {file_count(root)} 個文件，本次變更：</span>'
        f'<span class="chip-row">{chips}</span>'
    )
    return walk(root, True), caption


def code_tree():
    marks = change_map()
    head = system.git_summary()["head_full"]
    signature = head + "|" + ",".join(f"{path}:{marks[path]}" for path in sorted(marks))
    if TREE_CACHE["head"] == signature and TREE_CACHE["html"]:
        return TREE_CACHE["html"], signature, TREE_CACHE["count"]
    html_tree, count = render_file_tree(system.git_text(["ls-files"]), marks)
    TREE_CACHE["head"] = signature
    TREE_CACHE["html"] = html_tree
    TREE_CACHE["count"] = count
    return html_tree, signature, count


def render_markdown(text):
    def inline(value):
        escaped = html.escape(value)
        parts = []
        position = 0
        pattern = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)]+)\)")
        for match in pattern.finditer(escaped):
            parts.append(escaped[position:match.start()])
            if match.group(1) is not None:
                parts.append(f"<code>{match.group(1)}</code>")
            elif match.group(2) is not None:
                parts.append(f"<strong>{match.group(2)}</strong>")
            else:
                parts.append(f'<a href="{match.group(4)}">{match.group(3)}</a>')
            position = match.end()
        parts.append(escaped[position:])
        return "".join(parts)

    def table_cells(line):
        body = line.strip()
        if body.startswith("|"):
            body = body[1:]
        if body.endswith("|"):
            body = body[:-1]
        return [cell.strip() for cell in body.split("|")]

    def table_separator(line):
        cells = table_cells(line)
        return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)

    lines = text.splitlines()
    blocks = []
    paragraph = []
    index = 0

    def flush_paragraph():
        if paragraph:
            blocks.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if line.startswith("```"):
            flush_paragraph()
            index += 1
            code_lines = []
            while index < len(lines) and not lines[index].startswith("```"):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            blocks.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
            continue
        if line.startswith("### "):
            flush_paragraph()
            blocks.append("<h3>" + inline(line[4:]) + "</h3>")
        elif line.startswith("## "):
            flush_paragraph()
            blocks.append("<h2>" + inline(line[3:]) + "</h2>")
        elif line.startswith("# "):
            flush_paragraph()
            blocks.append("<h1>" + inline(line[2:]) + "</h1>")
        elif line.startswith("- "):
            flush_paragraph()
            items = []
            while index < len(lines) and lines[index].startswith("- "):
                items.append("<li>" + inline(lines[index][2:]) + "</li>")
                index += 1
            blocks.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif re.match(r"\d+\. ", line):
            flush_paragraph()
            items = []
            while index < len(lines) and re.match(r"\d+\. ", lines[index]):
                items.append("<li>" + inline(re.sub(r"^\d+\. ", "", lines[index])) + "</li>")
                index += 1
            blocks.append("<ol>" + "".join(items) + "</ol>")
            continue
        elif line.startswith("> "):
            flush_paragraph()
            quotes = []
            while index < len(lines) and lines[index].startswith("> "):
                quotes.append(inline(lines[index][2:]))
                index += 1
            blocks.append("<blockquote><p>" + "<br>".join(quotes) + "</p></blockquote>")
            continue
        elif line.strip() in {"---", "***"}:
            flush_paragraph()
            blocks.append("<hr>")
        elif "|" in line and index + 1 < len(lines) and table_separator(lines[index + 1]):
            flush_paragraph()
            header = table_cells(line)
            index += 2
            body = []
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                cells = table_cells(lines[index])
                body.append("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in cells) + "</tr>")
                index += 1
            head = "<tr>" + "".join(f"<th>{inline(cell)}</th>" for cell in header) + "</tr>"
            blocks.append('<div class="md-table"><table><thead>' + head + "</thead><tbody>" + "".join(body) + "</tbody></table></div>")
            continue
        elif line.strip():
            paragraph.append(line.strip())
        else:
            flush_paragraph()
        index += 1
    flush_paragraph()
    return "".join(blocks)


REPLY_CACHE = {"stamp": None, "items": [], "html": {}}


def reply_stamp():
    """Changes whenever a reply is appended (the jsonl) or, without a jsonl, when agent_instructions.md changes."""
    parts = []
    for path in (ROOT / "public" / "panel_replies.jsonl", ROOT / "agent_instructions.md"):
        try:
            info = path.stat()
            parts.append(f"{info.st_mtime_ns}-{info.st_size}")
        except OSError:
            parts.append("none")
    return "|".join(parts)


def reply_items():
    """[{time, text}] of every reply, read again only when the files change."""
    stamp = reply_stamp()
    if REPLY_CACHE["stamp"] == stamp:
        return REPLY_CACHE["items"]
    path = ROOT / "public" / "panel_replies.jsonl"
    items = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("text"):
                items.append({"time": item.get("time") or "", "text": item["text"]})
    if not items:
        items.append({"time": "", "text": reply_text()})
    REPLY_CACHE.update(stamp=stamp, items=items, html={})
    return items


def reply_at(index):
    """(text, html) of one reply. index -1 is the latest."""
    items = reply_items()
    index = len(items) - 1 if index < 0 or index >= len(items) else index
    cached = REPLY_CACHE["html"].get(index)
    if cached is None:
        cached = render_markdown(items[index]["text"])
        REPLY_CACHE["html"][index] = cached
    return items[index]["text"], cached


def reply_html(index):
    """Rendered html of one reply. index -1 is the latest. Rendered on demand and cached."""
    return reply_at(index)[1]


def reply_times():
    return [item["time"] for item in reply_items()]
