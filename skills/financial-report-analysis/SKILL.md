---
name: financial-report-analysis
description: Turn one company financial report (annual / interim / quarterly / prospectus; CAS, IFRS or US GAAP; Chinese or English PDF) into a top-tier, source-traceable research report — three-statement tie-outs, earnings & cash quality, working capital, capital structure, ROE/ROIC, segments, forensic red flags, valuation scenarios — rendered as an editorial HTML + PDF with a fixed design system and machine QA. Use whenever the user hands over a new filing and wants it analysed.
---

# Financial Report Analysis (v11)

One filing in → one dossier folder → `report.html` + `report.pdf` that pass every gate.
The pipeline is deterministic: **numbers come only from the ledger, prose only references numbers through macros, charts only come from builders, nothing ships without QA PASS.**

```
filing.pdf ─probe→ pages/ ─draft→ ledger.json ─check→ tie-outs ─metrics→ ratios/flags
          └ notes/market ─merge┘                     └ workbook → leads + analysis.draft.json
analysis.json (your thesis, prose with {{macros}}) ─render→ report.html ─qa→ screenshots + report.pdf
```

CLI: `python scripts/finreport.py <cmd>` (run `-h` on any subcommand). `build <dossier>` runs check → workbook → render → qa in one go.

## Workflow (do not skip or reorder)

| # | Step | Command | Exit criterion |
|---|------|---------|----------------|
| 1 | Intake | `probe <pdf> <dossier>` | doc type, standard, language, unit, currency and statement pages identified; record in `ledger.entity/document` |
| 2 | Extract | `rows` / `draft` → hand-review into `ledger.json` | every fact has `page`; current + comparative periods for IS/BS/CF; unit normalised once |
| 3 | Notes & market | `merge` (`ledger.additions.json`) | segment/product breakdowns, CFO reconciliation (indirect method), inventory/AR/impairment/non-recurring notes, share count, price + date |
| 4 | Tie-out | `check <dossier>` | **zero FAIL**. A FAIL is an extraction error until proven otherwise — fix the ledger, never the check |
| 5 | Metrics & leads | `metrics`, `workbook` | read `workbook.md`; every lead gets a decision (thesis / support / appendix / reject + reason) in `analysis.workbook_review` |
| 6 | Thesis & writing | edit `analysis.json` | follows `references/analysis-framework.md`; all numbers via macros; one falsifiable core claim |
| 7 | Render & QA | `build <dossier>` | `QA PASS`, unresolved macros = 0; then open the 1440 and 390 screenshots yourself and fix anything ugly |
| 8 | Self-review | `references/quality-gates.md` | every item ticked, score ≥ 90; limitations written honestly |

## Non-negotiables

1. **Traceability** – every disclosed number in the report resolves to a ledger fact with a source page; derived numbers are computed by `metrics.py`, never typed. Hand-typed digits in prose are a defect (QA flags them).
2. **Tie-outs before thinking** – A = L + E, IS cascade, CF sections, cash roll-forward, breakdowns sum to totals, CFO reconciliation closes. SKIP needs a written reason.
3. **Period discipline** – flows compare `cur` vs `prior` (same-length period); stocks compare `bs_cur` vs `bs_prior` (period-start). Interim ratios that need annualising are marked `*` and say so. TTM = cur + prior_fy − prior.
4. **Question-led** – the title is a tension the data resolves; each section opens with a claim; each figure has a question title, a one-sentence takeaway, a "how to read" note and a "counter-evidence / boundary" note.
5. **Falsifiable** – the thesis states mechanism, evidence, the strongest alternative explanation, and the observation that would prove it wrong; the watchlist turns those into thresholds for the next disclosure.
6. **Design system is fixed** – colours, type, chart grammar and layout come from `templates/report.css` + `finkit/charts.py`. Do not hand-write SVG or inline styles; add a builder if a new chart type is genuinely needed (see `references/design-system.md`).
7. **No silent gaps** – missing data is shown as "—" with the reason in limitations; never impute, never borrow another company's number, never present an analyst assumption as disclosure.

## References (load only what the step needs)

- `references/analysis-framework.md` – what to analyse, module by module; industry & standard adapters; how to build the thesis.
- `references/data-contract.md` – ledger / analysis JSON schema, roles, macros, missing-data rules.
- `references/design-system.md` – palette, type, layout grid, chart-selection rules, exhibit catalogue.
- `references/quality-gates.md` – automated gates + the pre-delivery checklist and scoring rubric.
- `examples/hikvision-2026H1/` – complete worked dossier (CAS interim, Chinese). Copy its shape for a new company.

## Legacy

`skills/ashare-financial-storytelling/` (v7–v10.8) remains for its live-site publishing pipeline and historical receipts. New analyses should start here; `finreport.py import-ashare` converts a legacy `source-ledger.json` into this ledger format.
