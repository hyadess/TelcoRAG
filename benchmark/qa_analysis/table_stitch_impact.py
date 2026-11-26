"""
Which benchmark questions touch tables that cross a page break?

Runs the stage-1 table stitcher IN MEMORY over every document's raw page
markdown (nothing is written to knowledge_base/), then marks each benchmark
question:

  direct    - an evidence page of the question is a page the stitcher changes or
              flags, or the page just before it (where the continued table starts)
  document  - the question cites a document where the stitcher acts, but none
              of its evidence pages is at such a boundary
  none      - no cited document is touched by stitching

Benchmark pages are PRINTED page numbers ("physical pN" when unnumbered);
they are mapped to physical pages with verify_qa_csv.Document (footer
"Page N of M" map, identity fallback).

Output: qa_analysis/output/table_stitch_impact.csv (all questions) and a summary
of the cross-document ones on stdout.

Usage:  python benchmark/qa_analysis/table_stitch_impact.py
"""

from __future__ import annotations

import csv
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from system.config.settings import KNOWLEDGE_BASE_DIR  # noqa: E402
from system.pipeline.stage1_extraction.table_stitcher import stitch_pages  # noqa: E402
from verify_qa_csv import Document, parse_pages  # noqa: E402

QUESTIONS = ROOT / "benchmark" / "questions" / "all_questions.csv"
OUT = HERE / "output" / "table_stitch_impact.csv"
CHANGED = {"stitched", "stitched_caption_only"}
FLAGGED = {"flag_new_table_without_caption"}


def stitch_boundaries(folder: Path) -> dict:
    """Physical pages changed/flagged by the stitcher, plus where those tables start."""
    md = folder / "markdowns"
    files = sorted(md.glob("page_*.md"), key=lambda p: int(p.stem.split("_")[1]))
    if not files:
        return {}
    _, report = stitch_pages([f.read_text(encoding="utf-8") for f in files])
    phys = [int(f.stem.split("_")[1]) for f in files]
    changed = {phys[r["page"] - 1] for r in report if r["action"] in CHANGED}
    flagged = {phys[r["page"] - 1] for r in report if r["action"] in FLAGGED}
    starts = {p - 1 for p in changed}
    return {"changed": changed, "flagged": flagged, "boundary": changed | flagged | starts}


def evidence_by_doc(row: dict, docs: list[str]) -> dict[str, list[str]]:
    """'Satelite p6, p8; RFC p1' -> {'Satelite': ['p6','p8'], 'RFC': ['p1']}."""
    raw = (row.get("page") or "").strip()
    out: dict[str, list[str]] = {d: [] for d in docs}
    for seg in [s.strip() for s in raw.split(";") if s.strip()]:
        owner = next((d for d in docs if seg.lower().startswith(d.lower())), None)
        if owner is None:
            owner = docs[0] if len(docs) == 1 else None
            body = seg
        else:
            body = seg[len(owner):]
        if owner is not None:
            out[owner].append(body)
    return out


def physical_pages(doc: Document | None, body: str) -> set[int]:
    pages: set[int] = set()
    for part in re.split(r",", body):
        part = part.strip()
        m = re.search(r"physical\s*p?(\d+)", part, re.I)
        if m:
            pages.add(int(m.group(1)))
            continue
        for printed in parse_pages(part):
            cands = doc.physical_for(printed) if doc else []
            pages.update(cands or [printed])
    return pages


def main() -> None:
    folders = {p.name.lower(): p for p in Path(KNOWLEDGE_BASE_DIR).iterdir() if p.is_dir()}
    bounds = {name: stitch_boundaries(f) for name, f in folders.items()}
    affected_docs = {n for n, b in bounds.items() if b and (b["changed"] or b["flagged"])}
    loaded: dict[str, Document] = {}

    rows = list(csv.DictReader(open(QUESTIONS, encoding="utf-8")))
    out_rows = []
    for r in rows:
        docs = [d.strip() for d in r["source_documents"].split(";") if d.strip()]
        ev = evidence_by_doc(r, docs)
        hits, docs_hit = [], []
        for d in docs:
            key = d.lower()
            if key not in affected_docs:
                continue
            docs_hit.append(d)
            if key not in loaded:
                loaded[key] = Document(d, folders[key] / "markdowns")
            b = bounds[key]
            for body in ev.get(d, []):
                for p in sorted(physical_pages(loaded[key], body)):
                    if p in b["boundary"]:
                        kind = "flagged" if p in b["flagged"] else (
                            "continued" if p in b["changed"] else "table-start")
                        hits.append(f"{d} phys{p} ({kind})")
        level = "direct" if hits else ("document" if docs_hit else "none")
        out_rows.append({
            "id": r["id"],
            "query_type": r["query_type"],
            "cross_document": "yes" if len(docs) > 1 else "no",
            "source_documents": r["source_documents"],
            "page": r["page"],
            "stitch_impact": level,
            "affected_documents": "; ".join(docs_hit),
            "boundary_pages_cited": "; ".join(hits),
            "question": r["question"],
        })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    print("Documents where stitching acts:", ", ".join(sorted(
        next(p.name for p in folders.values() if p.name.lower() == k) for k in affected_docs)))
    for label, sel in (("ALL", out_rows), ("CROSS-DOC", [x for x in out_rows if x["cross_document"] == "yes"])):
        print(f"{label}: {len(sel)} questions -> {dict(Counter(x['stitch_impact'] for x in sel))}")
    print("\nCross-document questions touching affected documents:")
    for x in out_rows:
        if x["cross_document"] == "yes" and x["stitch_impact"] != "none":
            print(f"  {x['id']:<8} {x['stitch_impact']:<9} {x['source_documents']:<40} "
                  f"{x['boundary_pages_cited'] or '-'}")
    print(f"\nWrote {OUT}")


if __name__ == "__main__":
    main()
