# Data contract

A dossier folder:

```
<dossier>/
  sources/            filing PDF(s) (+ pages/ from probe, git-ignored)
  ledger.json         finkit.ledger.v1 — the only source of numbers
  ledger.additions.json  notes / breakdowns / series / market merged by `merge`
  workbook.md|json    generated leads (do not edit)
  analysis.draft.json generated scaffold (do not edit)
  analysis.json       finkit.analysis.v1 — your editorial layer
  output/             report.html, report.manifest.json, report.pdf, qa/ (screenshots, qa.json)
```

## ledger.json (finkit.ledger.v1)

| key | content |
|-----|---------|
| `entity` | name, short_name, ticker, exchange, sector, language (zh/en), standard (CAS/IFRS/USGAAP), currency |
| `document` | type (annual/interim/quarterly/prospectus), period_label, file, sha256, pages, audit, url, rounding |
| `periods` / `roles` | role → period label. Flow roles: `cur`, `prior`, `prior_fy`; stock roles: `bs_cur`, `bs_prior` |
| `facts` | `{key: {role: {value, page, label?}}}` — canonical keys from `finkit/taxonomy.py`; note facts use `note.<name>` |
| `breakdowns` | segment/product/region tables: rows with revenue/cost (cur & prior), page, `complete` flag (sums to total?) |
| `components` | sub-lines of a total (e.g. inventory by type) |
| `cfo_reconciliation` | indirect-method adjustments, signed as reported |
| `series` | multi-period points for trend/seasonality |
| `market` | price, price_date, price_source, shares, dividends per share (with page) |
| `unmapped_review` | statement rows not mapped to a canonical key + decision |

Rules: values stored in **base currency units** (元) after one unit conversion; signs as economic sign (costs positive in IS lines, CFO adjustments as reported); every value carries `page`. Never overwrite silently — `merge` refuses conflicts unless `--force` with a reason.

## analysis.json (finkit.analysis.v1)

`title, dek, meta, kpis[], thesis{claim, mechanism, evidence[], alternative, falsifier}, key_points[], workbook_review[], sections[{id, nav, kicker, title, summary, blocks[]}], scorecard, red_flags, valuation, watchlist[], notes_review[], limitations[]`

Block types: `exhibit` (`exhibit`, `title` as a question, `takeaway`, `read`, `boundary`, optional `params`, `required`), `prose`, `callout`.

## Macros (only way to put a number in prose)

| macro | meaning |
|-------|---------|
| `{{f:key}}` / `{{f:key@role}}` | fact, formatted amount |
| `{{m:metric}}` `.prior` `.change` | metric; change in pp for ratios |
| `{{d:key}}` / `{{g:key}}` | change / growth: stock bs_cur−bs_prior, flow cur−prior |
| `{{a:path}}` | structured analysis value (gp_decomp, segments…) |
| `{{r:a/b@role}}` | ratio of two facts |
| `{{v:name}}` | valuation output |
| `{{p:key}}` | page reference |
Filters: `|signed |abs |pct |x`. Unresolved macro = render failure.

## Missing data
- Not disclosed → metric "—", exhibit omitted (builder raises `ExhibitUnavailable`, reason logged), limitation sentence added.
- Partial breakdown → `complete:false`, check SKIPs with reason, chart caption says "partial".
- Never fill with estimates; assumptions only inside `valuation.scenarios`, labelled as such.
