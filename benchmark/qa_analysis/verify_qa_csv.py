"""Verify a Q/A ground-truth CSV against the page-level markdown in knowledge_base.

For every row (Source Document, Question, Answer, Page, Section / Clause / Heading)
the script checks three things:

  1. PAGE   — does the cited clause/section actually appear on the cited page?
              (CSV pages are *printed* page numbers; physical PDF page order can be
              scrambled, so we map printed -> physical via "Page N of M" footers.)
  2. CLAUSE — on which page(s) does the cited clause number really occur?
  3. ANSWER — is the Answer supported by the text of the cited page(s)?
              A cheap lexical check (numbers / key terms) runs always; an LLM judge
              (Gemini, same client as the pipeline) runs unless --no-llm is given.

Usage:
    python benchmark/qa_analysis/verify_qa_csv.py benchmark/raw/telecom-general.csv
    python benchmark/qa_analysis/verify_qa_csv.py benchmark/raw/telecom-general.csv --doc ICX --limit 10 --no-llm
    python benchmark/qa_analysis/verify_qa_csv.py benchmark/raw/telecom-general.csv --out benchmark/qa_analysis/output/out.csv

Output CSV = original columns + verification columns, with rows needing review
sorted first. A JSON cache next to the output makes reruns resumable.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import sys
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # repo root: benchmark/qa_analysis/ -> TelcoRAG/
sys.path.insert(0, str(ROOT))

from system.config.settings import KNOWLEDGE_BASE_DIR  # noqa: E402

logger = logging.getLogger("verify_qa_csv")

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
FOOTER_RE = re.compile(r"Page\s+(\d+)\s+of\s+(\d+)", re.I)
CLAUSE_NUM_RE = re.compile(r"\b(\d{1,2}\.\d{1,2})(?:\s*\(([a-z0-9]+)\))?", re.I)
NAMED_REF_RE = re.compile(
    r"\b(Schedule|Appendix|Annex(?:ure)?|Section|Clause|Chapter|Part|Article)\s*[-–]?\s*([0-9]+|[IVX]+)\b",
    re.I,
)
STOPWORDS = set(
    "the a an of to in and or for is are be by on at with as that this these those it its "
    "shall will may must not no any all such from which who whom whose than then there their "
    "has have had was were been being can could would should into under over per only also".split()
)


# --------------------------------------------------------------------------- documents
class Document:
    """All pages of one source document plus a printed->physical page map."""

    def __init__(self, name: str, folder: Path):
        self.name = name
        self.pages: dict[int, str] = {}  # physical page -> text
        self.printed_of: dict[int, int] = {}  # physical -> printed (from footer)
        for md in sorted(folder.glob("page_*.md")):
            phys = int(md.stem.split("_")[1])
            text = md.read_text(encoding="utf-8", errors="ignore")
            self.pages[phys] = text
            m = FOOTER_RE.search(text)
            if m:
                self.printed_of[phys] = int(m.group(1))
        self.n_footers = len(self.printed_of)
        self.inferred_of = self._infer_missing_footers()
        self.printed_to_physical: dict[int, list[int]] = {}
        for phys, printed in {**self.inferred_of, **self.printed_of}.items():
            self.printed_to_physical.setdefault(printed, []).append(phys)

    def _infer_missing_footers(self) -> dict[int, int]:
        """OCR often drops footers. If phys 5 = p6 and phys 7 = p8, then phys 6 = p7."""
        inferred: dict[int, int] = {}
        known = sorted(self.printed_of)
        for phys in self.pages:
            if phys in self.printed_of:
                continue
            before = [k for k in known if k < phys]
            after = [k for k in known if k > phys]
            a, b = (before[-1] if before else None), (after[0] if after else None)
            if a is not None and b is not None and self.printed_of[b] - self.printed_of[a] == b - a:
                inferred[phys] = self.printed_of[a] + (phys - a)  # consistent run on both sides
                continue
            # otherwise extrapolate from a footer at most 2 pages away; if the two sides
            # disagree (a scan with shuffled pages), prefer the one matching the physical number
            guesses = []
            if a is not None and phys - a <= 2:
                guesses.append(self.printed_of[a] + (phys - a))
            if b is not None and b - phys <= 2:
                guesses.append(self.printed_of[b] - (b - phys))
            guesses = [g for g in guesses if g > 0]
            if guesses:
                inferred[phys] = phys if phys in guesses else guesses[-1]
        return inferred

    def physical_for(self, printed: int) -> list[int]:
        """Candidate physical pages for a printed page number (footer map, then identity)."""
        cands = list(self.printed_to_physical.get(printed, []))
        # identity fallback only when the physical page carries no footer that says otherwise
        if printed in self.pages and printed not in self.printed_of and printed not in cands:
            cands.append(printed)  # no footer contradicts it, so physical page N may be printed page N
        return cands

    def printed_label(self, phys: int) -> str:
        if phys in self.printed_of:
            return f"p{self.printed_of[phys]}"
        if phys in self.inferred_of:
            return f"p{self.inferred_of[phys]}?"  # inferred from neighbouring footers
        return f"phys{phys}"

    def neighbours(self, phys: int, radius: int) -> list[int]:
        """Physical pages within +/-radius in *printed* order (falls back to physical order)."""
        printed = self.printed_of.get(phys, self.inferred_of.get(phys))
        out: list[int] = []
        for d in range(-radius, radius + 1):
            if d == 0:
                continue
            cands = self.printed_to_physical.get(printed + d, []) if printed is not None else []
            if not cands and (phys + d) in self.pages:
                cands = [phys + d]
            out.extend(c for c in cands if c not in out)
        return out

    def pages_containing(self, pattern: re.Pattern) -> list[int]:
        return [p for p, t in self.pages.items() if pattern.search(t)]


def load_documents(names: set[str]) -> dict[str, Document]:
    folders = {p.name.lower(): p for p in Path(KNOWLEDGE_BASE_DIR).iterdir() if p.is_dir()}
    docs = {}
    for name in names:
        key = name.strip().lower()
        folder = folders.get(key)
        if folder is None:
            logger.warning("No knowledge_base folder for source document %r", name)
            continue
        docs[name] = Document(name, folder / "markdowns")
    return docs


# --------------------------------------------------------------------------- parsing CSV fields
def parse_pages(raw: str) -> list[int]:
    """'8' -> [8]; 'Page 5' -> [5]; '5-6' -> [5,6]; '6-May' (Excel-mangled 5-6) -> [5,6];
    '3, 16' -> [3,16]; '9; amendment page 2' -> [9, 2]."""
    raw = (raw or "").strip()
    if not raw:
        return []
    out: list[int] = []
    for part in re.split(r"[;,/]|\band\b", raw):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*-\s*([A-Za-z]{3})[a-z]*", part)  # "6-May"
        if m:
            a, b = int(MONTHS[m.group(2).lower()]), int(m.group(1))
            out.extend(range(min(a, b), max(a, b) + 1))
            continue
        m = re.fullmatch(r"([A-Za-z]{3})[a-z]*\s*-\s*(\d+)", part)  # "May-6"
        if m:
            a, b = int(MONTHS[m.group(1).lower()]), int(m.group(2))
            out.extend(range(min(a, b), max(a, b) + 1))
            continue
        m = re.search(r"(\d+)\s*[-–]\s*(\d+)", part)  # "5-6"
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a < 15:
                out.extend(range(a, b + 1))
                continue
        out.extend(int(n) for n in re.findall(r"\d+", part))
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def clause_patterns(ref: str) -> list[tuple[str, re.Pattern]]:
    """Turn 'Clause 10.01 - Eligibility' / 'Schedule-1, Item 9' into regexes to look for."""
    pats: list[tuple[str, re.Pattern]] = []
    for num, sub in CLAUSE_NUM_RE.findall(ref or ""):
        # clause numbers normally start a line / heading, e.g. "10.01 ..." or "# 10.01"
        pats.append((num, re.compile(rf"(?m)^[#\s*|]*{re.escape(num)}\b")))
    if not pats:
        for kind, n in NAMED_REF_RE.findall(ref or ""):
            if kind.lower() in ("clause", "section", "article") and n.isdigit():
                # top-level clause "6" is written as a heading "6. DURATION ..." or via "6.01 ..."
                pats.append((f"{kind} {n}", re.compile(rf"(?m)^[#\s*|]*{n}(?:\.\d{{1,2}}\b|\.[\s*#]*[A-Za-z])")))
            else:
                pats.append((f"{kind} {n}", re.compile(rf"\b{kind}\s*[-–]?\s*{re.escape(n)}\b", re.I)))
    return pats


def key_terms(answer: str) -> tuple[set[str], set[str]]:
    """Numbers (incl. 'Taka 50,000', '30 days', '2.5%') and content words from the answer."""
    numbers = set(re.findall(r"\d[\d,]*(?:\.\d+)?%?", answer))
    words = {
        w.lower()
        for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", answer)
        if w.lower() not in STOPWORDS
    }
    return numbers, words


def lexical_support(answer: str, text: str) -> tuple[float, list[str]]:
    """Share of answer numbers+keywords present on the page, and the numbers that are missing."""
    numbers, words = key_terms(answer)
    norm = text.lower().replace("\n", " ")
    norm_nocomma = norm.replace(",", "")
    missing_nums = [n for n in numbers if n.lower() not in norm and n.replace(",", "") not in norm_nocomma]
    hits = sum(1 for w in words if w in norm) + (len(numbers) - len(missing_nums))
    total = len(words) + len(numbers)
    return (hits / total if total else 0.0), sorted(missing_nums)


# --------------------------------------------------------------------------- LLM judge
class Verdict(BaseModel):
    answer_verdict: str = Field(
        description="One of SUPPORTED, PARTIALLY_SUPPORTED, CONTRADICTED, NOT_FOUND"
    )
    evidence_quote: str = Field(description="Verbatim quote (<=60 words) from the text that supports or contradicts the answer; empty if NOT_FOUND")
    evidence_page: str = Field(description="Page label (as given in the [PAGE ...] header) where the evidence was found; empty if none")
    evidence_clause: str = Field(description="Clause / section number where the evidence sits, e.g. '10.01'; empty if none")
    clause_citation_correct: bool = Field(description="True if the CSV's cited clause/section is where the evidence sits")
    page_citation_correct: bool = Field(description="True if the CSV's cited page contains the evidence")
    issues: str = Field(description="Short note on any factual error, wrong number, wrong clause/page, or missing qualification in the answer. Empty if none.")


JUDGE_PROMPT = """You are auditing a question-answer dataset built from Bangladeshi telecom regulatory documents.
You are given the text of one or more pages from the document "{doc}". Each page starts with a header like [PAGE p8] (printed page number) or [PAGE phys8] (physical page, no printed number).

Check the dataset row strictly against the page text only. Do not use outside knowledge.

Dataset row:
  Question: {question}
  Answer:   {answer}
  Cited page(s): {pages}
  Cited clause / section: {clause}

The text includes the cited page(s) plus the pages immediately before and after them, so you can tell whether the evidence is really on the cited page or on a neighbouring one. Report the page header where the evidence actually is.

Rules:
- SUPPORTED: every factual claim in the answer (numbers, entities, conditions) is stated in the text.
- PARTIALLY_SUPPORTED: the gist is right but some detail is missing, or is not in the text, or one qualifier differs.
- CONTRADICTED: the text states something different (e.g. a different amount, period, or condition).
- NOT_FOUND: the provided pages do not address the question at all.
- Quote the exact supporting/contradicting sentence(s). Say which page header and clause number it sits under.
- page_citation_correct is true only if the evidence sits on one of the cited pages.
- clause_citation_correct is true only if the evidence sits under the cited clause/section number (ignore heading wording).

Page text:
{context}
"""


def llm_judge(doc: Document, row: dict, phys_pages: list[int]) -> Optional[Verdict]:
    from system.clients.gemini import structured_response

    context = "\n\n".join(
        f"[PAGE {doc.printed_label(p)}]\n{doc.pages[p]}" for p in phys_pages
    )
    prompt = JUDGE_PROMPT.format(
        doc=doc.name,
        question=row["Question"],
        answer=row["Answer"],
        pages=row["Page"],
        clause=row["Section / Clause / Heading"],
        context=context[:60000],
    )
    return structured_response(prompt, Verdict, role="benchmark_verify")


# --------------------------------------------------------------------------- per-row verification
def verify_row(doc: Optional[Document], row: dict, use_llm: bool, radius: int = 2) -> dict:
    res: dict = {
        "v_pages_parsed": "",
        "v_page_resolved": "",
        "v_window_pages": "",
        "v_clause_on_cited_page": "",
        "v_clause_found_on_pages": "",
        "v_lexical_support": "",
        "v_missing_numbers": "",
        "v_llm_verdict": "",
        "v_llm_evidence": "",
        "v_llm_evidence_page": "",
        "v_llm_evidence_clause": "",
        "v_llm_page_ok": "",
        "v_llm_clause_ok": "",
        "v_llm_issues": "",
        "v_suggested_page": "",
        "v_suggested_clause": "",
        "v_status": "",
        "v_flags": "",
    }
    flags: list[str] = []
    if doc is None:
        res["v_status"] = "REVIEW"
        res["v_flags"] = "no_document_folder"
        return res

    printed = parse_pages(row["Page"])
    res["v_pages_parsed"] = ",".join(map(str, printed))
    cited_phys: list[int] = []
    for p in printed:
        for ph in doc.physical_for(p):
            if ph not in cited_phys:
                cited_phys.append(ph)
    if not printed:
        flags.append("page_unparseable")
    elif not cited_phys:
        flags.append("page_not_in_document")
    res["v_page_resolved"] = ",".join(doc.printed_label(p) + f"(phys{p})" for p in cited_phys)

    # clause checks
    pats = clause_patterns(row["Section / Clause / Heading"])
    clause_pages: list[int] = []
    on_cited = []
    for label, pat in pats:
        where = doc.pages_containing(pat)
        clause_pages.extend(w for w in where if w not in clause_pages)
        on_cited.append(any(w in cited_phys for w in where))
    if pats:
        res["v_clause_on_cited_page"] = "yes" if all(on_cited) else ("partial" if any(on_cited) else "no")
        res["v_clause_found_on_pages"] = ",".join(doc.printed_label(p) for p in sorted(clause_pages))
        if not any(on_cited):
            flags.append("clause_not_on_cited_page" if clause_pages else "clause_not_found_anywhere")
    else:
        res["v_clause_on_cited_page"] = "n/a"

    # lexical support on cited pages (+ clause pages as fallback context)
    context_pages = list(cited_phys)
    for p in cited_phys:
        for nb in doc.neighbours(p, radius):
            if nb not in context_pages:
                context_pages.append(nb)
    for p in clause_pages:
        if p not in context_pages and len(context_pages) < 6 + 2 * radius:
            context_pages.append(p)
    context_pages.sort()
    res["v_window_pages"] = ",".join(doc.printed_label(p) for p in context_pages)
    window_text = "\n".join(doc.pages[p] for p in context_pages)
    cited_text = "\n".join(doc.pages[p] for p in cited_phys)
    score, missing = lexical_support(row["Answer"], cited_text)
    res["v_lexical_support"] = f"{score:.2f}"
    res["v_missing_numbers"] = " | ".join(missing)
    if cited_phys and score < 0.5:
        flags.append("low_lexical_support")
    if missing:
        _, still_missing = lexical_support(row["Answer"], window_text)
        flags.append("numbers_missing_from_cited_page" if still_missing else "numbers_on_neighbour_page_only")

    # LLM judge
    if use_llm and context_pages:
        v = llm_judge(doc, row, context_pages)
        if v is None:
            flags.append("llm_error")
        else:
            res["v_llm_verdict"] = v.answer_verdict
            res["v_llm_evidence"] = v.evidence_quote
            res["v_llm_evidence_page"] = v.evidence_page
            res["v_llm_evidence_clause"] = v.evidence_clause
            res["v_llm_page_ok"] = "yes" if v.page_citation_correct else "no"
            res["v_llm_clause_ok"] = "yes" if v.clause_citation_correct else "no"
            res["v_llm_issues"] = v.issues

    res["v_flags"] = ";".join(flags)
    return finalize(res, row)


def _nums(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text or ""))


def finalize(res: dict, row: dict) -> dict:
    """Derive LLM-based flags, citation suggestions and the PASS/REVIEW/FAIL roll-up.
    Kept separate from the expensive part so cached rows can be re-rolled without new LLM calls."""
    flags = [f for f in res["v_flags"].split(";") if f and not f.startswith("llm_") and f != "clause_missing_in_csv"]
    verdict = res.get("v_llm_verdict", "")
    cited_pages = set(res.get("v_pages_parsed", "").split(",")) - {""}
    cited_clause = row.get("Section / Clause / Heading", "").strip()
    ev_page, ev_clause = res.get("v_llm_evidence_page", "").strip(), res.get("v_llm_evidence_clause", "").strip()
    res["v_suggested_page"] = res["v_suggested_clause"] = ""

    if verdict and verdict != "SUPPORTED":
        flags.append(f"llm_{verdict.lower()}")
    if verdict in ("SUPPORTED", "PARTIALLY_SUPPORTED"):
        # page: only trust a mismatch when the judge named a page and its number isn't among the cited ones
        ev_page_num = re.sub(r"\D", "", ev_page)
        if res.get("v_llm_page_ok") == "no" and ev_page_num and ev_page_num not in cited_pages:
            flags.append("llm_page_mismatch")
            res["v_suggested_page"] = ev_page_num
        # clause: mismatch only when the judge's clause number does not appear in the cited reference text
        if not cited_clause:
            flags.append("clause_missing_in_csv")
            res["v_suggested_clause"] = ev_clause
        elif res.get("v_llm_clause_ok") == "no" and ev_clause and not (_nums(ev_clause) & _nums(cited_clause)):
            flags.append("llm_clause_mismatch")
            res["v_suggested_clause"] = ev_clause
    if "llm_error" in res["v_flags"]:
        flags.append("llm_error")

    hard = {"page_not_in_document", "clause_not_found_anywhere", "llm_contradicted", "llm_not_found", "no_document_folder"}
    res["v_status"] = "FAIL" if any(f in hard for f in flags) else ("REVIEW" if flags else "PASS")
    res["v_flags"] = ";".join(dict.fromkeys(flags))
    return res


def row_key(row: dict) -> str:
    s = "||".join(row.get(k, "") for k in ("Source Document", "Question", "Answer", "Page", "Section / Clause / Heading"))
    return hashlib.sha1(s.encode()).hexdigest()


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--out", type=Path, help="output CSV (default benchmark/qa_analysis/output/<name>_verified.csv)")
    ap.add_argument("--doc", help="only rows whose Source Document equals this (case-insensitive)")
    ap.add_argument("--limit", type=int, help="only the first N (filtered) rows")
    ap.add_argument("--no-llm", action="store_true", help="skip the Gemini judge; deterministic checks only")
    ap.add_argument("--fresh", action="store_true", help="ignore the cache and re-verify everything")
    ap.add_argument("--workers", type=int, default=4, help="parallel LLM calls (default 4)")
    ap.add_argument("--radius", type=int, default=2, help="also give the judge N pages before/after each cited page (default 2)")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("GeminiClient").setLevel(logging.WARNING)

    rows = list(csv.DictReader(args.csv.open(encoding="utf-8-sig")))
    for i, r in enumerate(rows):
        r["_row"] = i + 2  # 1-based, header is row 1
    if args.doc:
        rows = [r for r in rows if r["Source Document"].strip().lower() == args.doc.lower()]
    if args.limit:
        rows = rows[: args.limit]

    out = args.out or (HERE / "output" / f"{args.csv.stem}_verified.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    cache_path = out.with_suffix(".cache.json")
    cache: dict = {} if args.fresh or not cache_path.exists() else json.loads(cache_path.read_text())

    docs = load_documents({r["Source Document"] for r in rows})
    for d in docs.values():
        logger.info("%-14s %3d pages, %3d with printed footers", d.name.strip(), len(d.pages), d.n_footers)

    from concurrent.futures import ThreadPoolExecutor

    def work(r: dict) -> dict:
        key = row_key(r) + ("" if args.no_llm else ":llm") + f":r{args.radius}"
        if key not in cache:
            cache[key] = verify_row(docs.get(r["Source Document"]), r, use_llm=not args.no_llm, radius=args.radius)
        elif "v_llm_verdict" in cache[key]:
            cache[key] = finalize(cache[key], r)  # roll-up rules may have changed since the row was cached
        return cache[key]

    results = []
    with ThreadPoolExecutor(max_workers=1 if args.no_llm else args.workers) as ex:
        for n, (r, res) in enumerate(zip(rows, ex.map(work, rows)), 1):
            logger.info("[%3d/%d] row %d %-12s %-6s %s", n, len(rows), r["_row"], r["Source Document"].strip(), res["v_status"], res["v_flags"])
            results.append({**r, **res})
            if n % 10 == 0:
                cache_path.write_text(json.dumps(cache, indent=1))
    cache_path.write_text(json.dumps(cache, indent=1))

    order = {"FAIL": 0, "REVIEW": 1, "PASS": 2}
    results.sort(key=lambda x: (order[x["v_status"]], x["_row"]))
    fieldnames = ["_row"] + [k for k in rows[0].keys() if k != "_row"] + [k for k in results[0].keys() if k.startswith("v_")]
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(results)

    counts = {s: sum(1 for x in results if x["v_status"] == s) for s in order}
    flag_counts: dict[str, int] = {}
    for x in results:
        for fl in filter(None, x["v_flags"].split(";")):
            flag_counts[fl] = flag_counts.get(fl, 0) + 1
    print(f"\n{len(results)} rows -> {out}")
    print("status:", counts)
    print("flags: ", dict(sorted(flag_counts.items(), key=lambda kv: -kv[1])))


if __name__ == "__main__":
    main()
