"""Build the cleaned TelcoRAG QA benchmark from the raw sheets.

    python benchmark/scripts/build_benchmark.py

Reads   benchmark/raw/**            (never modified)
        benchmark/qa_analysis/output/telecom-general_{verified,categorized}.csv  (LLM audit of the raw sheet)
        benchmark/scripts/curation.py   (hand-checked edits)
Writes  benchmark/questions/all_questions.csv + one CSV per query type (T1..T6)
        benchmark/claude_failures.csv, benchmark/stats.csv, benchmark/changelog.csv

Deterministic: rerunning gives the same output. Edit curation.py, not the outputs.
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import pandas as pd

BENCH = Path(__file__).resolve().parent.parent
ROOT = BENCH.parent
RAW = BENCH / "raw"
UNF = RAW / "unfiltered_data"
QA_OUT = BENCH / "qa_analysis" / "output"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(BENCH / "qa_analysis"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
logging.disable(logging.CRITICAL)

from verify_qa_csv import Document, clause_patterns  # noqa: E402
from make_review_sheet import VERDICT_LABEL, modifications  # noqa: E402
from curation import EDITS  # noqa: E402

KB = ROOT / "knowledge_base" / "documents"
DOCS = sorted(p.name for p in KB.iterdir() if p.is_dir())
DOC_BY_KEY = {d.lower(): d for d in DOCS}

TYPE_NAMES = {
    "T1": "Single-fact lookup", "T2": "Enumerative", "T3": "Numeric / tariff",
    "T4": "Procedural / conditional", "T5": "Cross-document", "T6": "Unanswerable / out-of-scope",
}
TYPE_FILES = {"T1": "T1_single_fact", "T2": "T2_enumerative", "T3": "T3_numeric_tariff",
              "T4": "T4_procedural_conditional", "T5": "T5_cross_document", "T6": "T6_unanswerable"}

COLUMNS = ["id", "query_type", "query_type_name", "source_documents", "question", "answer", "page", "clause",
           "topic", "reasoning_type", "pitfall", "later_instrument_note", "needs_verification", "claude_result",
           "prior_verification", "origin_file", "origin_row", "legacy_id", "original_question", "changes"]

# How each document is named when a question has to be made standalone, and the words that already name it.
SCOPE = {
    "4G_cellular": ("the 4G/LTE Cellular Mobile Phone Services licensing guidelines", r"\b4G\b|LTE"),
    "BPO": ("BTRC's Call Center/BPO registration instructions", r"call cent|\bBPO\b"),
    "BWA": ("the BWA (Broadband Wireless Access) licensing guidelines", r"\bBWA\b|Broadband Wireless"),
    "CMS": ("the Cellular Mobile Services (CMS) licensing guidelines", r"\bCMS\b|Cellular Mobile Services"),
    "ICT_policy": ("the National ICT Policy (2002)", r"ICT Policy"),
    "ICX": ("the ICX licensing guidelines", r"\bICX\b|Interconnection Exchange"),
    "IIG_Guideline": ("the IIG licensing guidelines", r"\bIIG\b|International Internet Gateway"),
    "ISP": ("the ISP licensing guidelines", r"\bISPs?\b|Internet Service Provider"),
    "NTTN": ("the NTTN licensing guidelines", r"\bNTTN\b"),
    "nix_guide": ("the NIX licensing guidelines", r"\bNIX\b|National Internet Exchange"),
    "infra_sharing": ("the Infrastructure Sharing Guidelines", r"[Ii]nfrastructure [Ss]haring"),
    "VSAT": ("the VSAT licensing guidelines", r"\bVSAT\b"),
    "VTS": ("the Vehicle Tracking Services (VTS) licensing guidelines", r"\bVTS\b|Vehicle Tracking"),
    "Submarine_cable": ("the Submarine Cable (SC) licensing guidelines", r"\bSC\b|[Ss]ubmarine"),
    "Satelite": ("the Satellite Operator licensing guidelines", r"[Ss]atellite [Oo]perator"),
    "RFC": ("the 2024 Radio Frequency Charges notification", r"Radio Frequency Charges|\bRFC\b"),
}
KEEP_CAPS = {"Bangladesh", "BTRC", "Taka", "I"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
CHANGELOG: list[dict] = []


# --------------------------------------------------------------------------- helpers
def s(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()


def norm_doc(name: str) -> str:
    out = []
    for part in re.split(r"\s*;\s*", s(name)):
        key = re.sub(r"\.pdf$", "", part.strip(), flags=re.I).lower()
        if key:
            out.append(DOC_BY_KEY.get(key, part.strip()))
    return "; ".join(out)


def strip_pdf(text: str) -> str:
    return re.sub(r"(\w)\.pdf\b", r"\1", text)


def log(qid, field, old, new, reason, kind):
    if s(old) != s(new):
        CHANGELOG.append(dict(id=qid, field=field, old_value=s(old), new_value=s(new), change_type=kind, reason=reason))


def set_field(rec, field, new, reason, kind):
    log(rec["id"], field, rec.get(field, ""), new, reason, kind)
    if s(rec.get(field, "")) != s(new):
        rec[field] = new
        tag = f"{field}:{kind}"
        rec["changes"] = "; ".join(x for x in [rec.get("changes", ""), tag] if x)


def add_flag(rec, text):
    rec["needs_verification"] = " | ".join(x for x in [rec.get("needs_verification", ""), text] if x)


def fix_excel_page(page: str) -> str:
    """'10-Sep' -> '9-10' (Excel turned page ranges into dates)."""
    def rep(m):
        a, b = int(m.group(1)), MONTHS[m.group(2).lower()[:3]]
        return f"{min(a, b)}-{max(a, b)}"
    return re.sub(r"\b(\d{1,2})-(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", rep, page)


def tidy_page(page: str) -> str:
    page = s(page)
    if page.lower() in ("none", "nan", "not found"):
        return ""
    page = re.sub(r"^\s*(Page|p)\s*(?=\d)", "", page, flags=re.I)  # 'Page 8' / 'p10' -> '8' / '10'
    page = re.sub(r"(?<=[\s,])p(?=\d)", "", page) if not re.search(r"[A-Za-z_]{3,}", page) else page
    return strip_pdf(re.sub(r"\bp\.(\d)", r"p\1", page))


def scope_question(q: str, doc: str) -> str:
    if doc not in SCOPE:
        return q
    phrase, pat = SCOPE[doc]
    if re.search(pat, q):
        return q
    first = q.split()[0]
    if not (first in KEEP_CAPS or first.isupper() or any(c.isupper() for c in first[1:])):
        q = q[0].lower() + q[1:]
    return f"Under {phrase}, {q}"


def qnorm(q: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()


_DOC_CACHE: dict[str, Document] = {}


def kb_doc(name: str) -> Document:
    if name not in _DOC_CACHE:
        _DOC_CACHE[name] = Document(name, KB / name / "markdowns")
    return _DOC_CACHE[name]


def text_norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", t.lower())


def quote_on_pages(doc: Document, quote: str, phys: list[int]) -> bool:
    frags = [f for f in re.split(r"\[\.\.\.\]|\.\.\.|…|\n", quote) if len(text_norm(f)) >= 25]
    if not frags:
        return False
    frag = text_norm(max(frags, key=len))
    probe = frag[:60]
    return any(probe in text_norm(doc.pages[p]) for p in phys if p in doc.pages)


# --------------------------------------------------------------------------- source 1: telecom-general (518)
def load_telecom_general() -> list[dict]:
    raw = pd.read_csv(RAW / "telecom-general.csv", dtype=str, keep_default_na=False)
    verified = pd.read_csv(QA_OUT / "telecom-general_verified.csv", dtype=str, keep_default_na=False).set_index("_row")
    # verdict / action / suggestions, derived exactly as make_review_sheet.py does (no need to keep its CSV)
    review = pd.DataFrame({
        line: dict(question=v["Question"], verdict=VERDICT_LABEL.get(v["v_llm_verdict"], v["v_llm_verdict"]),
                   action=(a if (a := modifications(v.to_dict() | {"_row": line})[0]) != "None" else ""),
                   page_suggested=v["v_suggested_page"], clause_suggested=v["v_suggested_clause"])
        for line, v in verified.iterrows()}).T
    cats = pd.read_csv(QA_OUT / "telecom-general_categorized.csv", dtype=str, keep_default_na=False).set_index("row")
    corr = pd.read_csv(RAW / "telecom-general_corrections.csv", dtype=str, keep_default_na=False)
    field_map = {"Page": "page", "Answer": "answer", "Section / Clause / Heading": "clause"}

    recs = []
    for i, r in raw.iterrows():
        line = str(i + 2)
        rv, vf = review.loc[line], verified.loc[line]
        assert s(rv["question"]) == s(r["Question"]), f"review row mismatch at line {line}"
        rec = dict(id=f"TG-{line}", query_type=s(cats.loc[line, "category"]), source_documents=norm_doc(r["Source Document"]),
                   question=s(r["Question"]), answer=s(r["Answer"]), page=s(r["Page"]),
                   clause=s(r["Section / Clause / Heading"]), topic=s(r["Context"]),
                   prior_verification=f"LLM verifier: {s(rv['verdict'])}" + (f"; action: {s(rv['action'])}" if s(rv["action"]) else ""),
                   origin_file="raw/telecom-general.csv", origin_row=line, changes="", needs_verification="")
        if rec["source_documents"] != s(r["Source Document"]):
            log(rec["id"], "source_documents", r["Source Document"], rec["source_documents"], "Document name normalised to knowledge_base folder", "auto")

        # 1. manual corrections sheet (each has page evidence)
        for _, c in corr[corr["File Line"] == line].iterrows():
            set_field(rec, field_map[c["Field"]], s(c["Corrected Value"]), f"{c['Issue Type']}: {c['Evidence']}", "corrections-sheet")
        # 2. Excel-mangled page ranges + page formatting
        set_field(rec, "page", tidy_page(fix_excel_page(rec["page"])), "Excel date-mangled page range / page format normalised", "auto")
        # 3. verifier citation suggestions, applied only when the quoted evidence is found on that page
        if s(rv["action"]) == "Update citation" and rec["id"] not in EDITS:
            apply_citation_suggestion(rec, rv, vf)
        recs.append(rec)
    return recs


def apply_citation_suggestion(rec: dict, rv, vf) -> None:
    doc = kb_doc(rec["source_documents"])
    sp, sc = s(rv["page_suggested"]).replace(".0", ""), s(rv["clause_suggested"])
    quote = s(vf["v_llm_evidence"])
    target_printed = [int(sp)] if sp.isdigit() else [int(x) for x in s(vf["v_pages_parsed"]).split(",") if x.isdigit()]
    phys = sorted({ph for p in target_printed for ph in doc.physical_for(p)})
    quote_ok = quote_on_pages(doc, quote, phys)
    clause_ok = True
    if sc:
        pats = clause_patterns(sc if re.search(r"[A-Za-z]", sc) else f"Clause {sc}")
        near = phys + [p - 1 for p in phys]
        clause_ok = bool(pats) and any(pat.search(doc.pages.get(p, "")) for _, pat in pats for p in near)
    why = f"LLM verifier evidence: \"{quote[:140]}\""
    if quote_ok and clause_ok:
        if sp:
            set_field(rec, "page", sp, why + " (quote found on this page)", "verifier-confirmed")
        if sc:
            new = sc if re.match(r"(?i)(clause|section|schedule|appendix|item|annex|licen)", sc) else f"Clause {sc}"
            set_field(rec, "clause", new, why + " (clause number found on this page)", "verifier-confirmed")
    else:
        what = ", ".join(x for x in [f"page {sp}" if sp else "", f"clause {sc}" if sc else ""] if x)
        add_flag(rec, f"Verifier suggests citation {what}; not confirmed by text search ({'quote' if not quote_ok else 'clause number'} not found on page)")


# --------------------------------------------------------------------------- source 2: RFC / Satellite / Submarine general (159)
def load_rss() -> list[dict]:
    df = pd.read_csv(UNF / "RFC,Satellite&submarine - General  ques.csv", dtype=str, keep_default_na=False)
    recs = []
    for _, r in df.iterrows():
        rec = dict(id=f"RSS-{r['row']}", query_type=s(r["type"]), source_documents=norm_doc(r["document"]),
                   question=s(r["question"]), answer=s(r["answer"]), page=tidy_page(r["page_cited"]), clause=s(r["clause_cited"]),
                   prior_verification=f"Reviewer: {s(r['verdict'])} (evidence {s(r['evidence_location'])})",
                   origin_file="raw/unfiltered_data/RFC,Satellite&submarine - General  ques.csv", origin_row=s(r["row"]),
                   changes="", needs_verification="")
        recs.append(rec)
    return recs


# --------------------------------------------------------------------------- source 3: ICT_policy / BPO / CMS general (89; rows 78-89 are cross-doc)
IBC_TYPES = {  # assigned by hand; per-document counts matched the team's summary sheet (TelecomCategorized.csv, since removed as redundant)
    **{r: "T1" for r in [1, 2, 3, 4, 5, 6, 25, 26, 27, 28, 29, 52, 53, 54, 55, 56]},
    **{r: "T2" for r in [7, 8, 9, 10, 11, 30, 31, 32, 33, 57, 58, 59, 60, 61]},
    **{r: "T3" for r in [12, 13, 14, 15, 16, 34, 35, 36, 37, 38, 39, 40, 41, 62, 63, 64, 65, 66, 67, 68, 69]},
    **{r: "T4" for r in [17, 18, 19, 20, 42, 43, 44, 45, 46, 47, 70, 71, 72, 73, 74]},
    **{r: "T6" for r in [21, 22, 23, 24, 48, 49, 50, 51, 75, 76, 77]},
}


def load_ibc() -> tuple[list[dict], pd.DataFrame]:
    df = pd.read_csv(UNF / "TelecomRAG - GenralQuestion.csv", dtype=str, keep_default_na=False)
    recs = []
    for _, r in df.iterrows():
        n = int(r["row"])
        if n >= 78:
            continue  # same 12 questions as the cross-document sheet XD-01..XD-12; handled as cross-document items
        rec = dict(id=f"IBC-{n}", query_type=IBC_TYPES[n], source_documents=norm_doc(r["document"]),
                   question=s(r["question"]), answer=s(r["answer"]),
                   page=tidy_page(r["page_suggested"] or r["page_cited"]), clause=s(r["clause_suggested"] or r["clause_cited"]),
                   prior_verification=f"Reviewer: {s(r['verdict'])} (evidence {s(r['evidence_location'])})",
                   origin_file="raw/unfiltered_data/TelecomRAG - GenralQuestion.csv", origin_row=str(n),
                   changes="", needs_verification="")
        recs.append(rec)
    return recs, df[df["row"].astype(int) >= 78]


# --------------------------------------------------------------------------- source 4: cross-document sheets
def parse_claude(raw: str, how: str = "") -> tuple[str, str, str]:
    """-> (result, claude_answer, how_it_failed) from the free-text annotation columns."""
    raw = s(raw)
    if not raw:
        return "", "", ""
    if re.match(r"(?i)no\b", raw):
        return "Correct", "", s(how)
    lines = [ln for ln in raw.splitlines() if not re.fullmatch(r"\s*[a-z]+\s*", ln)]  # drop pasted source chips ('scribd' ...)
    txt = "\n".join(lines).strip()
    head = txt[:40].lower()
    if head.startswith("no"):
        return "Correct", "", s(how)
    m = re.match(r"(?is)\s*(yes[, ]*partially\.?|yes)\s*(?:it'?s|its)?\s*ans\s*-?\s*(.*)", txt)
    if m:
        res = "Partially wrong" if "partial" in m.group(1).lower() else "Wrong"
        return res, re.sub(r"[ \t]{2,}", " ", m.group(2)).strip(), s(how)
    m = re.search(r"(?is)(.*?)\s*(Partially Wrong|Wrong|Correct)\s*$", txt)  # XD sheet: answer text then verdict
    if m:
        return m.group(2).capitalize(), m.group(1).strip(), s(how)
    return "Unclear", txt, s(how)


def load_cross(ibc_multi: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    recs, fails = [], []

    def base(xid, legacy, r, origin, row):
        docs = norm_doc(strip_pdf(r["Source Document"]))
        rt = s(r["Reasoning Type"])
        qt = "T6" if rt.lower().startswith("unanswerable") else "T5"
        return dict(id=xid, legacy_id=legacy, query_type=qt, source_documents=docs, question=s(r["Question"]),
                    answer=s(r["Answer"]), page=tidy_page(r["Page"]), clause=strip_pdf(s(r["Section / Clause / Heading"])),
                    reasoning_type=rt, pitfall=s(r["Pitfall"]), origin_file=origin, origin_row=row,
                    changes="", needs_verification="")

    # (a) existing 22 (X01-X22)
    df = pd.read_csv(RAW / "cross_document_questions.csv", dtype=str, keep_default_na=False)
    for i, r in df.iterrows():
        rec = base(f"X-{i + 1:02d}", s(r["ID"]), r, "raw/cross_document_questions.csv", str(i + 2))
        rec.update(topic=s(r["Context"]), prior_verification="Author-cited page evidence; key figures spot-checked against KB in this build")
        recs.append(rec)
    # (b) RFC / Satellite / Submarine cross (X01-X12; X13-X15 are empty)
    df = pd.read_csv(UNF / "RFC,Satellite&submarine - Cross.csv", dtype=str, keep_default_na=False)
    df = df[df["Question"].str.strip() != ""]
    for k, (i, r) in enumerate(df.iterrows()):
        rec = base(f"X-{23 + k:02d}", f"RSS-{s(r['ID'])}", r, "raw/unfiltered_data/RFC,Satellite&submarine - Cross.csv", str(i + 2))
        rec.update(topic=s(r["Context"]), prior_verification=f"Pitfall check: {s(r['Verdict'])}. {s(r['Pitfall Check (evidence and pages)'])}")
        res, ans, how = parse_claude(r["Does it Fails ?"], r["How does it fail"])
        rec["claude_result"] = res
        recs.append(rec)
        if res and res != "Correct":
            fails.append(dict(rec=rec, claude_answer=ans, how_it_failed=how))
    # (c) ICT/BPO/CMS cross sheet XD-01..12 (== GenralQuestion rows 78-89)
    df = pd.read_csv(UNF / "TelecomRAG - cross_document_sheet.csv", dtype=str, keep_default_na=False)
    for k, (i, r) in enumerate(df.iterrows()):
        twin = ibc_multi[ibc_multi["question"].map(qnorm) == qnorm(r["Question"])]
        assert len(twin) == 1, r["ID"]
        rec = base(f"X-{35 + k:02d}", f"{s(r['ID'])} / IBC-{twin.iloc[0]['row']}", r,
                   "raw/unfiltered_data/TelecomRAG - cross_document_sheet.csv", str(i + 2))
        rec.update(topic="", prior_verification=f"Reviewer: {s(twin.iloc[0]['verdict'])}. Pitfall check: {s(r['Pitfall Check'])}")
        rec["context_note"] = s(r["Context"])
        res, ans, how = parse_claude(r["Claude Results Correct"])
        rec["claude_result"] = res
        recs.append(rec)
        if res and res != "Correct":
            fails.append(dict(rec=rec, claude_answer=ans, how_it_failed=s(r["Pitfall Check"])))
    return recs, fails


# --------------------------------------------------------------------------- build
def main() -> None:
    tg = load_telecom_general()
    rss = load_rss()
    ibc, ibc_multi = load_ibc()
    cross, fails = load_cross(ibc_multi)
    recs = tg + rss + ibc + cross
    by_id = {r["id"]: r for r in recs}
    assert len(by_id) == len(recs)

    # manual, hand-checked edits
    for qid, edit in EDITS.items():
        rec = by_id[qid]
        for field, val in edit.items():
            if not field.startswith("_"):
                set_field(rec, field, val, edit.get("_reason", ""), "manual")
        if "_flag" in edit:
            add_flag(rec, edit["_flag"])
        elif re.search(r"action: (Fix|Amend|Update citation)", rec["prior_verification"]):
            rec["prior_verification"] += " -> resolved by manual source check"

    # standalone questions: name the document when a single-document question does not
    for rec in recs:
        docs = rec["source_documents"].split("; ")
        if len(docs) == 1:
            new = scope_question(rec["question"], docs[0])
            if new != rec["question"]:
                rec["original_question"] = rec["question"]
                set_field(rec, "question", new, "Question did not name its document; scoped so it is answerable in the 25-document corpus", "scope")

    # duplicates (same document, same normalised question)
    seen: dict[tuple, str] = {}
    for rec in recs:
        key = (rec["source_documents"], qnorm(rec.get("original_question") or rec["question"]))
        if key in seen:
            add_flag(rec, f"Possible duplicate of {seen[key]}")
        else:
            seen[key] = rec["id"]

    # sanity flags
    for rec in recs:
        if not rec["answer"]:
            add_flag(rec, "Empty answer")
        if rec["query_type"] not in TYPE_NAMES:
            add_flag(rec, f"Unknown query type '{rec['query_type']}'")
        if rec["query_type"] != "T6" and re.match(r"(?i)\s*(not (specified|found|answerable)|no information)", rec["answer"]):
            add_flag(rec, "Answer says 'not found' but type is not T6")
        if not rec["page"] and rec["query_type"] != "T6":
            add_flag(rec, "No page citation")

    for rec in recs:
        rec["query_type_name"] = TYPE_NAMES.get(rec["query_type"], "")
        rec.setdefault("claude_result", "")
        if rec.get("context_note"):
            rec["topic"] = rec.pop("context_note")

    df = pd.DataFrame(recs).reindex(columns=COLUMNS).fillna("")
    order = {"TG": 0, "RSS": 1, "IBC": 2, "X": 3}
    df["_o1"] = df["id"].str.split("-").str[0].map(order)
    df["_o2"] = df["id"].str.split("-").str[-1].astype(int)
    df = df.sort_values(["query_type", "_o1", "_o2"]).drop(columns=["_o1", "_o2"])

    out_q = BENCH / "questions"
    out_q.mkdir(exist_ok=True)
    df.to_csv(out_q / "all_questions.csv", index=False)
    for t, name in TYPE_FILES.items():
        df[df["query_type"] == t].to_csv(out_q / f"{name}.csv", index=False)

    # claude failures (copies)
    fail_rows = [dict(id=f["rec"]["id"], legacy_id=f["rec"]["legacy_id"], query_type=f["rec"]["query_type"],
                      source_documents=f["rec"]["source_documents"], question=by_id[f["rec"]["id"]]["question"],
                      reference_answer=by_id[f["rec"]["id"]]["answer"], claude_result=f["rec"]["claude_result"],
                      claude_answer=f["claude_answer"], how_it_failed=f["how_it_failed"], pitfall=by_id[f["rec"]["id"]]["pitfall"])
                 for f in fails]
    pd.DataFrame(fail_rows).to_csv(BENCH / "claude_failures.csv", index=False)

    # stats: one row per corpus document (single-document questions) + multi-document + total
    rows = []
    multi = df[df["source_documents"].str.contains(";")]
    for d in DOCS + ["MULTI-DOCUMENT", "TOTAL"]:
        sub = multi if d == "MULTI-DOCUMENT" else df if d == "TOTAL" else df[df["source_documents"] == d]
        row = {"document": d}
        for t in TYPE_NAMES:
            row[t] = int((sub["query_type"] == t).sum())
        row["total"] = len(sub)
        row["needs_verification"] = int((sub["needs_verification"] != "").sum())
        row["claude_tested"] = int((sub["claude_result"] != "").sum())
        row["claude_failed"] = int(sub["claude_result"].isin(["Wrong", "Partially wrong"]).sum())
        row["in_multi_doc_questions"] = str(int(multi["source_documents"].str.split("; ").apply(lambda x: d in x).sum())) if d in DOCS else ""
        rows.append(row)
    pd.DataFrame(rows).to_csv(BENCH / "stats.csv", index=False)
    # same counts by where the questions came from, appended for tracking per source sheet
    src = df.assign(source=df["origin_file"].str.replace(r"^raw/(unfiltered_data/)?", "", regex=True))
    by_src = src.pivot_table(index="source", columns="query_type", values="id", aggfunc="count", fill_value=0)
    by_src["total"] = by_src.sum(axis=1)
    by_src.reset_index().to_csv(BENCH / "stats_by_source.csv", index=False)

    pd.DataFrame(CHANGELOG).to_csv(BENCH / "changelog.csv", index=False)
    print(f"{len(df)} questions | {df['needs_verification'].ne('').sum()} need verification | "
          f"{len(fail_rows)} Claude failures | {len(CHANGELOG)} logged changes")
    print(df["query_type"].value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
