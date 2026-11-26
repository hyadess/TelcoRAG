# Benchmark cleaning report — 27 Nov 2026

## 1. What went in, what came out

| source sheet | rows | result |
| --- | ---: | --- |
| `telecom-general.csv` (10 docs) | 518 | 518 questions (`TG-*`) |
| `cross_document_questions.csv` | 22 | 22 cross-document (`X-01`–`X-22`) |
| `RFC,Satellite&submarine - General ques.csv` | 159 | 159 questions (`RSS-*`) |
| `RFC,Satellite&submarine - Cross.csv` | 15 | 12 cross-document (`X-23`–`X-34`); X13–X15 were empty rows |
| `TelecomRAG - GenralQuestion.csv` (ICT/BPO/CMS) | 89 | 77 questions (`IBC-*`); rows 78–89 are the same 12 questions as the cross sheet |
| `TelecomRAG - cross_document_sheet.csv` | 12 | 12 cross-document (`X-35`–`X-46`), merged with rows 78–89 above |
| **total** | 815 | **800 unique questions** |

By type: T1 366 · T2 98 · T3 124 · T4 140 · T5 47 · T6 25.

The ID schemes collided across sheets (`X01` existed in two of them). All items now have unique ids, and the old ids are kept in `legacy_id`.

## 2. Checks and fixes

Every change is in `changelog.csv` (1,060 field changes), with its reason.

**Checked against the source text, row by row (76 questions, `manual`).** I checked all 50 rows that the LLM verifier marked Wrong, Not found or Partially correct against the page markdown, plus 26 others.
- **About half of the verifier's error flags were false alarms.** The verifier only saw the cited page ±2 pages, so it missed amendment letters at the end of PDFs and licence text in the appendices. These answers are correct and were kept; only the citations were fixed:
  - TG-449 (90-day discontinuation notice)
  - TG-15 (ICX 15-year term, licence 2.02)
  - TG-21 (SMS/VMS service)
  - TG-477 (4th BWA licence for BTCL)
  - TG-511 / TG-512 (Tk 25 crore floor price, Tk 2.5 crore bid increment)
  - TG-36, TG-37, TG-40, TG-502, TG-504, TG-505, TG-510, …
- **Real answer errors fixed (28 answers):**
  - TG-29: wrong effective date (04-01-2018 → 01-01-2018)
  - TG-52: said "not specified" when 10.01 bars foreign entities
  - TG-496: claims not in the year-1 rollout clause
  - TG-461, TG-474, TG-497, TG-22, TG-4: unsupported glosses or missing qualifiers
  - TG-153, TG-247, TG-469: evasive "Not specified…" preambles
  - nine answers that left out conditions (TG-283, 287, 124, 362, 368, 374, 299, 337, 155)
  - the 3 answer fixes from the existing corrections sheet (TG-14, 218, 223)
- **Citation drift in 4G/LTE rows ~440–466:** each row carried its neighbour's clause.

**LLM-verifier citation suggestions (128 questions, `verifier-confirmed`).** I applied a suggestion only when the verifier's evidence quote was actually found on the suggested page *and* the clause number appears there. The 13 that failed the automatic test (mostly clause labels without numbers, such as "Form A") were checked by hand and fixed in `curation.py`.

**Formatting (209 questions, `auto`).**
- 17 page ranges that Excel had turned into dates (`10-Sep` → `9-10`). All 17 were in the corrections sheet; a scan of all rows found no others.
- `Page 8` / `p10` → `8` / `10`.
- Document names matched to `knowledge_base` folders (`ICX ` → `ICX`, `Infra_sharing` → `infra_sharing`, `BPO.pdf` → `BPO`).

**Standalone questions (481, `scope`).** These questions did not say which document they were about (e.g. "What is the Annual License Fee?"). In a 25-document corpus that has several right answers, so each was prefixed with its document ("Under the ICX licensing guidelines, …"). The original wording is kept in `original_question`.

**Corpus-level checks.** BTRC's Fee Circular of 07-11-2021 and the RFC notification of 28-11-2024 override figures in several guidelines.
- **"Unanswerable" items that the corpus does answer:**
  - IBC-50 (BPO renewal fee → Tk 15,000, circular item 9b): T6 → T5
  - RSS-54 (VAT on Submarine Cable fees → 15%, circular item 15): T6 → T5
  - TG-52: T6 → T1
- **9 answers got a `later_instrument_note`:**
  - ISP late fee 15% → 12.5% (circular item 8)
  - BPO fee Tk 5,000 → Tk 15,000
  - Satellite TT&C charge Tk 2,000/kHz → Tk 4,000/kHz (RFC 2024)
  - VSAT, where the 2022 guideline postdates the circular
  - …
- **Reviewer suggestions in the cross sheet's "Pitfall Check" column, applied:**
  - X-37: the pitfall wording was inverted
  - X-39: added 5.5% revenue share + 1% SOF
  - X-42: tightened the BPO 3.5 wording
  - X-44: clause 25.07.01-.02
- No duplicate questions remain within a document.

## 3. Still open (`needs_verification`, 3 rows)

| id | what to check |
| --- | --- |
| TG-26 | ICX clause 4.02 is garbled by OCR; check the disqualification list in the PDF |
| TG-42 | "Financial = 21 of 100 marks" is not in the OCR'd Appendix-1 table; check the PDF |
| RSS-156 | Does the Fee Circular's 15% VAT (item 15) apply to RFC radio charges? If yes, convert to T5 |

## 4. Claude failures (`claude_failures.csv`)

15 cross-document questions were tested on Claude. 8 failed (5 Wrong, 3 Partially wrong) and 7 were correct:

| id (legacy) | result | failure |
| --- | --- | --- |
| X-28 (RSS-X06) | Partially wrong | misread the scanned "IGW" as ICX |
| X-29 (RSS-X07) | Partially wrong | missed the frequency-cancellation route and the court-interim-order exception |
| X-30 (RSS-X08) | Wrong | never found the RFC satellite-TV charge table |
| X-31 (RSS-X09) | Wrong | missed the RFC ground-segment charges |
| X-33 (RSS-X11) | Wrong | cited the Act and news reports instead of SC 4.13 / Satellite 26.01–26.03 |
| X-35 (XD-01) | Wrong | CDR retention "3 months" (the source says 6) |
| X-36 (XD-02) | Partially wrong | gave only the BPO 10% cap, missed CMS 1%, invented a first-year exemption |
| X-41 (XD-07) | Wrong | "85% foreign cap" contradicts CMS 7.02 (100% FDI) |

All failures are multi-document questions. None of the 753 single-document questions has a Claude result yet.

## 5. Gaps that remain

- **Coverage:**
  - TVAS has no questions at all.
  - IGW, IPTSP, ITC, MNPS, NFAP, Telecom_policy, IIG_operator and Fee appear only inside cross-document items (`stats.csv`, `in_multi_doc_questions`).
  - 4G_cellular (89) and VTS (57) are over-represented.
- **Type balance:** T1 is 46% of the set; T5 (6%) and T6 (3%) are thin.
- **Not re-checked by me, row by row:**
  - the 471 telecom-general rows the LLM verifier marked SUPPORTED;
  - the RFC/Satellite/Submarine and ICT/BPO/CMS rows that reviewers marked Correct/Verified (I checked these only against the corpus and spot-checked key figures);
  - the 22 original cross-document items (key figures spot-checked: CMS Tk 10 crore, IGW 51.75%, IIG PoPs, ICX amendments).
- **Query types:**
  - telecom-general types come from the LLM categoriser.
  - The ICT/BPO/CMS sheet had no per-row types. I assigned them by hand, and the per-document counts match the team's summary sheet exactly.
- `qa_analysis/` moved under `benchmark/`. Its scripts' paths were updated and their imports tested, but the scripts were not re-run.
- Removed as redundant (all regenerable): `qa_analysis/output/telecom-general_review.csv` (derived from `_verified.csv`), `telecom-general_categorized_summary.csv` and the two team summary sheets in `raw/unfiltered_data/` (stale stats, superseded by `stats.csv`), and the two `.cache.json` files.
