# Design system

Editorial, calm, data-dense — closer to FT/Economist long-reads than to a BI dashboard. Implemented in `templates/report.css` (page) and `scripts/finkit/charts.py` (SVG). Change tokens there, never inline.

## Tokens
| token | value | use |
|-------|-------|-----|
| paper | `#FFFEFB` (figure) / `#F6F5F0` (page) | backgrounds |
| ink / ink2 / ink3 / total | `#14313A` / `#4E6A70` / `#8A9EA2` / `#23404A` | text hierarchy; `total` = current-period bars & totals; `rev` `#93A5AD` = revenue flows |
| rule | `#E4E1D8` | hairlines, grid |
| good (green) | `#1E8A6C` (`profit`) | favourable change, cash released, retained profit |
| bad (red) | `#CF6A64` (`cost`) | unfavourable change, cash absorbed, costs |
| accent (ochre) | `#B4532A` (`accent`) | kickers, section labels, current price line |
| other (amber) | `#C38B35` (`gain`) | other income / non-operating inflows |
| prior | `#C9D2D5` (`prior`) | comparative period |
Colour encodes **meaning (good/bad/current/prior)**, never decoration. Max 4 hues per chart.

Type: serif display (Noto Serif SC / Source Serif) for titles, KPI numbers, section heads; sans (Noto Sans SC / Inter) for body and charts; tabular numerals for all figures. Min 11px in charts at mobile width (QA enforces).

## Layout
- Reading column 760px, figure column up to 900px, page max 1180px; 8px spacing grid.
- Order: masthead (kicker · title · dek · KPI strip · source line) → sticky TOC → thesis card + key points → numbered chapters → scorecard (DuPont strip + metric table) → red-flag cards → valuation → watchlist → notes review → limitations → appendix (all figure data tables + page refs).
- Each figure card: "图 NN" label · question title · takeaway · chart (3 responsive variants: desk 860 / tab 680 / mob 360) · 读图 + 反证与边界 · source line (pages, unit, basis) · export SVG · collapsible data table.
- Print/PDF: A4, figures scaled 0.84, data tables hidden (in appendix), no orphaned kickers.

## Chart selection
| question | chart (builder) |
|----------|-----------------|
| How does revenue turn into profit? | sankey (`profit_flow`) |
| What explains the change between two totals? | waterfall (`ni_bridge`, `gp_bridge`, `cfo_bridge`, `cash_bridge`) |
| Did ratios improve? | dumbbell prior→current (`margins`) |
| Which parts grew? | paired horizontal bars + YoY column (`growth`, `breakdown_bars`) |
| Where is the profit made? | revenue bar + margin bar with prior tick (`segments`), mix (`segment_mix`) |
| Which balances absorbed cash? | diverging bars, red absorbs/green releases (`wc_changes`) |
| How long is the cash cycle? | DSO+DIO−DPO waterfall (`ccc`) |
| What funds the assets? | two stacked columns (`balance_structure`) |
| How does it move over time / seasonality? | columns or line ≥ 3 points (`trend`) |
| Valuation range | scenario bars vs current-price line (football field) |
Forbidden: pie/donut (use bars), 3D, dual y-axes, truncated value axes on bars, rainbow categories, legends when direct labels fit.

## Chart rules (enforced in charts.py + QA)
Direct labels with units; sorted by value unless a natural order exists; zero baseline; signed change labels coloured by meaning; long labels wrap (≤ 2 lines) never truncate; no text overlap / clipping / horizontal overflow at 1440, 1024, 768, 390 px.

## Adding a chart type
Add a pure function in `charts.py` returning SVG for a width, a builder in `exhibits.py` returning `{kind, draw, table, table_head, pages, unit, basis}`, register in `BUILDERS`, then run `build` on the example and inspect the screenshots.
