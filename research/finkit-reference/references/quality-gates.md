# Quality gates

## A. Automated (must all pass — `finreport.py build`)
| gate | source | blocks delivery when |
|------|--------|----------------------|
| Tie-outs | `checks.py` | any FAIL (BS identity, IS cascade, CF sections & cash roll-forward, breakdown closure, CFO reconciliation, provenance, core coverage, scale sanity) |
| Macros | `render.py` | any unresolved `{{…}}` or hand-typed number in prose |
| Required exhibits | `render.py` | an exhibit marked `required` cannot be built |
| Browser layout | `qa.py` @1440/1024/768/390 | horizontal overflow, text overlap, clipped text, chart text < 11px |
| PDF | `qa.py` | PDF not produced |

## B. Pre-delivery checklist (agent ticks each; any ✗ = fix before delivery)
**Numbers**
- [ ] Spot-check 5 random figures in the HTML against the PDF page cited.
- [ ] Units/currency/period labels consistent across masthead, charts, tables.
- [ ] Interim annualisation marked `*`; TTM built correctly; price date stated.
**Analysis**
- [ ] Title is a tension answered by the report; dek gives the answer with numbers.
- [ ] Thesis has mechanism, evidence, strongest alternative, falsifier.
- [ ] Every workbook lead has a decision; every red flag has a notes-based comment.
- [ ] Each chapter opens with a claim and contains at least one quantified finding.
- [ ] Adapter for standard/industry/doc type applied (references/analysis-framework.md).
- [ ] Watchlist thresholds discriminate thesis vs alternative.
- [ ] Limitations list what's undisclosed / unchecked / assumed.
**Visual**
- [ ] Looked at `qa/page_1440.png` and `qa/page_390.png` myself: no awkward wraps, empty chart areas, mis-coloured changes, orphan headings.
- [ ] Every figure title is a question, takeaway is one sentence with numbers.
- [ ] PDF page breaks don't split a figure from its caption.

## C. Scoring rubric (100; ship ≥ 90, none of the starred items < full)
| dimension | pts |
|-----------|-----|
| *Accuracy & traceability (tie-outs, spot-checks, page refs) | 25 |
| Insight (non-obvious, quantified, causal chain, alternative considered) | 25 |
| Coverage of framework modules relevant to the company | 15 |
| *Visual quality & chart-question fit | 15 |
| Writing (clarity, density, no filler) | 10 |
| Honesty (limitations, assumptions, no advice) | 10 |

Record the score and any deductions at the bottom of `workbook.md` for the run.
