"""
Carry a table's caption and real header row across page breaks.

Stage 1 parses one page at a time, so a table that continues onto the next
page arrives there without its caption or header row, and the parser usually
promotes the first DATA row to a fake header (a ``| --- |`` line under it).
Downstream, the extractor and chunker then can't tell which table those rows
belong to.

This module runs between parsing and extraction. For every page that STARTS
with a table row, it decides — conservatively, from evidence on both pages —
whether that table continues the last table of the previous page:

  * serial numbers continue (previous table ended at "2.", this one starts at "3.")
  * or the previous page ended with a header-only table (caption + header, no rows)
  * or the column counts match and no text sits between the two tables
    (and the new first row does not look like a header row)

If so, it inserts, right above the continued rows:

    <!-- table continued from page N -->
    **<caption> (continued)**            (plus a group label if one was cut off)
    | real | header | row |
    | --- | --- | --- |

and removes the parser's fake separator under the first data row. If the new
page repeats the header itself, only the caption is inserted.

A page whose top table looks NEW (header-like first row, or serial restarting
at 1) but has no caption is FLAGGED (the caption was probably dropped by OCR);
nothing is changed. Text is never deleted and the raw markdown is never
modified: stitched pages are written to a separate folder, and every decision
is returned in a report.

Numbers: thresholds.yaml -> extraction.stitch.
"""

import json
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from system.config.settings import setting

logger = logging.getLogger("TableStitcher")

CONTINUED_MARK = "<!-- table continued from page {page}{cap} -->"
_MARK_RE = re.compile(r"^<!-- table continued from page \d+(?:; caption: (?P<cap>.*?))? -->$")
_CONTINUED_SUFFIX = re.compile(r"\s*\(continued\)\s*$", re.I)
_SEP = re.compile(r"^\s*\|\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_SERIAL = re.compile(r"^\|\s*\(?(\d+)\s*[.):]?\s*\|")
# Real HTML tags only — OCR renders signatory names as "<Name Surname>", which
# must stay visible to the boilerplate detector.
_HTML_TAG = re.compile(r"</?(font|br|span|div|sup|sub|b|i|u|p|img|strong|em|center)\b[^>]*>", re.I)
_HEADER_CELLS = {
    "sl", "si", "s l", "sl no", "si no", "s no", "sn", "no", "serial", "serial no",
    "ক্রম", "ক্রমিক", "ক্রমিক নং", "নং",
}


# ---------------------------------------------------------------------------
# line helpers
# ---------------------------------------------------------------------------

def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-zঀ-৿]+", " ", s.lower().translate(_BN_DIGITS)).strip()


def _shape(line: str) -> str:
    """Normalised line without digits / markup, to spot running headers & footers."""
    s = _HTML_TAG.sub(" ", line)
    s = re.sub(r"\[[^\]]*\]|\d+", " ", s.translate(_BN_DIGITS))
    return _norm(s)


def is_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def is_separator(line: str) -> bool:
    return bool(_SEP.match(line))


def ncols(row: str) -> int:
    return row.strip().strip("|").count("|") + 1


def cells(row: str) -> List[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def serial_of(row: str) -> Optional[int]:
    m = _SERIAL.match(row.strip().translate(_BN_DIGITS))
    return int(m.group(1)) if m else None


def looks_like_header(row: str) -> bool:
    """A row whose first cell is a serial-column label ("Sl.", "SI.", "No.", ...)."""
    first = _norm(cells(row)[0]) if cells(row) else ""
    return first in _HEADER_CELLS


class _Noise:
    """Running headers/footers and OCR junk for one document."""

    _JUNK = re.compile(
        r"^(\W*|signature|\[signature\]|[A-Za-z]{1,3}|\**[\d\s]{6,}\**|page \d+ of \d+)$", re.I
    )

    def __init__(self, pages: List[List[str]]):
        cfg = "extraction.stitch."
        min_frac = float(setting(cfg + "boilerplate_min_fraction"))
        min_pages = int(setting(cfg + "boilerplate_min_pages"))
        counts: Counter = Counter()
        for lines in pages:
            counts.update({_shape(l) for l in lines if l.strip() and not is_row(l)})
        k = max(min_pages, int(min_frac * len(pages)))
        # Require some text to remain after stripping digits, so numeric content
        # lines ("1 668.4-1 6690 MHz" -> "mhz") are not mistaken for footers.
        self.boilerplate = {sh for sh, n in counts.items() if len(sh) >= 4 and n >= k}

    def __call__(self, line: str) -> bool:
        s = _HTML_TAG.sub(" ", line).strip().strip("*_ ")
        return (not s) or bool(self._JUNK.match(s)) or _shape(line) in self.boilerplate


# ---------------------------------------------------------------------------
# table analysis
# ---------------------------------------------------------------------------

def last_table(lines: List[str], noise: _Noise) -> Optional[Dict[str, Any]]:
    """Describe the last table on a page: caption, header, last serial, trailing text."""
    cfg = "extraction.stitch."
    lookback = int(setting(cfg + "caption_lookback_lines"))
    max_cap = int(setting(cfg + "caption_max_chars"))

    i = len(lines) - 1
    trailing: List[str] = []
    while i >= 0 and not is_row(lines[i]):
        if not noise(lines[i]):
            trailing.insert(0, _clean_text(lines[i]))
        i -= 1
    if i < 0:
        return None
    end = i
    while i >= 0 and is_row(lines[i]):
        i -= 1
    start = i + 1
    rows = lines[start:end + 1]

    header = rows[0]
    has_sep = len(rows) > 1 and is_separator(rows[1])
    data_rows = [r for r in rows[(2 if has_sep else 1):] if not is_separator(r)]

    caption = None
    # A table we stitched earlier carries its base caption in the marker, so a
    # group label or "(continued)" title never snowballs into the next page.
    for j in range(start - 1, max(-1, start - 1 - lookback - 4), -1):
        m = _MARK_RE.match(lines[j].strip())
        if m:
            caption = m.group("cap") or None
            break
    else:
        for j in range(start - 1, max(-1, start - 1 - lookback), -1):
            t = _clean_text(lines[j])
            if not t or noise(lines[j]) or lines[j].strip().startswith("<!--"):
                continue
            if _norm(t) and _norm(t) in _norm(header):      # OCR echo of a header cell
                continue
            if len(t) <= max_cap and _is_wordy(t):
                caption = _CONTINUED_SUFFIX.sub("", t)
            break

    serials = [s for s in (serial_of(r) for r in data_rows) if s is not None]
    last_row = data_rows[-1] if data_rows else ""
    # Trailing text that only repeats the header or the last row (an OCR echo,
    # or a group label row such as "Maritime Mobile Radio Stations ...") is
    # not an intervening paragraph.
    substantive, group_label = [], None
    for t in trailing:
        nt = _norm(t)
        if nt and nt in _norm(header):
            continue
        if nt and last_row and nt in _norm(last_row):
            group_label = t
            continue
        substantive.append(t)
    return {
        "caption": caption,
        "header": header if has_sep else None,   # only trust a header that has its separator
        "ncols": ncols(header),
        "header_only": has_sep and not data_rows,
        "last_serial": serials[-1] if serials else None,
        "group_label": group_label,
        "intervening_text": substantive,
    }


def _clean_text(line: str) -> str:
    t = _HTML_TAG.sub(" ", line).strip()
    t = t.lstrip("#").replace("**", "").strip().strip("*_").strip()
    return re.sub(r"\s+", " ", t)


def _is_wordy(text: str) -> bool:
    """A caption is mostly letters ("25 070-25 070 kHz" is a stray data line)."""
    chars = [c for c in text if not c.isspace()]
    letters = sum(c.isalpha() for c in chars)
    return bool(chars) and letters / len(chars) >= 0.5


def _first_content_index(lines: List[str], noise: _Noise) -> Optional[int]:
    for k, line in enumerate(lines):
        if line.strip() and not noise(line):
            return k
    return None


# ---------------------------------------------------------------------------
# stitching
# ---------------------------------------------------------------------------

def decide(prev: Optional[Dict[str, Any]], first_row: str) -> Dict[str, Any]:
    """Classify the table at the top of a page relative to the previous page's last table.

    Rules, in priority order (first match wins):
      1. the page repeats the previous table's header      -> stitched_caption_only
      2. serial numbers continue (n -> n+1)                -> stitched
      3. first row looks like a header, or serial restarts at 1 (and the
         previous table was not header-only):
           text sits between the tables                    -> left_text_between_tables
           otherwise                                       -> flag_new_table_without_caption
      4. previous page ended with a header-only table and
         the column counts match                           -> stitched
      5. text sits between the tables                      -> left_text_between_tables
      6. same column count, nothing in between             -> stitched (weakest evidence)
      7. otherwise                                         -> left_uncertain (no change)
    """
    if prev is None:
        return {"action": "no_previous_table"}
    s_prev, s_new = prev["last_serial"], serial_of(first_row)
    same_cols = ncols(first_row) == prev["ncols"]
    text_between = bool(prev["intervening_text"])
    between = (
        [f"text after previous table: {prev['intervening_text'][0][:60]!r}"] if text_between else []
    )

    if prev["header"] and _norm(first_row) == _norm(prev["header"]):
        return {"action": "stitched_caption_only", "evidence": ["header repeated on this page"]}
    if s_prev is not None and s_new is not None and s_new == s_prev + 1:
        return {"action": "stitched", "evidence": [f"serial {s_prev}->{s_new}"]}
    if looks_like_header(first_row) or (s_new == 1 and not prev["header_only"]):
        why = "header-like first row" if looks_like_header(first_row) else "serial restarts at 1"
        if text_between:
            return {"action": "left_text_between_tables", "evidence": [why] + between}
        return {"action": "flag_new_table_without_caption", "evidence": [why]}
    if prev["header_only"] and same_cols:
        return {"action": "stitched", "evidence": ["previous page ended with a header-only table"]}
    if text_between:
        return {"action": "left_text_between_tables", "evidence": between}
    if same_cols:
        return {"action": "stitched", "evidence": ["same column count, nothing in between"]}
    return {"action": "left_uncertain", "evidence": [f"cols {ncols(first_row)} vs {prev['ncols']}"]}


def stitch_pages(pages: List[str]) -> (List[str], List[Dict[str, Any]]):
    """Stitch a document's pages (index 0 = page 1). Returns (new_pages, report)."""
    split = [p.splitlines() for p in pages]
    noise = _Noise(split)
    out: List[str] = []
    report: List[Dict[str, Any]] = []
    prev: Optional[Dict[str, Any]] = None

    for idx, lines in enumerate(split):
        page = idx + 1
        k = _first_content_index(lines, noise)
        entry: Dict[str, Any] = {"page": page}
        if k is not None and is_row(lines[k]) and idx > 0:
            d = decide(prev, lines[k])
            entry.update(d)
            if d["action"].startswith("stitched"):
                caption = prev["caption"]
                title = None
                if caption:
                    title = caption + (f" — {prev['group_label']}" if prev["group_label"] else "")
                add_header = d["action"] == "stitched" and bool(prev["header"])
                if not title and not add_header:
                    # Nothing trustworthy to carry over: leave the page as it is.
                    entry["action"] = "left_nothing_to_carry"
                else:
                    safe = caption.replace("-->", "->") if caption else ""
                    mark = CONTINUED_MARK.format(
                        page=page - 1, cap=f"; caption: {safe}" if safe else ""
                    )
                    block = [mark] + ([f"**{title} (continued)**"] if title else []) + [""]
                    body = list(lines[k:])
                    if add_header:
                        if len(body) > 1 and is_separator(body[1]):
                            body.pop(1)                   # parser's fake header separator
                            entry["removed_fake_separator"] = True
                        block += [prev["header"], "| " + " | ".join(["---"] * prev["ncols"]) + " |"]
                        entry["inserted_header"] = prev["header"].strip()[:120]
                    lines = lines[:k] + block + body
                    if title:
                        entry["inserted_caption"] = title
        else:
            entry["action"] = "no_table_at_top"
        report.append(entry)
        out.append("\n".join(lines))
        # Next page compares against THIS page as stitched (so chains propagate).
        this_last = last_table(lines, noise)
        if this_last is not None:
            prev = this_last
        elif any(l.strip() and not noise(l) for l in lines):
            prev = None   # a page of plain text breaks any table chain
    return out, report


def stitch_document(md_dir: Path, out_dir: Path) -> List[Dict[str, Any]]:
    """Stitch ``md_dir/page_*.md`` into ``out_dir`` (raw files untouched)."""
    pages = sorted(
        md_dir.glob("page_*.md"),
        key=lambda p: int(p.stem.split("_")[-1]) if p.stem.split("_")[-1].isdigit() else 10**9,
    )
    texts = [p.read_text(encoding="utf-8") for p in pages]
    stitched, report = stitch_pages(texts)
    out_dir.mkdir(parents=True, exist_ok=True)
    for p, text in zip(pages, stitched):
        (out_dir / p.name).write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    acted = [r for r in report if r["action"] not in ("no_table_at_top",)]
    (out_dir / "stitch_report.json").write_text(
        json.dumps(acted, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    n_st = sum(r["action"].startswith("stitched") for r in report)
    n_fl = sum(r["action"] == "flag_new_table_without_caption" for r in report)
    logger.info(f"Table stitching {md_dir.parent.name}: {n_st} stitched, {n_fl} flagged")
    return report
