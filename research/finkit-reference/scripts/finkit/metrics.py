"""Deterministic metric engine.

Every metric is computed from ledger facts with Decimal arithmetic and carries
its formula, inputs and - when it cannot be computed - an explicit reason.
Nothing here guesses: a missing input yields ``value=None`` + ``na``.

Definitions are documented in references/03-metrics-dictionary.md; keep the
two in sync (tests/test_metrics.py checks that every id is documented).
"""
from __future__ import annotations

from decimal import Decimal

from . import taxonomy
from .ledger import Ledger, D

ZERO = Decimal(0)
YEAR_DAYS = Decimal(365)


def div(a, b):
    if a is None or b is None or b == 0:
        return None
    return Decimal(a) / Decimal(b)


def sub(a, b):
    return None if a is None or b is None else a - b


def add(*xs):
    xs = [x for x in xs if x is not None]
    return sum(xs, ZERO) if xs else None


def growth(cur, prior):
    """YoY growth; undefined when the base is zero or negative (never fake it)."""
    if cur is None or prior is None or prior <= 0:
        return None
    return cur / prior - 1


class Metrics:
    def __init__(self, ld: Ledger):
        self.ld = ld
        self.m: dict[str, dict] = {}
        self.a: dict[str, object] = {}  # structured analyses
        self.months = Decimal(ld.months("cur"))
        self.ann = Decimal(12) / self.months
        self.days = self.months * YEAR_DAYS / 12
        self._compute()

    # ------------------------------------------------------------- helpers
    def g(self, key, role="cur"):
        v = self.ld.get(key, role)
        if v is None and key == "gross_profit":
            r, c = self.ld.get("revenue", role), self.ld.get("cogs", role)
            return sub(r, c)
        if v is None and key == "da":
            return self._da(role)
        return v

    def avg(self, key):
        a, b = self.g(key, "bs_cur"), self.g(key, "bs_prior")
        if a is None:
            return None
        return a if b is None else (a + b) / 2

    def avg_sum(self, keys):
        vals = [self.avg(k) for k in keys]
        vals = [v for v in vals if v is not None]
        return sum(vals, ZERO) if vals else None

    def bal_sum(self, keys, role):
        vals = [self.g(k, role) for k in keys]
        vals = [v for v in vals if v is not None]
        return sum(vals, ZERO) if vals else None

    def put(self, mid, group, zh, en, unit, value, formula, inputs=(), na=None, prior=None,
            annualized=False, higher_is="better"):
        rec = {"id": mid, "group": group, "zh": zh, "en": en, "unit": unit,
               "value": value, "formula": formula, "inputs": list(inputs),
               "annualized": annualized, "higher_is": higher_is}
        if prior is not None:
            rec["prior"] = prior
            if value is not None:
                rec["change"] = value - prior
        if value is None:
            rec["na"] = na or "missing input"
        self.m[mid] = rec
        return rec

    def _da(self, role):
        if self.ld.get("da", role) is not None:
            return self.ld.get("da", role)
        parts = [self.ld.get(k, role) for k in ("depreciation", "amortization")]
        parts = [p for p in parts if p is not None]
        return sum(parts, ZERO) if parts else None

    def ttm(self, key):
        """Trailing twelve months for duration keys: cur + prior FY − prior."""
        if self.months == 12:
            return self.g(key, "cur")
        if "prior_fy" not in self.ld.roles:
            return None
        c, fy, p = self.g(key, "cur"), self.g(key, "prior_fy"), self.g(key, "prior")
        if None in (c, fy, p):
            return None
        return c + fy - p

    # ------------------------------------------------------------- compute
    def _compute(self):
        g = self.g
        # ---- growth
        for key, zh, en in [("revenue", "营业收入同比", "Revenue growth"),
                            ("gross_profit", "毛利同比", "Gross profit growth"),
                            ("operating_profit", "营业利润同比", "Operating profit growth"),
                            ("net_income", "净利润同比", "Net profit growth"),
                            ("ni_parent", "归母净利润同比", "Attributable profit growth"),
                            ("ni_recurring_parent", "扣非归母同比", "Recurring profit growth"),
                            ("cfo", "经营现金流同比", "Operating cash flow growth"),
                            ("rnd_expense", "研发费用同比", "R&D growth")]:
            c, p = g(key), g(key, "prior")
            na = None
            if p is not None and p <= 0:
                na = "comparative base ≤ 0: growth rate undefined (use absolute change)"
            self.put(f"{key}_yoy", "growth", zh, en, "pct", growth(c, p),
                     f"{key}[cur] / {key}[prior] − 1", [(key, "cur", c), (key, "prior", p)], na=na)
            self.put(f"{key}_delta", "growth", zh.replace("同比", "同比变动额"), en + " (abs.)", "ccy",
                     sub(c, p), f"{key}[cur] − {key}[prior]", [(key, "cur", c), (key, "prior", p)])

        # ---- margins & expense ratios (both periods)
        rev, rev_p = g("revenue"), g("revenue", "prior")
        for key, zh, en, hib in [("gross_profit", "毛利率", "Gross margin", "better"),
                                 ("operating_profit", "营业利润率", "Operating margin", "better"),
                                 ("net_income", "净利率", "Net margin", "better"),
                                 ("ni_parent", "归母净利率", "Attributable net margin", "better"),
                                 ("ni_recurring_parent", "扣非净利率", "Recurring net margin", "better"),
                                 ("selling_expense", "销售费用率", "Selling expense ratio", "lower"),
                                 ("admin_expense", "管理费用率", "Admin expense ratio", "lower"),
                                 ("sga_expense", "销售及管理费用率", "SG&A ratio", "lower"),
                                 ("rnd_expense", "研发费用率", "R&D intensity", "neutral"),
                                 ("finance_cost", "财务费用率", "Finance cost ratio", "lower"),
                                 ("cogs", "营业成本率", "Cost ratio", "lower")]:
            mid = {"gross_profit": "gross_margin", "operating_profit": "operating_margin",
                   "net_income": "net_margin", "ni_parent": "parent_margin",
                   "ni_recurring_parent": "recurring_margin"}.get(key, key.replace("_expense", "") + "_ratio")
            if key == "cogs":
                mid = "cost_ratio"
            if key == "finance_cost":
                mid = "finance_ratio"
            c, p = div(g(key), rev), div(g(key, "prior"), rev_p)
            self.put(mid, "margin", zh, en, "pct", c, f"{key} / revenue",
                     [(key, "cur", g(key)), ("revenue", "cur", rev)], prior=p, higher_is=hib)
        opex_keys = ["selling_expense", "admin_expense", "sga_expense", "rnd_expense", "finance_cost"]
        ox, oxp = add(*[g(k) for k in opex_keys]), add(*[g(k, "prior") for k in opex_keys])
        self.put("opex_ratio", "margin", "期间费用率", "Opex ratio", "pct", div(ox, rev),
                 "(selling+admin+R&D+finance) / revenue", prior=div(oxp, rev_p), higher_is="lower")

        # ---- earnings quality
        nip, nirp = g("ni_parent"), g("ni_recurring_parent")
        self.put("recurring_share", "quality", "扣非占归母", "Recurring share of profit", "pct",
                 div(nirp, nip) if nip and nip > 0 else None, "ni_recurring_parent / ni_parent",
                 [("ni_recurring_parent", "cur", nirp), ("ni_parent", "cur", nip)],
                 prior=div(g("ni_recurring_parent", "prior"), g("ni_parent", "prior")),
                 na=None if nip and nip > 0 else "attributable profit ≤ 0")
        nonop = add(g("investment_income"), g("fair_value_gain"), g("other_income"),
                    g("asset_disposal_gain"), sub(g("nonop_income"), g("nonop_expense")))
        pt = g("pretax_income")
        self.put("non_core_share", "quality", "非核心损益占利润总额", "Non-core items / pre-tax profit", "pct",
                 div(nonop, pt) if pt and pt > 0 else None,
                 "(investment + fair value + other income + disposal + net non-operating) / pre-tax",
                 [("pretax_income", "cur", pt)], higher_is="lower")
        self.put("tax_rate", "quality", "实际税率", "Effective tax rate", "pct",
                 div(g("income_tax"), pt) if pt and pt > 0 else None, "income_tax / pretax_income",
                 prior=div(g("income_tax", "prior"), g("pretax_income", "prior")), higher_is="neutral")
        self.put("minority_share", "quality", "少数股东损益占净利润", "NCI share of net profit", "pct",
                 div(g("ni_minority"), g("net_income")), "ni_minority / net_income",
                 prior=div(g("ni_minority", "prior"), g("net_income", "prior")), higher_is="lower")
        imp = add(g("credit_impairment"), g("asset_impairment"))
        imp_p = add(g("credit_impairment", "prior"), g("asset_impairment", "prior"))
        self.put("impairment_ratio", "quality", "减值损失占收入", "Impairment / revenue", "pct",
                 div(-imp, rev) if imp is not None else None, "−(credit + asset impairment) / revenue",
                 prior=div(-imp_p, rev_p) if imp_p is not None else None, higher_is="lower")

        # ---- cash quality
        ni, cfo = g("net_income"), g("cfo")
        ni_p, cfo_p = g("net_income", "prior"), g("cfo", "prior")
        self.put("cfo_to_ni", "cash", "经营现金/净利润", "CFO / net profit", "x",
                 div(cfo, ni) if ni and ni > 0 else None, "cfo / net_income",
                 [("cfo", "cur", cfo), ("net_income", "cur", ni)],
                 prior=div(cfo_p, ni_p) if ni_p and ni_p > 0 else None,
                 na=None if ni and ni > 0 else "net profit ≤ 0: ratio not meaningful")
        self.put("ni_cfo_gap", "cash", "净利润−经营现金", "Net profit − CFO", "ccy", sub(ni, cfo), "net_income − cfo",
                 prior=sub(ni_p, cfo_p), higher_is="lower")
        capex, capex_p = g("capex"), g("capex", "prior")
        fcf, fcf_p = sub(cfo, capex), sub(cfo_p, capex_p)
        self.put("fcf", "cash", "自由现金流（CFO−资本开支）", "Free cash flow (CFO − capex)", "ccy", fcf,
                 "cfo − capex", [("cfo", "cur", cfo), ("capex", "cur", capex)], prior=fcf_p)
        self.put("fcf_to_ni", "cash", "自由现金流/净利润", "FCF / net profit", "x",
                 div(fcf, ni) if ni and ni > 0 else None, "fcf / net_income")
        self.put("cash_sales_ratio", "cash", "销售收现/营业收入", "Cash collected / revenue", "x",
                 div(g("cash_from_sales"), rev), "cash_from_sales / revenue",
                 prior=div(g("cash_from_sales", "prior"), rev_p))
        da, da_p = self._da("cur"), self._da("prior")
        self.put("capex_to_da", "cash", "资本开支/折旧摊销", "Capex / D&A", "x", div(capex, da),
                 "capex / D&A", prior=div(capex_p, da_p), higher_is="neutral")
        self.put("capex_intensity", "cash", "资本开支/收入", "Capex / revenue", "pct", div(capex, rev),
                 "capex / revenue", prior=div(capex_p, rev_p), higher_is="neutral")
        ta_avg = self.avg("total_assets")
        acc = sub(ni, cfo)
        self.put("accruals_ratio", "cash", "应计比率（年化）", "Accruals ratio (annualised)", "pct",
                 div(acc * self.ann, ta_avg) if acc is not None else None,
                 "(net_income − cfo) × 12/months / avg total assets", annualized=self.ann != 1, higher_is="lower")

        # ---- working capital (average balances, period days)
        recv = self.avg_sum(taxonomy.RECEIVABLE_KEYS)
        pay = self.avg_sum(taxonomy.PAYABLE_KEYS)
        inv = self.avg("inventory")
        cogs = g("cogs")
        dso = div(recv * self.days, rev) if recv is not None and rev else None
        dio = div(inv * self.days, cogs) if inv is not None and cogs else None
        dpo = div(pay * self.days, cogs) if pay is not None and cogs else None
        self.put("dso", "wc", "应收周转天数", "Days sales outstanding", "days", dso,
                 "avg(AR+notes+receivables financing+contract assets) / revenue × period days", higher_is="lower")
        self.put("dio", "wc", "存货周转天数", "Days inventory", "days", dio,
                 "avg inventory / cogs × period days", higher_is="lower")
        self.put("dpo", "wc", "应付周转天数", "Days payables", "days", dpo,
                 "avg(AP + notes payable) / cogs × period days", higher_is="neutral")
        ccc = None if None in (dso, dio, dpo) else dso + dio - dpo
        self.put("ccc", "wc", "现金转换周期", "Cash conversion cycle", "days", ccc, "DSO + DIO − DPO",
                 higher_is="lower")
        for key, zh, en in [("inventory", "存货较期初变动", "Inventory change vs opening"),
                            ("accounts_receivable", "应收账款较期初变动", "Receivables change vs opening")]:
            a, b = g(key, "bs_cur"), g(key, "bs_prior")
            self.put(f"{key}_chg", "wc", zh, en, "pct", growth(a, b), f"{key}[bs_cur] / {key}[bs_prior] − 1",
                     higher_is="neutral")

        # ---- returns (annualised for interim periods)
        eq_avg, teq_avg = self.avg("equity_parent"), self.avg("total_equity")
        self.put("roe", "returns", "ROE（归母，年化）", "ROE (annualised)", "pct",
                 div(nip * self.ann, eq_avg) if nip is not None else None,
                 "ni_parent × 12/months / avg equity_parent", annualized=self.ann != 1)
        self.put("roa", "returns", "ROA（年化）", "ROA (annualised)", "pct",
                 div(ni * self.ann, ta_avg) if ni is not None else None,
                 "net_income × 12/months / avg total assets", annualized=self.ann != 1)
        nm = div(ni, rev)
        at = div(rev * self.ann, ta_avg) if rev is not None else None
        em = div(ta_avg, teq_avg)
        self.put("dupont_margin", "returns", "杜邦·净利率", "DuPont: net margin", "pct", nm, "net_income / revenue")
        self.put("dupont_turnover", "returns", "杜邦·资产周转（年化）", "DuPont: asset turnover", "x", at,
                 "revenue × 12/months / avg total assets", annualized=self.ann != 1)
        self.put("dupont_leverage", "returns", "杜邦·权益乘数", "DuPont: equity multiplier", "x", em,
                 "avg total assets / avg total equity", higher_is="neutral")
        self.put("roe_total", "returns", "ROE（全部权益，年化）", "ROE on total equity", "pct",
                 None if None in (nm, at, em) else nm * at * em, "net margin × asset turnover × equity multiplier",
                 annualized=self.ann != 1)
        # operating EBIT excludes financial and investment results
        op = g("operating_profit")
        ebit = None
        if op is not None:
            ebit = op + (g("finance_cost") or ZERO) - (g("investment_income") or ZERO) - (g("fair_value_gain") or ZERO)
        self.put("ebit_operating", "returns", "经营性EBIT", "Operating EBIT", "ccy", ebit,
                 "operating_profit + finance_cost − investment_income − fair_value_gain")
        ebitda = add(ebit, da) if ebit is not None and da is not None else None
        self.put("ebitda", "returns", "EBITDA", "EBITDA", "ccy", ebitda, "operating EBIT + D&A")
        trate = div(g("income_tax"), pt) if pt and pt > 0 else None
        nopat = ebit * (1 - trate) if ebit is not None and trate is not None else None
        debt_avg = self.avg_sum(taxonomy.DEBT_KEYS) or ZERO
        excl = self.avg_sum(["cash", "st_investments", "lt_equity_investments"]) or ZERO
        ic = teq_avg + debt_avg - excl if teq_avg is not None else None
        roic_na = None
        roic = None
        if ic is not None and ic > 0 and nopat is not None:
            roic = nopat * self.ann / ic
        elif ic is not None and ic <= 0:
            roic_na = "invested capital ≤ 0 (net cash exceeds operating capital)"
        self.put("invested_capital", "returns", "投入资本（平均）", "Invested capital (avg)", "ccy", ic,
                 "avg(total equity + interest-bearing debt − cash − ST investments − LT equity investments)")
        self.put("roic", "returns", "ROIC（年化）", "ROIC (annualised)", "pct", roic,
                 "operating EBIT × (1 − ETR) × 12/months / avg invested capital", na=roic_na,
                 annualized=self.ann != 1)

        # ---- balance sheet & solvency (period end)
        debt = self.bal_sum(taxonomy.DEBT_KEYS, "bs_cur")
        debt_p = self.bal_sum(taxonomy.DEBT_KEYS, "bs_prior")
        cash, cash_p = g("cash", "bs_cur"), g("cash", "bs_prior")
        sti, sti_p = g("st_investments", "bs_cur") or ZERO, g("st_investments", "bs_prior") or ZERO
        self.put("interest_bearing_debt", "balance", "有息负债（含租赁）", "Interest-bearing debt incl. leases", "ccy",
                 debt, "short + current LTD + long + bonds + leases", prior=debt_p, higher_is="lower")
        nc = sub(add(cash, sti), debt) if cash is not None else None
        nc_p = sub(add(cash_p, sti_p), debt_p) if cash_p is not None else None
        self.put("net_cash", "balance", "净现金（现金+交易性金融资产−有息负债）", "Net cash", "ccy", nc,
                 "cash + ST investments − interest-bearing debt", prior=nc_p)
        self.put("debt_to_assets", "balance", "资产负债率", "Liabilities / assets", "pct",
                 div(g("total_liabilities", "bs_cur"), g("total_assets", "bs_cur")), "total_liabilities / total_assets",
                 prior=div(g("total_liabilities", "bs_prior"), g("total_assets", "bs_prior")), higher_is="lower")
        self.put("current_ratio", "balance", "流动比率", "Current ratio", "x",
                 div(g("current_assets", "bs_cur"), g("current_liabilities", "bs_cur")), "current assets / current liabilities",
                 prior=div(g("current_assets", "bs_prior"), g("current_liabilities", "bs_prior")))
        ca, inv_e, cl = g("current_assets", "bs_cur"), g("inventory", "bs_cur") or ZERO, g("current_liabilities", "bs_cur")
        self.put("quick_ratio", "balance", "速动比率", "Quick ratio", "x",
                 div(ca - inv_e, cl) if ca is not None else None, "(current assets − inventory) / current liabilities")
        ie = g("interest_expense")
        self.put("interest_cover", "balance", "利息保障倍数", "Interest cover", "x",
                 div(ebit, ie) if ie and ie > 0 else None, "operating EBIT / interest expense",
                 na=None if ie and ie > 0 else "no interest expense disclosed")
        ebitda_ann = ebitda * self.ann if ebitda is not None else None
        self.put("net_debt_to_ebitda", "balance", "净负债/EBITDA（年化）", "Net debt / EBITDA", "x",
                 div(-nc, ebitda_ann) if nc is not None and ebitda_ann and ebitda_ann > 0 else None,
                 "−net cash / annualised EBITDA (negative = net cash)", annualized=self.ann != 1, higher_is="lower")
        gw, eqp = g("goodwill", "bs_cur"), g("equity_parent", "bs_cur")
        self.put("goodwill_to_equity", "balance", "商誉/归母权益", "Goodwill / equity", "pct", div(gw, eqp),
                 "goodwill / equity_parent", higher_is="lower")
        avg_cash = self.avg("cash")
        self.put("cash_yield", "balance", "利息收入/平均货币资金（年化）", "Interest income / avg cash", "pct",
                 div(g("interest_income") * self.ann, avg_cash) if g("interest_income") is not None else None,
                 "interest_income × 12/months / avg cash", annualized=self.ann != 1, higher_is="neutral")
        # ---- trailing twelve months (needs roles.prior_fy for interim filings)
        for key, zh, en in [("revenue", "营业收入（TTM）", "Revenue (TTM)"), ("ni_parent", "归母净利润（TTM）", "Attributable profit (TTM)"),
                            ("ni_recurring_parent", "扣非归母（TTM）", "Recurring profit (TTM)"), ("cfo", "经营现金流（TTM）", "CFO (TTM)")]:
            self.put(f"ttm_{key}", "ttm", zh, en, "ccy", self.ttm(key), f"{key}[cur] + {key}[prior_fy] − {key}[prior]",
                     na=None if self.ttm(key) is not None else "needs prior fiscal-year facts (roles.prior_fy)")
        tn, tc = self.ttm("ni_parent"), self.ttm("cfo")
        self.put("ttm_cfo_to_ni_parent", "ttm", "经营现金/归母净利润（TTM）", "CFO / attributable profit (TTM)", "x",
                 div(tc, tn) if tn and tn > 0 else None, "ttm_cfo / ttm_ni_parent")
        self._analyses()

    # ------------------------------------------------------------- structured
    def _analyses(self):
        g, ld = self.g, self.ld
        # Δ attributable profit, line by line (accounting attribution, not causality)
        lines = []
        for key, sgn in taxonomy.OPERATING_CHAIN + [("nonop_income", 1), ("nonop_expense", -1),
                                                    ("income_tax", -1), ("ni_minority", -1)]:
            c, p = g(key), g(key, "prior")
            if c is None and p is None:
                continue
            d = sgn * ((c or ZERO) - (p or ZERO))
            lines.append({"key": key, "label": ld.label(key), "delta": d, "page": ld.page(key)})
        start, end = g("ni_parent", "prior"), g("ni_parent")
        if start is not None and end is not None and lines:
            resid = end - start - sum(x["delta"] for x in lines)
            tol = ld.rounding() * (len(lines) + 2)
            self.a["ni_bridge"] = {"start": start, "end": end, "lines": lines, "residual": resid,
                                   "closes": abs(resid) <= tol}
        # ΔGP = scale effect + margin effect (exact, accounting decomposition)
        r, rp, gp, gpp = g("revenue"), g("revenue", "prior"), g("gross_profit"), g("gross_profit", "prior")
        if None not in (r, rp, gp, gpp) and rp > 0 and r > 0:
            gm, gmp = gp / r, gpp / rp
            scale = (r - rp) * gmp
            margin = r * (gm - gmp)
            self.a["gp_decomp"] = {"delta": gp - gpp, "scale": scale, "margin": margin,
                                   "gm": gm, "gm_prior": gmp}
        # segments
        segs = []
        for b in ld.breakdowns():
            rows = []
            tot_r = sum((D(x["revenue"]) for x in b["rows"] if x.get("revenue")), ZERO)
            tot_gp = sum((D(x["revenue"]) - D(x["cost"]) for x in b["rows"] if x.get("revenue") and x.get("cost")), ZERO)
            for x in b["rows"]:
                rv, cs = D(x.get("revenue")), D(x.get("cost"))
                rvp, csp = D(x.get("revenue_prior")), D(x.get("cost_prior"))
                gpx = sub(rv, cs)
                gpxp = sub(rvp, csp)
                rows.append({"name": x["name"], "revenue": rv, "cost": cs, "gp": gpx,
                             "gm": div(gpx, rv), "revenue_prior": rvp, "gp_prior": gpxp,
                             "gm_prior": div(gpxp, rvp), "yoy": growth(rv, rvp),
                             "share": div(rv, tot_r), "gp_share": div(gpx, tot_gp) if tot_gp else None,
                             "gp_delta": sub(gpx, gpxp), "page": x.get("page")})
            segs.append({"id": b["id"], "axis": b.get("axis"), "title": b.get("title"),
                         "complete": b.get("complete", False), "rows": rows})
        self.a["segments"] = segs
        # balance changes (cash use = asset up / liability down)
        wc = []
        for key, side in [("accounts_receivable", "A"), ("notes_receivable", "A"), ("receivables_financing", "A"),
                          ("contract_assets", "A"), ("inventory", "A"), ("prepayments", "A"),
                          ("other_receivables", "A"), ("accounts_payable", "L"), ("notes_payable", "L"),
                          ("contract_liabilities", "L"), ("advances_received", "L"), ("payroll_payable", "L")]:
            a, b = g(key, "bs_cur"), g(key, "bs_prior")
            if a is None or b is None:
                continue
            d = a - b
            wc.append({"key": key, "label": ld.label(key), "side": side, "open": b, "close": a, "delta": d,
                       "cash_effect": -d if side == "A" else d, "page": ld.page(key, "bs_cur")})
        self.a["wc"] = wc
        self.a["red_flags"] = self._red_flags()
        self.a["valuation"] = self._valuation()

    def _red_flags(self):
        m = lambda k: self.m.get(k, {}).get("value")  # noqa: E731
        mp = lambda k: self.m.get(k, {}).get("prior")  # noqa: E731
        flags = []

        def add_flag(fid, zh, en, value, unit, status, rule, note=""):
            flags.append({"id": fid, "zh": zh, "en": en, "value": value, "unit": unit,
                          "status": status, "rule": rule, "note": note})

        c = m("cfo_to_ni")
        add_flag("cash_conversion", "利润的现金含量", "Cash conversion", c, "x",
                 "NA" if c is None else ("FLAG" if c < Decimal("0.5") else "WATCH" if c < Decimal("0.8") else "OK"),
                 "CFO/净利润 <0.5 红旗；<0.8 关注")
        acc = m("accruals_ratio")
        add_flag("accruals", "应计比率", "Accruals ratio", acc, "pct",
                 "NA" if acc is None else ("FLAG" if acc > Decimal("0.10") else "WATCH" if acc > Decimal("0.05") else "OK"),
                 "(净利润−CFO)/平均总资产 年化 >10% 红旗；>5% 关注")
        rg = m("revenue_yoy")
        ar_g = m("accounts_receivable_chg")
        inv_g = m("inventory_chg")
        g_basis = rg if rg is not None else Decimal(0)
        if ar_g is not None:
            # stock change vs opening is compared with growth only as a screen, never as a ranking
            add_flag("receivables_vs_sales", "应收增速 vs 收入增速", "Receivables vs revenue growth", ar_g, "pct",
                     "FLAG" if ar_g - g_basis > Decimal("0.20") else "WATCH" if ar_g - g_basis > Decimal("0.10") else "OK",
                     "应收较期初变动率超过收入同比 20pp 红旗（口径不同，只作筛查）")
        if inv_g is not None:
            add_flag("inventory_build", "存货较期初变动", "Inventory build", inv_g, "pct",
                     "FLAG" if inv_g - g_basis > Decimal("0.25") else "WATCH" if inv_g - g_basis > Decimal("0.10") else "OK",
                     "存货较期初变动率超过收入同比 25pp 红旗；需结合存货结构与跌价判断")
        rs = m("recurring_share")
        add_flag("non_recurring", "扣非占归母", "Recurring share", rs, "pct",
                 "NA" if rs is None else ("FLAG" if rs < Decimal("0.7") else "WATCH" if rs < Decimal("0.9") else "OK"),
                 "扣非/归母 <70% 红旗；<90% 关注")
        gw = m("goodwill_to_equity")
        add_flag("goodwill", "商誉/归母权益", "Goodwill / equity", gw, "pct",
                 "NA" if gw is None else ("FLAG" if gw > Decimal("0.3") else "WATCH" if gw > Decimal("0.15") else "OK"),
                 ">30% 红旗；>15% 关注")
        cy = m("cash_yield")
        nc_debt = self.m.get("interest_bearing_debt", {}).get("value")
        cash = self.g("cash", "bs_cur")
        ta = self.g("total_assets", "bs_cur")
        if cy is not None and cash and ta:
            both_high = nc_debt is not None and cash / ta > Decimal("0.2") and nc_debt / ta > Decimal("0.2")
            st = "FLAG" if both_high and cy < Decimal("0.01") else "WATCH" if cy < Decimal("0.005") else "OK"
            add_flag("cash_authenticity", "货币资金收益率 / 存贷双高", "Cash yield / high cash & high debt", cy, "pct", st,
                     "利息收入/平均货币资金 <0.5% 关注；存贷双高且收益率<1% 红旗")
        tr = m("tax_rate")
        if tr is not None:
            add_flag("tax_rate", "实际税率", "Effective tax rate", tr, "pct",
                     "WATCH" if tr < Decimal("0.05") or tr > Decimal("0.40") else "OK", "<5% 或 >40% 关注（核对优惠与递延税）")
        ms, msp = m("minority_share"), mp("minority_share")
        if ms is not None and msp is not None:
            add_flag("minority_shift", "少数股东损益占比变化", "NCI share shift", ms - msp, "pp",
                     "WATCH" if abs(ms - msp) > Decimal("0.05") else "OK", "占比变化 >5pp 关注（利润在子公司间转移）")
        cd = m("capex_to_da")
        if cd is not None:
            add_flag("capex_vs_da", "资本开支/折旧摊销", "Capex / D&A", cd, "x",
                     "WATCH" if cd > Decimal("3") or cd < Decimal("0.5") else "OK",
                     ">3 扩张期（关注回报）；<0.5 投入不足")
        ir = m("impairment_ratio")
        irp = mp("impairment_ratio")
        if ir is not None and irp is not None:
            add_flag("impairment_jump", "减值损失占收入变化", "Impairment intensity change", ir - irp, "pp",
                     "WATCH" if ir - irp > Decimal("0.01") else "OK", "上升 >1pp 关注")
        return flags

    def _valuation(self):
        mk = self.ld.market()
        if not mk.get("price"):
            return {"available": False, "reason": "no dated market price in ledger.market"}
        price = D(mk["price"])
        shares = D(mk.get("shares"))
        mcap = D(mk.get("market_cap")) or (price * shares if shares else None)
        if mcap is None:
            return {"available": False, "reason": "market.shares or market.market_cap required"}
        debt = self.m["interest_bearing_debt"]["value"] or ZERO
        cash = (self.g("cash", "bs_cur") or ZERO) + (self.g("st_investments", "bs_cur") or ZERO)
        mi = self.g("minority_interest", "bs_cur") or ZERO
        ev = mcap + debt + mi - cash
        out = {"available": True, "price": price, "shares": shares, "market_cap": mcap, "ev": ev,
               "date": mk.get("date"), "source": mk.get("source"), "currency": mk.get("currency", self.ld.currency)}
        ttm = {k: self.ttm(k) for k in ("revenue", "ni_parent", "ni_recurring_parent", "cfo", "capex")}
        ebitda_ttm = None
        if self.months == 12:
            ebitda_ttm = self.m["ebitda"]["value"]
        out["ttm"] = ttm
        out["ttm_basis"] = "FY" if self.months == 12 else ("cur + prior_fy − prior" if "prior_fy" in self.ld.roles else None)
        out["pe_ttm"] = div(mcap, ttm["ni_parent"]) if ttm["ni_parent"] and ttm["ni_parent"] > 0 else None
        out["pe_recurring_ttm"] = div(mcap, ttm["ni_recurring_parent"]) if ttm["ni_recurring_parent"] and ttm["ni_recurring_parent"] > 0 else None
        out["ps_ttm"] = div(mcap, ttm["revenue"])
        out["ev_sales_ttm"] = div(ev, ttm["revenue"])
        out["ev_ebitda"] = div(ev, ebitda_ttm) if ebitda_ttm else None
        out["pb"] = div(mcap, self.g("equity_parent", "bs_cur"))
        fcf_ttm = sub(ttm["cfo"], ttm["capex"])
        out["fcf_yield_ttm"] = div(fcf_ttm, mcap)
        out["eps_ttm"] = div(ttm["ni_parent"], shares) if shares else None
        if mk.get("dps_ttm"):
            out["dividend_yield"] = div(D(mk["dps_ttm"]), price)
        return out


def scenarios(mx: Metrics, spec: dict) -> dict | None:
    """Driver-based scenarios: revenue growth × net margin × P/E → value/share.

    spec = {"base_year_revenue": "ttm" | number, "horizon_label": "2027E",
            "cases": [{"name": "Bear", "revenue_growth": "0.05", "net_margin": "0.15",
                       "pe": "14", "probability": "0.25", "rationale": "..."}]}
    """
    if not spec or not spec.get("cases"):
        return None
    val = mx.a.get("valuation", {})
    shares = val.get("shares") if val.get("available") else D(spec.get("shares"))
    base = spec.get("base_year_revenue", "ttm")
    rev0 = mx.ttm("revenue") if base == "ttm" else D(base)
    if rev0 is None or not shares:
        return {"available": False, "reason": "needs TTM revenue (prior FY facts) or base_year_revenue, and shares"}
    out = []
    ev_sum = ZERO
    prob_sum = ZERO
    for c in spec["cases"]:
        g, nm, pe = D(c["revenue_growth"]), D(c["net_margin"]), D(c["pe"])
        rev = rev0 * (1 + g)
        ni = rev * nm
        eps = ni / shares
        vps = eps * pe
        row = {**c, "revenue": rev, "net_income": ni, "eps": eps, "value_per_share": vps}
        if val.get("available"):
            row["upside"] = vps / val["price"] - 1
        if c.get("probability"):
            ev_sum += D(c["probability"]) * vps
            prob_sum += D(c["probability"])
        out.append(row)
    res = {"available": True, "base_revenue": rev0, "cases": out, "horizon": spec.get("horizon_label", "")}
    if prob_sum and abs(prob_sum - 1) < Decimal("0.001"):
        res["prob_weighted_value"] = ev_sum
        if val.get("available"):
            res["prob_weighted_upside"] = ev_sum / val["price"] - 1
    return res
