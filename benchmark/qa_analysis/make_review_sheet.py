"""Turn the verifier output into a compact, human-readable review sheet.

Reads <name>_verified.csv produced by verify_qa_csv.py and writes one row per
question with: the question, the answer, the verdict, and a plain-English
"modification needed" column built from the flags, the judge's suggested
page/clause and its issue note. Rows that need work come first.

Usage:
    python benchmark/qa_analysis/make_review_sheet.py                      # default in/out
    python benchmark/qa_analysis/make_review_sheet.py --only-problems      # drop PASS rows
    python benchmark/qa_analysis/make_review_sheet.py --in benchmark/qa_analysis/output/x_verified.csv --out review.csv
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # repo root: benchmark/qa_analysis/ -> TelcoRAG/
DEFAULT_IN = HERE / "output" / "telecom-general_verified.csv"

VERDICT_LABEL = {
    "SUPPORTED": "Correct",
    "PARTIALLY_SUPPORTED": "Partially correct",
    "CONTRADICTED": "Wrong",
    "NOT_FOUND": "Not found on cited pages",
    "": "Not judged",
}


def modifications(row: dict) -> tuple[str, str]:
    """Return (action, details): a short verb phrase and the concrete edits to make."""
    flags = set(filter(None, row["v_flags"].split(";")))
    verdict = row["v_llm_verdict"]
    edits: list[str] = []

    # --- answer
    if verdict == "CONTRADICTED":
        edits.append("Fix answer: " + (row["v_llm_issues"] or "text contradicts it"))
    elif verdict == "PARTIALLY_SUPPORTED":
        edits.append("Amend answer: " + (row["v_llm_issues"] or "detail missing or differs"))
    elif verdict == "NOT_FOUND":
        edits.append("Locate source: answer not found on cited pages ±2; re-check page/clause or drop the row")
    elif "numbers_missing_from_cited_page" in flags:
        edits.append(f"Check numbers not on any nearby page: {row['v_missing_numbers']}")

    # --- page
    if row["v_suggested_page"]:
        edits.append(f"Page: change '{row['Page']}' -> {row['v_suggested_page']}")
    elif "page_not_in_document" in flags:
        edits.append(f"Page '{row['Page']}' does not exist in the document")
    elif "numbers_on_neighbour_page_only" in flags and verdict == "SUPPORTED":
        edits.append(f"Page: figures are on a neighbouring page ({row['v_llm_evidence_page']})")

    # --- clause
    if "clause_missing_in_csv" in flags:
        edits.append(f"Clause: empty -> add '{row['v_suggested_clause']}'" if row["v_suggested_clause"] else "Clause: empty, fill in")
    elif row["v_suggested_clause"]:
        edits.append(f"Clause: change '{row['Section / Clause / Heading']}' -> '{row['v_suggested_clause']}'")
    elif "clause_not_found_anywhere" in flags:
        edits.append(f"Clause '{row['Section / Clause / Heading']}' not found anywhere in the document")
    elif "clause_not_on_cited_page" in flags and verdict == "SUPPORTED" and not row["v_suggested_page"]:
        edits.append(f"Clause number found on {row['v_clause_found_on_pages']} rather than the cited page; verify")

    # --- excel damage in the page cell
    if any(m in row["Page"] for m in ("-Jan", "-Feb", "-Mar", "-Apr", "-May", "-Jun", "-Jul", "-Aug", "-Sep", "-Oct", "-Nov", "-Dec")):
        edits.append(f"Page cell is Excel-mangled ('{row['Page']}' = pages {row['v_pages_parsed'].replace(',', '-')}); retype as text")

    if not edits:
        return "None", ""
    if verdict in ("CONTRADICTED", "NOT_FOUND") or "clause_not_found_anywhere" in flags or "page_not_in_document" in flags:
        return "Fix", " | ".join(edits)
    if verdict == "PARTIALLY_SUPPORTED":
        return "Amend", " | ".join(edits)
    return "Update citation", " | ".join(edits)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="src", type=Path, default=DEFAULT_IN)
    ap.add_argument("--out", type=Path, help="default: <in dir>/<name>_review.csv")
    ap.add_argument("--only-problems", action="store_true", help="omit rows that need no change")
    args = ap.parse_args()

    rows = list(csv.DictReader(args.src.open(encoding="utf-8")))
    out_rows = []
    for r in rows:
        action, details = modifications(r)
        out_rows.append({
            "row": r["_row"],
            "document": r["Source Document"].strip(),
            "question": r["Question"],
            "answer": r["Answer"],
            "verdict": VERDICT_LABEL.get(r["v_llm_verdict"], r["v_llm_verdict"]),
            "action": action,
            "modification_needed": details,
            "page_cited": r["Page"],
            "page_suggested": r["v_suggested_page"],
            "clause_cited": r["Section / Clause / Heading"],
            "clause_suggested": r["v_suggested_clause"],
            "evidence_quote": r["v_llm_evidence"],
            "evidence_location": " ".join(x for x in (r["v_llm_evidence_page"], r["v_llm_evidence_clause"]) if x).strip(),
        })

    order = {"Fix": 0, "Amend": 1, "Update citation": 2, "None": 3}
    out_rows.sort(key=lambda x: (order[x["action"]], x["document"], int(x["row"])))
    if args.only_problems:
        out_rows = [x for x in out_rows if x["action"] != "None"]

    out = args.out or args.src.with_name(args.src.stem.replace("_verified", "") + "_review.csv")
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    counts = {a: sum(1 for x in out_rows if x["action"] == a) for a in order}
    print(f"{len(out_rows)} rows -> {out}")
    print("actions:", counts)
    print("verdicts:", {v: sum(1 for x in out_rows if x["verdict"] == v) for v in VERDICT_LABEL.values() if any(x["verdict"] == v for x in out_rows)})


if __name__ == "__main__":
    main()
