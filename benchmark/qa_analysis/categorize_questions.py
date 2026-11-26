"""Classify each question in a Q/A CSV into the six query types of paper/guideline.md §7.3.2.

    T1 Single-fact lookup      one value / short phrase from one subsection
    T2 Enumerative             a closed list that must be complete
    T3 Numeric / tariff        a fee, rate, or threshold (schedule or table)
    T4 Procedural/conditional  a process, or an obligation with conditions/exceptions
    T5 Cross-document          needs two or more documents
    T6 Unanswerable            the corpus does not answer it

Gemini classifies questions in batches (structured JSON); a keyword heuristic
gives a second opinion so disagreements can be eyeballed. Output = original
columns + category, reason, heuristic, agree, and a per-document distribution.

Usage:
    python benchmark/qa_analysis/categorize_questions.py benchmark/raw/telecom-general.csv
    python benchmark/qa_analysis/categorize_questions.py benchmark/raw/telecom-general.csv --doc ICX --limit 20
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # repo root: benchmark/qa_analysis/ -> TelcoRAG/
sys.path.insert(0, str(ROOT))

logger = logging.getLogger("categorize_questions")

CATEGORIES = {
    "T1": "Single-fact lookup",
    "T2": "Enumerative",
    "T3": "Numeric / tariff",
    "T4": "Procedural / conditional",
    "T5": "Cross-document",
    "T6": "Unanswerable / out-of-scope",
}

PROMPT = """You are labelling questions from a question-answer dataset built over 25 Bangladeshi telecom licensing / regulatory documents (ISP, ICX, IIG, NTTN, BWA, VSAT, VTS, 4G cellular, infrastructure sharing, NIX, ...).

Assign each question exactly one of these six types (taken from the study design):

T1 Single-fact lookup — the answer is one value or a short phrase found in one subsection (a definition, a name, a duration, a yes/no with one reason).
T2 Enumerative — the answer is a closed list that must be complete (categories, criteria, documents to submit, members of a body).
T3 Numeric / tariff — the answer is a fee, rate, percentage, amount, or threshold, typically from a fee schedule or table. Prefer T3 over T1 whenever the core of the answer is money or a numeric limit.
T4 Procedural / conditional — the answer is a process (steps, how to apply/renew/appeal) or an obligation with conditions and exceptions, typically spanning adjacent subsections. Prefer T4 over T1 when the answer hinges on "if / unless / within N days then ...".
T5 Cross-document — answering correctly requires combining two or more different source documents (e.g. comparing fees across licence types).
T6 Unanswerable / out-of-scope — the corpus does not answer it (different jurisdiction, repealed provision, absent topic), or the reference answer itself says the document does not specify.

Use the reference answer only to understand what kind of answer is expected; do not grade it.
Return one entry per input id, in the same order.

Questions:
{items}
"""


class Label(BaseModel):
    id: int
    category: str = Field(description="One of T1, T2, T3, T4, T5, T6")
    reason: str = Field(description="One short clause explaining the choice")


class Labels(BaseModel):
    labels: list[Label]


def heuristic(question: str, answer: str) -> str:
    """Cheap keyword classifier used as a second opinion."""
    q, a = question.lower(), answer.lower()
    if re.search(r"not specified|does not (specify|mention|state)|not mentioned|no information", a[:120]):
        return "T6"
    if re.search(r"\b(taka|tk\.?|bdt|fee|charge|percent|%|revenue share|penalty|fine|deposit|security money|price)\b", q) or re.search(r"\btaka\b|\btk\.?\s?\d|\d+\s?%", a):
        return "T3"
    if re.search(r"\b(what are|list|which (documents|criteria|categories|types|conditions)|how many (types|categories))\b", q) or a.count(";") >= 2 or len(re.findall(r"\(\w\)|\b\d\)|(?:^|\n)\s*[-•]", a)) >= 3:
        return "T2"
    if re.search(r"\b(how (do|does|can|should|is|must)|procedure|process|steps|what happens if|if .* fails|within how|under what (conditions|circumstances)|when (can|must|shall))\b", q) or re.search(r"\b(within \d+|unless|provided that|in case of|failing which|subject to)\b", a):
        return "T4"
    return "T1"


def classify_batch(batch: list[dict]) -> dict[int, Label]:
    from system.clients.gemini import structured_response

    items = "\n".join(
        f"[{r['_id']}] Q: {r['Question']}\n     A: {r['Answer'][:400]}" for r in batch
    )
    out = structured_response(PROMPT.format(items=items), Labels, role="benchmark_categorize")
    if out is None:
        return {}
    valid = {}
    for lab in out.labels:
        cat = lab.category.strip().upper()[:2]
        if cat in CATEGORIES:
            valid[lab.id] = Label(id=lab.id, category=cat, reason=lab.reason)
    return valid


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--out", type=Path, help="default benchmark/qa_analysis/output/<name>_categorized.csv")
    ap.add_argument("--doc", help="only this Source Document")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--batch-size", type=int, default=25)
    ap.add_argument("--fresh", action="store_true", help="ignore cached labels")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("GeminiClient", "httpx", "google_genai.models"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    rows = list(csv.DictReader(args.csv.open(encoding="utf-8-sig")))
    for i, r in enumerate(rows):
        r["_id"] = i + 2  # spreadsheet row number
    if args.doc:
        rows = [r for r in rows if r["Source Document"].strip().lower() == args.doc.lower()]
    if args.limit:
        rows = rows[: args.limit]

    out = args.out or (HERE / "output" / f"{args.csv.stem}_categorized.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    cache_path = out.with_suffix(".cache.json")
    cache: dict = {} if args.fresh or not cache_path.exists() else json.loads(cache_path.read_text())

    def key(r: dict) -> str:
        return hashlib.sha1((r["Question"] + "||" + r["Answer"]).encode()).hexdigest()

    todo = [r for r in rows if key(r) not in cache]
    logger.info("%d rows, %d need classification", len(rows), len(todo))
    for i in range(0, len(todo), args.batch_size):
        batch = todo[i : i + args.batch_size]
        labels = classify_batch(batch)
        for r in batch:
            lab = labels.get(r["_id"])
            if lab:
                cache[key(r)] = {"category": lab.category, "reason": lab.reason}
            else:
                logger.warning("row %d not labelled by the model", r["_id"])
        cache_path.write_text(json.dumps(cache, indent=1))
        logger.info("classified %d/%d", min(i + args.batch_size, len(todo)), len(todo))

    results = []
    for r in rows:
        lab = cache.get(key(r), {})
        cat = lab.get("category", "")
        heur = heuristic(r["Question"], r["Answer"])
        results.append({
            "row": r["_id"],
            **{k: v for k, v in r.items() if k != "_id"},
            "category": cat,
            "category_name": CATEGORIES.get(cat, ""),
            "reason": lab.get("reason", ""),
            "heuristic": heur,
            "agree": "yes" if cat == heur else ("" if not cat else "no"),
        })

    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)

    # distribution table
    per_doc: dict[str, Counter] = defaultdict(Counter)
    total: Counter = Counter()
    for x in results:
        per_doc[x["Source Document"].strip()][x["category"] or "?"] += 1
        total[x["category"] or "?"] += 1
    cats = list(CATEGORIES) + (["?"] if total["?"] else [])
    summary = out.with_name(out.stem + "_summary.csv")
    with summary.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["document", *cats, "total"])
        for d in sorted(per_doc):
            w.writerow([d, *[per_doc[d][c] for c in cats], sum(per_doc[d].values())])
        w.writerow(["ALL", *[total[c] for c in cats], len(results)])

    print(f"\n{len(results)} rows -> {out}\nsummary -> {summary}\n")
    print(f"{'document':14s}" + "".join(f"{c:>5s}" for c in cats) + "  total")
    for d in sorted(per_doc):
        print(f"{d:14s}" + "".join(f"{per_doc[d][c]:5d}" for c in cats) + f"  {sum(per_doc[d].values()):5d}")
    print(f"{'ALL':14s}" + "".join(f"{total[c]:5d}" for c in cats) + f"  {len(results):5d}")
    agree = sum(1 for x in results if x["agree"] == "yes")
    print(f"\nmodel vs keyword heuristic agreement: {agree}/{len(results)} ({agree / len(results):.0%}); 'agree=no' rows are worth a glance")


if __name__ == "__main__":
    main()
