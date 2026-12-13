# Analysis framework

Standard: what a top sell-side initiation, a buy-side IC memo and a Big-4 financial due-diligence QoE section would each insist on — compressed into one filing-driven report. Each module lists the **question**, the **computations** (all in `finkit/metrics.py` unless marked *manual*), the **default exhibit**, and **what counts as a finding**.

## 0. Frame the filing (before any ratio)

- Document type: annual / interim / quarterly / prospectus; audited or not; restated comparatives?
- Standard: CAS / IFRS / US GAAP → apply the adapter table below.
- Unit & currency (元/千元/万元/百万元; RMB/HKD/USD); fiscal year end; period length of `cur` vs `prior`.
- Business model in one sentence: what is sold, to whom, how cash comes in. Pick the sector profile (`finkit/taxonomy.py` → `sector`).

## 1. Profit formation — "where does each unit of revenue go?"
- Revenue → GP → operating profit → pre-tax → NI → NI to parent; margins at each step, YoY change (pp).
- YoY attribution of NI to parent by line item (`ni_bridge`), GP split into volume/scale vs margin effect (`gp_decomp`, exact closure).
- Exhibits: `profit_flow` (sankey; falls back to waterfall when flows aren't legal), `ni_bridge`, `gp_bridge`, `margins`.
- Finding = the line(s) that explain most of the change, and whether it is operating or non-operating.

## 2. Revenue & segment drivers
- Segment / product / region / customer-group revenue, growth, mix shift; segment gross margin where disclosed; share of GP.
- Volume × price × mix only if units are disclosed (*manual*, never invented).
- Exhibits: `segments`, `segment_mix`, `breakdown_bars`, `trend` (≥ 3 points).
- Finding = which business moved the consolidated numbers and whether it is repeatable.

## 3. Earnings quality
- Recurring share (扣非/归母, or adjusted vs reported), non-recurring composition, other income, investment & FV gains, FX, impairments, effective tax rate, NCI share shift, capitalised R&D (*notes*).
- Accruals ratio, CFO/NI, (NI − CFO) decomposition from the indirect-method reconciliation.
- Finding = how much of the profit change is "economic" vs accounting/one-off.

## 4. Cash-flow quality
- CFO, capex, FCF (CFO − capex), CFO/NI, sales cash/revenue, capex/D&A, CFI/CFF composition, dividends & buy-backs, cash roll-forward.
- Seasonality: interim ratios compared with the same period last year and the prior FY (`series`).
- Exhibits: `cfo_bridge`, `cash_bridge`, `quality`, `trend`.

## 5. Working capital
- DSO / DIO / DPO / CCC (average balances, days = period length), inventory composition & allowance coverage, AR ageing & credit-loss allowance, contract liabilities (advance receipts).
- Exhibits: `wc_changes` (period-start → period-end, red = absorbs cash), `ccc`.
- Finding = which balance absorbs/releases cash, and the competing explanations (deliberate stocking vs slow sell-through; growth vs collection deterioration).

## 6. Balance sheet, capital structure & solvency
- Asset & funding structure, interest-bearing debt, net cash, gearing, current/quick ratio, interest cover, goodwill/equity, restricted cash, cash yield (存贷双高 test).
- Exhibit: `balance_structure`.

## 7. Returns
- ROE (parent, annualised `*`), DuPont (margin × turnover × leverage), ROIC (NOPAT / invested capital), incremental ROIC when multi-period.
- Rendered in the scorecard DuPont strip.

## 8. Forensics / red flags (`metrics._red_flags`)
cash conversion · accruals · receivables vs sales · inventory build · recurring share · goodwill · cash authenticity · tax rate · NCI shift · capex vs D&A · impairment jump. Each flag shows value, threshold and a comment; **a flag is a place to look, not a verdict** — the comment must say what the notes showed.
Also check manually: audit opinion & KAMs, related-party transactions, policy/estimate changes, restatements, off-balance commitments, pledged shares, government-subsidy dependence, revenue recognition changes.

## 9. Valuation & scenarios
- Market data: price + date + source, shares, market cap, EV; P/E (TTM, recurring), P/B, EV/Sales, dividend yield, FCF yield.
- Three scenarios changing ≤ 3 explicit variables (revenue growth, net margin, multiple), probabilities summing to 1; `metrics.scenarios`. Always state "not investment advice", price date.

## 10. Thesis, watchlist, limitations
- **Core claim** (one sentence) → **mechanism** → **evidence** (macros, page refs) → **strongest alternative** → **falsifier**.
- 3–5 key points, each = bold conclusion + quantified support.
- Watchlist: next-disclosure items with numeric thresholds that discriminate between the thesis and its alternative.
- Limitations: what the filing does not disclose, what was not checked (peers, calls, audit), assumptions.

## Adapters

| Situation | Adjustments |
|-----------|-------------|
| CAS (A-share) | 归母/扣非 as headline; 资产减值/信用减值 below OP; 其他收益 & 投资收益 inside OP; CF supplementary schedule gives indirect reconciliation |
| IFRS | Profit attributable to owners; finance costs separate; IFRS 16 leases inflate debt & EBITDA — show both with/without lease liabilities; interest paid may sit in CFO or CFF (note it) |
| US GAAP | Non-GAAP reconciliation is management's — rebuild it; SBC as real cost; interest paid in CFO; check 10-K/10-Q segment note (ASC 280) |
| Interim / quarterly | Annualise only ratios flagged `*`; compare with same period last year; use TTM for valuation; seasonality exhibit via `series` |
| Prospectus | 3-year track record → `trend`; use-of-proceeds, related parties, customer concentration, pre-IPO dividends |
| Banks | Replace gross margin/WC modules with NIM, cost-income, NPL & provision coverage, CAR; sankey route = income composition |
| Insurers | Premium/CSM/investment yield, solvency ratio; IFRS 17 vs old-basis comparability warning |
| Real estate / project-based | Contract liabilities & inventory (land bank) as core; cash-collection rate; guarantees |
| Asset-heavy (utilities, shipping, telecom) | Capex/D&A, fuel/freight drivers, net debt/EBITDA, maintenance vs growth capex |

## Writing rules
- Chinese report: Chinese punctuation, "亿元" with two decimals by default, pp for ratio changes, "同比/较年初" explicit.
- Never "significantly" without a number. Never causal claims the filing can't support — use "consistent with", and put the competing reading in "反证与边界".
- Prefer one sharp chart + one paragraph over three soft ones. Every section must change the reader's mind about something or be cut.
