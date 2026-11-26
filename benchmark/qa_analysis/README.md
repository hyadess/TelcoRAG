# qa_analysis

Tools for auditing a ground-truth Q/A CSV (`Source Document, Question, Answer, Context, Page, Section / Clause / Heading`)
against the page markdown in `knowledge_base/documents/`.

| Script | What it does | Output (in `output/`) |
| --- | --- | --- |
| `verify_qa_csv.py` | Per row: resolves printed→physical page, checks the clause number is on that page, checks the answer's numbers/keywords, and asks Gemini whether the answer is supported by the cited page ±2 neighbours. | `<name>_verified.csv` (+ `.cache.json` while running, so reruns only re-judge changed rows) |
| `make_review_sheet.py` | Condenses the verified CSV into a review sheet: question, answer, verdict, `action` (Fix / Amend / Update citation / None) and a plain-English `modification_needed` column. | `<name>_review.csv` (not kept: the benchmark build derives the same verdict/action from `_verified.csv`) |
| `categorize_questions.py` | Labels every question with the query type from `paper/guideline.md` §7.3.2 (T1 single-fact … T6 unanswerable) via Gemini, with a keyword heuristic as a second opinion. | `<name>_categorized.csv`, `<name>_categorized_summary.csv` (summary not kept: see `../stats.csv`) |

```bash
python benchmark/qa_analysis/verify_qa_csv.py benchmark/raw/telecom-general.csv          # ~10 min, 518 LLM calls
python benchmark/qa_analysis/make_review_sheet.py                                # instant
python benchmark/qa_analysis/categorize_questions.py benchmark/raw/telecom-general.csv    # ~1 min, 21 batched LLM calls
```

All three take `--doc <name>` / `--limit N` for a quick trial; `verify_qa_csv.py --no-llm` runs the deterministic checks only.

## What is in `output/`

`output/` holds the LLM audit of the **raw, uncleaned** `benchmark/raw/telecom-general.csv` (Sept 2025). It is not meant to track the
cleaned benchmark: `benchmark/scripts/build_benchmark.py` reads these two files as inputs (verifier verdicts, evidence quotes, query types)
and the cleaned results live in `benchmark/questions/`, `benchmark/stats.csv` and `benchmark/changelog.csv`.

| file | used by the build for |
| --- | --- |
| `telecom-general_verified.csv` | verifier verdict, evidence quote and suggested page/clause per row |
| `telecom-general_categorized.csv` | query type (T1-T6) of each telecom-general question |

Review sheet, categorisation summary and the `.cache.json` files were removed as redundant; rerunning the scripts recreates them.
