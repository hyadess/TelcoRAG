"""
Table-aware splitting for oversized subsections.

The generic character splitter cuts a long markdown table wherever the size
limit falls, so every piece after the first has rows but no caption and no
header row (e.g. "| 3. | Uplink Station (Fixed) | 5,00,000 |" with nothing
saying which table, or which column is the rate).

``split_with_table_headers``:
  * never cuts inside a table row,
  * keeps a table's header row together with its first data row,
  * starts every piece that begins mid-table with
        **<caption> (continued)**
        | header | row |
        | --- | --- |
    so each piece is self-describing for both the embedder and the reader.

Prose between tables is split by the normal character splitter. Text without
any markdown table never reaches this module (the caller keeps the original
splitter path for it).
"""

import re
from typing import Callable, List, Optional, Tuple

_SEP = re.compile(r"^\s*\|\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")
_CONTINUED = re.compile(r"\s*\(continued\)\s*$", re.I)


def is_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def has_table(text: str) -> bool:
    lines = text.split("\n")
    return any(is_row(a) and _SEP.match(b) for a, b in zip(lines, lines[1:]))


def _caption_from(line: str, max_chars: int) -> Optional[str]:
    t = line.strip().lstrip("#").replace("**", "").strip().strip("*_").strip()
    t = _CONTINUED.sub("", t)
    if not t or is_row(t) or t.startswith("<!--") or len(t) > max_chars:
        return None
    return t


# A unit is (text, table_context). table_context = (caption, header_lines) for
# units that are table rows, None for prose.
Unit = Tuple[str, Optional[Tuple[Optional[str], List[str]]]]


def _units(text: str, caption_max_chars: int,
           split_prose: Callable[[str], List[str]], max_size: int) -> List[Unit]:
    lines = text.split("\n")
    units: List[Unit] = []
    prose: List[str] = []
    last_text_line: Optional[str] = None

    def flush_prose():
        if prose:
            block = "\n".join(prose).strip("\n")
            if block:
                parts = split_prose(block) if len(block) > max_size else [block]
                units.extend((p, None) for p in parts)
            prose.clear()

    i, n = 0, len(lines)
    while i < n:
        if not is_row(lines[i]):
            prose.append(lines[i])
            if lines[i].strip():
                last_text_line = lines[i]
            i += 1
            continue
        flush_prose()
        j = i
        while j < n and is_row(lines[j]):
            j += 1
        rows = lines[i:j]
        if len(rows) > 1 and _SEP.match(rows[1]):
            header, data = rows[:2], rows[2:]
        else:
            header, data = [], rows
        caption = _caption_from(last_text_line, caption_max_chars) if last_text_line else None
        ctx = (caption, header)
        if header and data:
            units.append(("\n".join(header + data[:1]), ctx))   # header never ends a piece alone
            data = data[1:]
        elif header:
            units.append(("\n".join(header), ctx))
        for r in data:
            units.append((r, ctx))
        last_text_line = None
        i = j
    flush_prose()
    return units


def split_with_table_headers(
    text: str,
    max_size: int,
    caption_max_chars: int,
    split_prose: Callable[[str], List[str]],
) -> List[str]:
    """Split ``text`` into pieces <= ``max_size`` (where possible), repeating a
    table's caption + header row at the top of every piece that starts mid-table."""
    units = _units(text, caption_max_chars, split_prose, max_size)
    pieces: List[str] = []
    cur: List[str] = []
    cur_len = 0
    has_content = False   # False while `cur` holds only a repeated caption/header

    def flush():
        nonlocal cur, cur_len, has_content
        if has_content:
            pieces.append("\n".join(cur))
        cur, cur_len, has_content = [], 0, False

    for utext, ctx in units:
        if len(utext) > max_size:
            # A single row/paragraph longer than a piece: character-split it alone.
            flush()
            pieces.extend(split_prose(utext))
            continue
        if has_content and cur_len + 1 + len(utext) > max_size:
            flush()
        if not cur and ctx is not None:
            caption, header = ctx
            starts_table = bool(header) and utext.startswith(header[0])
            if not starts_table:
                cur = ([f"**{caption} (continued)**"] if caption else []) + list(header)
                cur_len = sum(len(x) + 1 for x in cur)
        cur.append(utext)
        cur_len += len(utext) + 1
        has_content = True
    flush()
    return [p for p in pieces if p.strip()]
