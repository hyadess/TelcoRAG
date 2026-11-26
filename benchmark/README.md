# TelcoRAG QA benchmark

800 question–answer pairs over the 25 BTRC regulatory documents in `knowledge_base/documents/`.
These come from every question sheet in the project, cleaned and merged.
See [REPORT.md](REPORT.md) for what was found and changed.

## Files

| file | what it is |
| --- | --- |
| [questions/all_questions.csv](questions/all_questions.csv) | master file: all 800 questions |
| [questions/T1_single_fact.csv](questions/T1_single_fact.csv) | T1: answer is one value or short phrase |
| [questions/T2_enumerative.csv](questions/T2_enumerative.csv) | T2: answer is a complete list |
| [questions/T3_numeric_tariff.csv](questions/T3_numeric_tariff.csv) | T3: fee, rate, threshold or calculation |
| [questions/T4_procedural_conditional.csv](questions/T4_procedural_conditional.csv) | T4: process, or obligation with conditions/exceptions |
| [questions/T5_cross_document.csv](questions/T5_cross_document.csv) | T5: needs two or more documents |
| [questions/T6_unanswerable.csv](questions/T6_unanswerable.csv) | T6: the corpus does not answer it |
| [claude_failures.csv](claude_failures.csv) | copies of the questions Claude got wrong or partially wrong |
| [stats.csv](stats.csv) | counts per document × query type (the only stats file; each question counted once) |
| [stats_by_source.csv](stats_by_source.csv) | counts per original sheet × query type |
| [changelog.csv](changelog.csv) | every field changed during cleaning |
| [scripts/build_benchmark.py](scripts/build_benchmark.py) | rebuilds all CSVs above from `raw/` |
| [scripts/curation.py](scripts/curation.py) | hand-checked edits, each with its reason |
| [raw/](raw/) | original sheets, never modified |
| [qa_analysis/](qa_analysis/) | LLM verifier / categoriser scripts; `output/` is their audit of the raw telecom-general sheet, read by the build (not a second set of stats) |

`data/` still holds the pipeline's runtime files (`good_queries.csv`, `reference_answers_template.csv`, `runs/`), because `system/config/settings.py` and the apps read them there.

## What the columns mean

### Question files: [all_questions.csv](questions/all_questions.csv) and the six `T*` files

All seven files have the same columns.

| column | meaning |
| --- | --- |
| `id` | Stable id. `TG-<line>` = telecom-general.csv, `RSS-<row>` = RFC/Satellite/Submarine sheet, `IBC-<row>` = ICT/BPO/CMS sheet, `X-NN` = cross-document |
| `query_type` | T1–T6 (see the file table above) |
| `query_type_name` | the type written out, e.g. "Numeric / tariff" |
| `source_documents` | knowledge_base folder name(s); several are separated by `; ` |
| `question` | the question, naming its document so it stands alone |
| `answer` | reference answer |
| `page` | printed page number(s) of the evidence; "physical pN" where the page has no printed number (e.g. amendment letters) |
| `clause` | clause / section / appendix where the evidence is |
| `topic` | subject area from the source sheet (e.g. "Fees", "Eligibility") |
| `reasoning_type` | for cross-document items: the kind of reasoning needed (comparison, computation, supersession, …) |
| `pitfall` | for cross-document items: the likely way a model or retriever goes wrong |
| `later_instrument_note` | the answer is right for its own document, but a later circular/notification in the corpus changes the figure |
| `needs_verification` | **empty = settled.** Otherwise, what a person still has to check |
| `claude_result` | empty = not tested; otherwise `Correct`, `Partially wrong` or `Wrong` |
| `prior_verification` | the earlier check on this row (LLM verifier verdict, reviewer verdict or pitfall check) |
| `origin_file` | sheet in `raw/` the row came from |
| `origin_row` | row / line number in that sheet |
| `legacy_id` | old id from the source sheet (e.g. `X05`, `XD-03 / IBC-80`, `RSS-X02`) |
| `original_question` | the question before the document name was added (empty if unchanged) |
| `changes` | short list of fields changed and how, e.g. `answer:manual; page:auto`. Details in [changelog.csv](changelog.csv) |

### [claude_failures.csv](claude_failures.csv)

| column | meaning |
| --- | --- |
| `id`, `legacy_id` | same as in the question files |
| `query_type`, `source_documents`, `question` | same as in the question files |
| `reference_answer` | the correct answer (the benchmark `answer`) |
| `claude_result` | `Wrong` or `Partially wrong` |
| `claude_answer` | what Claude answered, as recorded by the team |
| `how_it_failed` | the team's note on what Claude got wrong or missed |
| `pitfall` | the trap the question was designed around |

### [stats.csv](stats.csv)

One row per corpus document, plus `MULTI-DOCUMENT` and `TOTAL`.

| column | meaning |
| --- | --- |
| `document` | knowledge_base folder name. `MULTI-DOCUMENT` = questions that cite more than one document; `TOTAL` = all 800 |
| `T1` … `T6` | number of questions of that type. Document rows count single-document questions only |
| `total` | sum of `T1`–`T6` for that row |
| `needs_verification` | how many of those questions still have an open check |
| `claude_tested` | how many have a Claude result |
| `claude_failed` | how many Claude got `Wrong` or `Partially wrong` |
| `in_multi_doc_questions` | how many multi-document questions cite this document (blank on the `MULTI-DOCUMENT`/`TOTAL` rows). A document with `total` 0 but a value here is covered only through cross-document questions |

### [stats_by_source.csv](stats_by_source.csv)

| column | meaning |
| --- | --- |
| `source` | original sheet in `raw/` (or `raw/unfiltered_data/`) |
| `T1` … `T6` | number of questions of that type that came from the sheet |
| `total` | all questions from the sheet after cleaning (duplicates and empty rows removed) |

### [changelog.csv](changelog.csv)

One row per field changed.

| column | meaning |
| --- | --- |
| `id` | question id |
| `field` | which column changed (`answer`, `page`, `clause`, `question`, …) |
| `old_value`, `new_value` | before and after |
| `change_type` | `auto` = formatting (Excel-mangled pages, page format, document names) · `corrections-sheet` = from `raw/telecom-general_corrections.csv` · `verifier-confirmed` = LLM verifier's citation, confirmed by finding its quote on the page · `manual` = checked by hand against the source (in `curation.py`) · `scope` = document name added to the question |
| `reason` | why, usually with the evidence location |

## Tracking work

- **What's still open:** filter `needs_verification` to non-empty values in [all_questions.csv](questions/all_questions.csv). When a row is settled, edit [scripts/curation.py](scripts/curation.py) and rebuild.
- **Claude failures:** [claude_failures.csv](claude_failures.csv). Record new tests in the source sheet's Claude column, or add `claude_result` through `curation.py`.
- **Coverage:** [stats.csv](stats.csv).

## Rebuild

```bash
python benchmark/scripts/build_benchmark.py
```

Change data through `raw/` (new rows) or `scripts/curation.py` (fixes), never by editing the output CSVs: a rebuild overwrites them.
To re-audit `telecom-general.csv` with the LLM verifier, see [qa_analysis/README.md](qa_analysis/README.md).
