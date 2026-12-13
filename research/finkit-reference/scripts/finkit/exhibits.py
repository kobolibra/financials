"""Exhibit catalogue: turns ledger + metrics into chart specs, with legality
rules applied *before* drawing (references/09-design-system.md §Chart choice).

Each builder returns::

    {"id", "kind", "variants": {"desk": svg, "tab": svg, "mob": svg}, "table": [[...]], "pages": [...],
     "basis": "...", "legal": True|False, "fallback_reason": str|None}

A builder raises ``ExhibitUnavailable`` when the data does not support the
exhibit; the renderer then prints the reason instead of a fake chart.
"""
from __future__ import annotations

from decimal import Decimal

from . import charts, taxonomy
from .fmt import Fmt
from .ledger import D
from .metrics import Metrics

ZERO = Decimal(0)
VARIANTS = {"desk": 880, "tab": 640, "mob": 360}   # native compositions, not scaled copies


class ExhibitUnavailable(Exception):
    pass


def _fmtv(fm: Fmt):
    def fv(v, signed=False, unit=True):
        return fm.amount(v, signed=signed, unit=unit)
    return fv


def _pages(*ps):
    out = sorted({p for p in ps if p})
    return out


def _zh(ld):
    return ld.lang == "zh"


def _yoy_text(fm, c, p):
    if c is None or p is None or p <= 0:
        return ""
    return ("同比 " if fm.lang == "zh" else "YoY ") + fm.pct(c / p - 1, signed=True)


def _group(lines, top_n, label_fmt):
    """Keep the top_n lines by |delta|, merge the rest into one *named* group."""
    lines = sorted(lines, key=lambda x: -abs(x["delta"]))
    keep, rest = lines[:top_n], lines[top_n:]
    if len(rest) == 1:
        keep.append(rest[0])
    elif rest:
        keep.append({"label": label_fmt(len(rest)), "delta": sum((x["delta"] for x in rest), ZERO),
                     "page": None, "group": [x["label"] for x in rest]})
    return keep


# ------------------------------------------------------------------ builders
def profit_flow(ld, mx: Metrics, fm: Fmt, p=None):
    p = p or {}
    zh = _zh(ld)
    g = mx.g
    rev, cogs = g("revenue"), g("cogs")
    op, nip = g("operating_profit"), g("ni_parent")
    if None in (rev, cogs, op, nip):
        raise ExhibitUnavailable("revenue, cogs, operating_profit and ni_parent are required")
    gp = rev - cogs
    pct = lambda v: fm.pct(v / rev) if rev else ""  # noqa: E731
    share = ("占收入 " if zh else "") + "{}"
    # operating leaves (expenses + losses) and gains
    leaves, gains = [], []
    for key, sgn in taxonomy.OPERATING_CHAIN[2:]:
        v = g(key)
        if v is None or v == 0:
            continue
        if taxonomy.T[key]["sign"] == "expense":
            (leaves if v > 0 else gains).append((key, abs(v)))
        else:  # gain-signed
            (gains if v > 0 else leaves).append((key, abs(v)))
    min_leaf = rev * Decimal(p.get("merge_below", "0.012"))
    big = [x for x in leaves if x[1] >= min_leaf]
    small = [x for x in leaves if x[1] < min_leaf]
    opex = []
    for key, v in sorted(big, key=lambda x: -x[1]):
        c = g(key, "prior")
        rp = g("revenue", "prior")
        sub = pct(v)
        if c is not None and rp:
            prior_ratio = abs(c) / rp
            sub += f"（{fm.pp(v / rev - prior_ratio)}）"
        opex.append({"name": ld.label(key), "value": v, "sub": sub})
    if small:
        sv = sum((x[1] for x in small), ZERO)
        opex.append({"name": (f"其他费用及损失（{len(small)}项）" if zh else f"Other costs ({len(small)})") if len(small) > 1 else ld.label(small[0][0]),
                     "value": sv, "sub": pct(sv)})
    gain_v = sum((x[1] for x in gains), ZERO)
    # below operating profit
    below, below_gain = [], ZERO
    nonop = (g("nonop_income") or ZERO) - (g("nonop_expense") or ZERO)
    tax, nci = g("income_tax") or ZERO, g("ni_minority") or ZERO
    if tax > 0:
        below.append({"name": ld.label("income_tax"), "value": tax, "sub": ("税率 " if zh else "ETR ") + fm.pct(tax / g("pretax_income")) if g("pretax_income") else ""})
    elif tax < 0:
        below_gain += -tax
    if nci > 0:
        below.append({"name": ld.label("ni_minority"), "value": nci, "sub": ("占净利润 " if zh else "of NI ") + fm.pct(nci / g("net_income")) if g("net_income") else ""})
    elif nci < 0:
        below_gain += -nci
    if nonop < 0:
        below.append({"name": "营业外净支出" if zh else "Net non-operating loss", "value": -nonop})
    else:
        below_gain += nonop
    # legality: every flow must be non-negative
    legal = gp > 0 and op - gain_v >= 0 and nip - below_gain >= 0 and nip > 0
    reason = None if legal else ("loss or a subtotal ≤ 0: positive flows would misstate signs" if nip <= 0 or gp <= 0
                                 else "gains exceed the profit they would flow into")
    # mobile / fallback: per-unit cascade waterfall (same numbers, signed)
    wrows = [{"label": ld.label("revenue"), "value": rev, "kind": "total"},
             {"label": ld.label("cogs"), "value": -cogs},
             {"label": "毛利" if zh else "Gross profit", "value": gp, "kind": "total"}]
    for o in opex:
        wrows.append({"label": o["name"], "value": -o["value"]})
    if gain_v:
        wrows.append({"label": "其他收益及投资收益等" if zh else "Other income & gains", "value": gain_v})
    wrows.append({"label": ld.label("operating_profit"), "value": op, "kind": "total"})
    if nonop:
        wrows.append({"label": "营业外收支净额" if zh else "Non-operating, net", "value": nonop})
    if tax:
        wrows.append({"label": ld.label("income_tax"), "value": -tax})
    if nci:
        wrows.append({"label": ld.label("ni_minority"), "value": -nci})
    wrows.append({"label": ld.label("ni_parent"), "value": nip, "kind": "total"})
    # closure of the cascade (never plug)
    run = ZERO
    for r in wrows:
        run = r["value"] if r.get("kind") == "total" else run + r["value"]
        if r.get("kind") == "total" and abs(run - r["value"]) > ld.rounding() * 40:
            raise ExhibitUnavailable(f"profit cascade does not close at {r['label']}")
    check = rev - cogs
    for o in opex:
        check -= o["value"]
    check += gain_v
    if abs(check - op) > ld.rounding() * 40:
        raise ExhibitUnavailable(f"operating chain residual {check - op}: fix the ledger before drawing")
    fv = _fmtv(fm)
    wf = lambda w: charts.waterfall(wrows, w, lambda v, s: fm.amount(v, signed=s), "profit cascade", "profit_flow")  # noqa: E731
    spec = None
    if legal:
        segs = []
        bd = next((b for b in ld.breakdowns() if b.get("complete") and len(b["rows"]) >= 2 and len(b["rows"]) <= 8
                   and b.get("axis") == p.get("axis", b.get("axis"))), None)
        if bd and p.get("segments", True):
            for r in bd["rows"]:
                rv = D(r["revenue"])
                sub = fm.pct(rv / rev)
                if r.get("revenue_prior"):
                    sub += " · " + _yoy_text(fm, rv, D(r["revenue_prior"]))
                segs.append({"name": r["name"], "value": rv, "sub": sub})
        rp = g("revenue", "prior")
        spec = {
            "segments": segs,
            "revenue": {"name": ld.label("revenue"), "value": rev, "sub": _yoy_text(fm, rev, rp)},
            "gross": {"name": "毛利" if zh else "Gross profit", "value": gp,
                      "sub": ("毛利率 " if zh else "GM ") + fm.pct(gp / rev) +
                             (f"（{fm.pp(mx.m['gross_margin'].get('change'))}）" if mx.m["gross_margin"].get("change") is not None else "")},
            "cogs": {"name": ld.label("cogs"), "value": cogs, "sub": share.format(pct(cogs))},
            "opex": opex,
            "gains": {"name": "加：其他收益等" if zh else "+ other gains", "value": gain_v} if gain_v else None,
            "op": {"name": ld.label("operating_profit"), "value": op,
                   "sub": ("营业利润率 " if zh else "OPM ") + fm.pct(op / rev) + "  " + _yoy_text(fm, op, g("operating_profit", "prior"))},
            "below": below,
            "below_gain": {"name": "加：营业外净收入" if zh else "+ non-op gains", "value": below_gain} if below_gain > 0 else None,
            "final": {"name": ld.label("ni_parent"), "value": nip,
                      "sub": ("归母净利率 " if zh else "Margin ") + fm.pct(nip / rev),
                      "sub2": _yoy_text(fm, nip, g("ni_parent", "prior"))},
        }
    table = [[r["label"], fm.amount(r["value"], signed=r.get("kind") != "total")] for r in wrows]
    return {"kind": "sankey" if legal else "waterfall",
            "draw": lambda w: (charts.profit_sankey(spec, w, fv, pct, "income flow", "profit_flow", ld.lang)
                               if legal and w >= 800 else wf(w)),
            "table": table, "table_head": ["项目" if zh else "Line", fm.unit_label()],
            "pages": _pages(ld.page("revenue"), ld.page("ni_parent")), "legal": legal, "fallback_reason": reason}


def ni_bridge(ld, mx, fm, p=None):
    p = p or {}
    zh = _zh(ld)
    b = mx.a.get("ni_bridge")
    if not b:
        raise ExhibitUnavailable("needs attributable profit and line items for both periods")
    if not b["closes"]:
        raise ExhibitUnavailable(f"bridge residual {b['residual']} - ledger incomplete")
    top_n = int(p.get("top_n", 7))
    lines = _group([dict(x) for x in b["lines"]], top_n, (lambda n: f"其余{n}项合计") if zh else (lambda n: f"{n} other lines"))
    rows = [{"label": (ld.period("prior") + " " + ld.label("ni_parent")), "value": b["start"], "kind": "total"}]
    rows += [{"label": x["label"], "value": x["delta"]} for x in lines]
    rows.append({"label": ld.period("cur") + " " + ld.label("ni_parent"), "value": b["end"], "kind": "total"})
    f = lambda v, s: fm.amount(v, signed=s)  # noqa: E731
    table = [[x["label"], fm.amount(x["delta"], signed=True), x.get("page") or ""] for x in b["lines"]]
    return {"kind": "waterfall", "draw": lambda w: charts.waterfall(rows, w, f, "NI bridge", "ni_bridge"), "table": table,
            "table_head": ["行项目（对归母的有符号贡献）" if zh else "Line (signed contribution)", fm.unit_label(), "页" if zh else "p."],
            "pages": _pages(*[x.get("page") for x in b["lines"]]),
            "basis": "会计归因：逐行同比变动对归母利润的有符号贡献，不是价格/销量因果" if zh else
                     "Accounting attribution of YoY line changes; not a causal price/volume split"}


def gp_bridge(ld, mx, fm, p=None):
    zh = _zh(ld)
    d = mx.a.get("gp_decomp")
    if not d:
        raise ExhibitUnavailable("needs revenue and cogs for both periods")
    gpp, gp = mx.g("gross_profit", "prior"), mx.g("gross_profit")
    rows = [{"label": f"{ld.period('prior')} 毛利" if zh else f"{ld.period('prior')} gross profit", "value": gpp, "kind": "total"},
            {"label": "规模效应（收入变化×上期毛利率）" if zh else "Scale effect", "value": d["scale"]},
            {"label": "毛利率效应（本期收入×毛利率变化）" if zh else "Margin effect", "value": d["margin"]},
            {"label": f"{ld.period('cur')} 毛利" if zh else f"{ld.period('cur')} gross profit", "value": gp, "kind": "total"}]
    f = lambda v, s: fm.amount(v, signed=s)  # noqa: E731
    return {"kind": "waterfall", "draw": lambda w: charts.waterfall(rows, w, f, "GP bridge", "gp_bridge"),
            "table": [[r["label"], fm.amount(r["value"], signed=r.get("kind") != "total")] for r in rows],
            "table_head": ["项目" if zh else "Item", fm.unit_label()], "pages": _pages(ld.page("revenue"), ld.page("cogs")),
            "basis": "ΔGP = ΔRev × GM₀ + Rev₁ × ΔGM，精确闭合；属会计拆解，非量价因果" if zh else
                     "ΔGP = ΔRev×GM0 + Rev1×ΔGM (exact); accounting split, not price/volume"}


def cfo_bridge(ld, mx, fm, p=None):
    p = p or {}
    zh = _zh(ld)
    recon = ld.cfo_recon("cur")
    ni, cfo = mx.g("net_income"), mx.g("cfo")
    if not recon or ni is None or cfo is None:
        raise ExhibitUnavailable("indirect-method reconciliation not disclosed (typical for quarterly reports)")
    lines = [{"label": x["label"], "delta": D(x["v"]), "page": x.get("page")} for x in recon]
    s = ni + sum((x["delta"] for x in lines), ZERO)
    if abs(s - cfo) > ld.rounding() * (len(lines) + 2):
        raise ExhibitUnavailable(f"reconciliation residual {cfo - s}")
    top_n = int(p.get("top_n", 6))
    pos = [x for x in lines]
    grouped = _group(pos, top_n, (lambda n: f"其余{n}项调节") if zh else (lambda n: f"{n} other items"))
    rows = [{"label": ld.label("net_income"), "value": ni, "kind": "total"}]
    rows += [{"label": x["label"], "value": x["delta"]} for x in grouped]
    rows.append({"label": ld.label("cfo"), "value": cfo, "kind": "total"})
    f = lambda v, s_: fm.amount(v, signed=s_)  # noqa: E731
    return {"kind": "waterfall", "draw": lambda w: charts.waterfall(rows, w, f, "NI to CFO", "cfo_bridge"),
            "table": [[x["label"], fm.amount(x["delta"], signed=True), x.get("page") or ""] for x in lines],
            "table_head": ["调节项（原符号）" if zh else "Adjustment (as signed)", fm.unit_label(), "页" if zh else "p."],
            "pages": _pages(*[x.get("page") for x in lines]),
            "basis": "间接法全部调节项逐项闭合至经营活动现金流量净额" if zh else "All indirect-method items close to CFO"}


def cash_bridge(ld, mx, fm, p=None):
    zh = _zh(ld)
    g = mx.g
    b, e = g("cash_begin"), g("cash_end")
    cfo, cfi, cff, fx = g("cfo"), g("cfi"), g("cff"), g("fx_effect") or ZERO
    if None in (b, e, cfo, cfi, cff):
        raise ExhibitUnavailable("cash flow totals missing")
    capex = g("capex") or ZERO
    div_ = g("dividends_interest_paid") or ZERO
    debt_net = (g("debt_issued") or ZERO) - (g("debt_repaid") or ZERO)
    rows = [{"label": ld.label("cash_begin"), "value": b, "kind": "total"},
            {"label": ld.label("cfo"), "value": cfo},
            {"label": ld.label("capex"), "value": -capex},
            {"label": "其他投资活动" if zh else "Other investing", "value": cfi + capex},
            {"label": ld.label("dividends_interest_paid"), "value": -div_},
            {"label": "借款净额" if zh else "Net borrowing", "value": debt_net},
            {"label": "其他筹资活动" if zh else "Other financing", "value": cff + div_ - debt_net},
            {"label": ld.label("fx_effect"), "value": fx},
            {"label": ld.label("cash_end"), "value": e, "kind": "total"}]
    rows = [r for r in rows if r.get("kind") == "total" or r["value"] != 0]
    s = b + cfo + cfi + cff + fx
    if abs(s - e) > ld.rounding() * 10:
        raise ExhibitUnavailable(f"cash roll residual {e - s}")
    f = lambda v, s_: fm.amount(v, signed=s_)  # noqa: E731
    return {"kind": "waterfall", "draw": lambda w: charts.waterfall(rows, w, f, "cash bridge", "cash_bridge"),
            "table": [[r["label"], fm.amount(r["value"], signed=r.get("kind") != "total")] for r in rows],
            "table_head": ["项目" if zh else "Item", fm.unit_label()], "pages": _pages(ld.page("cfo"), ld.page("cash_end")),
            "basis": "现金及现金等价物口径（≠货币资金）" if zh else "Cash & equivalents basis (≠ balance-sheet cash)"}


def margins(ld, mx, fm, p=None):
    p = p or {}
    zh = _zh(ld)
    ids = p.get("metrics") or ["gross_margin", "operating_margin", "parent_margin", "selling_ratio", "admin_ratio",
                               "rnd_ratio", "finance_ratio"]
    rows = []
    for i in ids:
        m = mx.m.get(i)
        if m and m["value"] is not None:
            rows.append({"label": m["zh" if zh else "en"], "cur": m["value"], "prior": m.get("prior"),
                         "higher_is": m.get("higher_is", "better")})
    if len(rows) < 2:
        raise ExhibitUnavailable("fewer than two ratios available")
    labs = ("本期", "上年同期") if zh else ("Current", "Prior")
    return {"kind": "dumbbell", "draw": lambda w: charts.dumbbell(rows, w, "margins", "margins", labs),
            "table": [[r["label"], fm.pct(r["cur"]), fm.pct(r["prior"]),
                       fm.pp(r["cur"] - r["prior"]) if r["prior"] is not None else "—"] for r in rows],
            "table_head": ["比率" if zh else "Ratio", ld.period("cur"), ld.period("prior") or "", "pp"],
            "pages": _pages(ld.page("revenue"))}


def growth(ld, mx, fm, p=None):
    p = p or {}
    zh = _zh(ld)
    keys = p.get("keys") or ["revenue", "gross_profit", "operating_profit", "ni_parent", "ni_recurring_parent", "cfo"]
    rows = []
    for k in keys:
        c, pr = mx.g(k), mx.g(k, "prior")
        if c is None:
            continue
        gtxt, good = "—", None
        if pr is not None and pr > 0:
            gr = c / pr - 1
            gtxt, good = fm.pct(gr, signed=True), gr >= 0
        elif pr is not None:
            gtxt, good = fm.amount(c - pr, signed=True), c >= pr
        rows.append({"label": ld.label(k) if k != "gross_profit" else ("毛利" if zh else "Gross profit"),
                     "cur": c, "prior": pr, "change_text": gtxt, "good": good})
    labs = (ld.period("cur"), ld.period("prior") or "")
    f = lambda v: fm.amount(v, unit=False)  # noqa: E731
    return {"kind": "paired", "draw": lambda w: charts.paired_bars(rows, w, f, labs, "growth", "growth", ld.lang),
            "table": [[r["label"], fm.amount(r["cur"]), fm.amount(r["prior"]), r["change_text"]] for r in rows],
            "table_head": ["科目" if zh else "Line", labs[0], labs[1], "同比" if zh else "YoY"],
            "pages": _pages(ld.page("revenue"), ld.page("cfo")), "unit": fm.unit_label()}


def quality(ld, mx, fm, p=None):
    """Earnings → recurring earnings → cash: are they moving together?"""
    zh = _zh(ld)
    keys = ["net_income", "ni_parent", "ni_recurring_parent", "cfo"]
    p = dict(p or {})
    p["keys"] = keys
    out = growth(ld, mx, fm, p)
    fcf, fcfp = mx.m["fcf"]["value"], mx.m["fcf"].get("prior")
    return out


def segments(ld, mx, fm, p=None):
    p = p or {}
    zh = _zh(ld)
    segs = [s for s in mx.a.get("segments", []) if s["complete"] and all(r["cost"] is not None for r in s["rows"])]
    if p.get("breakdown"):
        segs = [s for s in segs if s["id"] == p["breakdown"]]
    if not segs:
        raise ExhibitUnavailable("no complete, mutually exclusive breakdown with disclosed costs (do not infer segment margins)")
    s = segs[0]
    rows = s["rows"]
    f = lambda v: fm.amount(v)  # noqa: E731
    return {"kind": "segment_matrix", "draw": lambda w: charts.segment_matrix(rows, w, f, "segments", "segments", ld.lang),
            "table": [[r["name"], fm.amount(r["revenue"]), fm.pct(r["yoy"], signed=True), fm.pct(r["gm"]),
                       fm.pp(r["gm"] - r["gm_prior"]) if r.get("gm_prior") is not None and r.get("gm") is not None else "—",
                       fm.amount(r["gp"]), fm.amount(r["gp_delta"], signed=True), r.get("page") or ""] for r in rows],
            "table_head": ["分部" if zh else "Segment", "收入" if zh else "Revenue", "同比" if zh else "YoY",
                           "毛利率" if zh else "GM", "Δpp", "毛利" if zh else "GP", "Δ毛利" if zh else "ΔGP", "页" if zh else "p."],
            "pages": _pages(*[r.get("page") for r in rows]), "basis": f"{s.get('title')}：互斥且闭合至合并收入/成本"}


def segment_mix(ld, mx, fm, p=None):
    p = p or {}
    segs = [s for s in mx.a.get("segments", []) if s["complete"] and all(r["revenue_prior"] is not None for r in s["rows"])]
    if p.get("breakdown"):
        segs = [s for s in segs if s["id"] == p["breakdown"]]
    if not segs:
        raise ExhibitUnavailable("no breakdown with comparative revenue")
    s = segs[0]
    periods = [{"label": ld.period("prior"), "parts": [{"name": r["name"], "value": r["revenue_prior"]} for r in s["rows"]]},
               {"label": ld.period("cur"), "parts": [{"name": r["name"], "value": r["revenue"]} for r in s["rows"]]}]
    f = lambda v: fm.amount(v)  # noqa: E731
    return {"kind": "stacked", "draw": lambda w: charts.stacked_bars(periods, w, f, "mix", "segment_mix"),
            "table": [[r["name"], fm.amount(r["revenue_prior"]), fm.amount(r["revenue"]), fm.pct(r["share"])] for r in s["rows"]],
            "table_head": ["分部", ld.period("prior"), ld.period("cur"), "本期占比"], "pages": _pages(*[r.get("page") for r in s["rows"]])}


def wc_changes(ld, mx, fm, p=None):
    zh = _zh(ld)
    rows = [r for r in mx.a.get("wc", []) if r["delta"] != 0]
    if len(rows) < 2:
        raise ExhibitUnavailable("needs two balance-sheet dates")
    rev = mx.g("revenue") or Decimal(1)
    rows = [r for r in rows if abs(r["delta"]) >= rev * Decimal("0.002")]
    rows.sort(key=lambda r: r["cash_effect"])
    f = lambda v, s=False, u=True: fm.amount(v, signed=s, unit=u)  # noqa: E731
    return {"kind": "delta", "draw": lambda w: charts.delta_bars(rows, w, f, "working capital", "wc_changes", ld.lang),
            "table": [[r["label"], fm.amount(r["open"]), fm.amount(r["close"]), fm.amount(r["delta"], signed=True),
                       fm.amount(r["cash_effect"], signed=True), r.get("page") or ""] for r in rows],
            "table_head": ["科目" if zh else "Line", ld.period("bs_prior") or "", ld.period("bs_cur"),
                           "变动" if zh else "Change", "现金影响" if zh else "Cash effect", "页" if zh else "p."],
            "pages": _pages(*[r.get("page") for r in rows]),
            "basis": "两个时点的存量变化（较期初，不是同比）" if zh else "Change between two balance-sheet dates (not YoY)"}


def ccc(ld, mx, fm, p=None):
    zh = _zh(ld)
    dso, dio, dpo, c = (mx.m[k]["value"] for k in ("dso", "dio", "dpo", "ccc"))
    if None in (dso, dio, dpo):
        raise ExhibitUnavailable("needs receivables, inventory, payables, revenue and cogs")
    rows = [{"label": "应收周转天数 DSO" if zh else "DSO", "value": dso},
            {"label": "存货周转天数 DIO" if zh else "DIO", "value": dio, "color": "cost"},
            {"label": "应付周转天数 DPO" if zh else "DPO", "value": -dpo, "color": "profit"},
            {"label": "现金转换周期" if zh else "Cash conversion cycle", "value": c, "kind": "total"}]
    rows = [{"label": rows[0]["label"], "value": dso, "kind": "total"}, rows[1], rows[2], rows[3]]
    f = lambda v, s: fm.days(v, signed=s)  # noqa: E731
    return {"kind": "waterfall", "draw": lambda w: charts.waterfall(rows, w, f, "CCC", "ccc"),
            "table": [[r["label"], fm.days(r["value"])] for r in rows], "table_head": ["指标", "天数"],
            "pages": _pages(ld.page("inventory", "bs_cur")),
            "basis": f"平均余额；本期 {mx.days:.0f} 天计（未年化收入）" if zh else f"Average balances over {mx.days:.0f} days"}


def balance_structure(ld, mx, fm, p=None):
    zh = _zh(ld)
    g = lambda k: mx.g(k, "bs_cur") or ZERO  # noqa: E731
    ta, tl, te = mx.g("total_assets", "bs_cur"), mx.g("total_liabilities", "bs_cur"), mx.g("total_equity", "bs_cur")
    if None in (ta, tl, te):
        raise ExhibitUnavailable("balance sheet totals missing")
    cashish = g("cash") + g("st_investments")
    recv = sum((g(k) for k in taxonomy.RECEIVABLE_KEYS), ZERO)
    inv = g("inventory")
    fixed = g("ppe") + g("cip") + g("rou_assets") + g("intangibles") + g("goodwill")
    other_a = ta - cashish - recv - inv - fixed
    debt = sum((g(k) for k in taxonomy.DEBT_KEYS), ZERO)
    pay = sum((g(k) for k in taxonomy.PAYABLE_KEYS), ZERO) + g("contract_liabilities") + g("advances_received")
    other_l = tl - debt - pay
    mi, eqp = g("minority_interest"), g("equity_parent")
    cols = [{"title": ("资产 " if zh else "Assets ") + ld.period("bs_cur"), "total": ta, "blocks": [
        {"name": "现金及短期投资" if zh else "Cash & ST investments", "value": cashish, "role": "cash"},
        {"name": "应收及合同资产" if zh else "Receivables", "value": recv, "role": "recv"},
        {"name": "存货" if zh else "Inventory", "value": inv, "role": "inv"},
        {"name": "固定/无形/商誉" if zh else "PP&E, intangibles", "value": fixed, "role": "fixed"},
        {"name": "其他资产" if zh else "Other assets", "value": other_a, "role": "other_a"}]},
        {"title": "负债与权益" if zh else "Liabilities & equity", "total": tl + te, "blocks": [
            {"name": "有息负债" if zh else "Interest-bearing debt", "value": debt, "role": "debt"},
            {"name": "应付及合同负债" if zh else "Payables & contract liab.", "value": pay, "role": "pay"},
            {"name": "其他负债" if zh else "Other liabilities", "value": other_l, "role": "other_l"},
            {"name": "少数股东权益" if zh else "NCI", "value": mi, "role": "mi"},
            {"name": "归母权益" if zh else "Shareholders' equity", "value": eqp, "role": "eq"}]}]
    for c in cols:
        c["blocks"] = [b for b in c["blocks"] if b["value"] > 0]
        if any(b["value"] < 0 for b in c["blocks"]):
            raise ExhibitUnavailable("negative residual block - check ledger")
    f = lambda v, s=False, u=True: fm.amount(v, signed=s, unit=u)  # noqa: E731
    return {"kind": "blocks", "draw": lambda w: charts.balance_blocks(cols, min(w, 640), f, "balance", "balance_structure", ld.lang),
            "table": [[b["name"], fm.amount(b["value"]), fm.pct(b["value"] / c["total"])] for c in cols for b in c["blocks"]],
            "table_head": ["项目", fm.unit_label(), "占比"], "pages": _pages(ld.page("total_assets", "bs_cur"))}


def components(ld, mx, fm, p=None):
    p = p or {}
    comps = ld.data.get("components", [])
    c = next((x for x in comps if x["id"] == p.get("id", "inventory")), None)
    if not c:
        raise ExhibitUnavailable("component breakdown not in ledger")
    rows = []
    for r in c["rows"]:
        if r.get("prior") is None:
            continue
        cur, pr = D(r["cur"]), D(r["prior"])
        rows.append({"label": r["name"], "open": pr, "close": cur, "delta": cur - pr, "cash_effect": -(cur - pr),
                     "page": r.get("page")})
    if not rows:
        raise ExhibitUnavailable("needs opening balances")
    f = lambda v, s=False, u=True: fm.amount(v, signed=s, unit=u)  # noqa: E731
    return {"kind": "delta", "draw": lambda w: charts.delta_bars(rows, w, f, c["title"], "components", ld.lang),
            "table": [[r["label"], fm.amount(r["open"]), fm.amount(r["close"]), fm.amount(r["delta"], signed=True),
                       fm.pct(r["delta"] / r["open"], signed=True) if r["open"] else "—"] for r in rows],
            "table_head": ["构成", ld.period("bs_prior") or "", ld.period("bs_cur"), "变动", "变动率"],
            "pages": _pages(*[r.get("page") for r in rows]), "basis": c["title"]}


def trend(ld, mx, fm, p=None):
    p = p or {}
    key = p.get("key", "revenue")
    s = ld.series().get(key)
    if not s or len(s.get("points", [])) < 3:
        raise ExhibitUnavailable("multi-period series needs ≥3 sourced points in ledger.series")
    pts = s["points"]
    ser = []
    for i, x in enumerate(pts):
        sub = ""
        if p.get("yoy_lag") and i >= int(p["yoy_lag"]):
            prev = D(pts[i - int(p["yoy_lag"])]["v"])
            if prev and prev > 0:
                sub = fm.pct(D(x["v"]) / prev - 1, signed=True)
        ser.append({"label": x["period"], "value": D(x["v"]), "sub": sub})
    f = lambda v, s_=False, u=True: fm.amount(v, signed=s_, unit=u)  # noqa: E731
    return {"kind": "columns", "draw": lambda w: charts.columns(ser, w, f, "trend", "trend"),
            "table": [[x["period"], fm.amount(D(x["v"])), x.get("source", "")] for x in pts],
            "table_head": ["期间", fm.unit_label(), "来源"], "pages": []}


def breakdown_bars(ld, mx, fm, p=None):
    """Revenue by business/region, two periods on one axis, with YoY - for breakdowns
    that disclose revenue only (never infer their margins)."""
    p = p or {}
    zh = _zh(ld)
    b = next((x for x in ld.breakdowns() if x["id"] == p.get("breakdown")), None)
    if not b:
        raise ExhibitUnavailable(f"breakdown {p.get('breakdown')!r} not in ledger")
    rows = []
    for r in b["rows"]:
        c, pr = D(r.get("revenue")), D(r.get("revenue_prior"))
        if c is None:
            continue
        txt, good = "—", None
        if pr is not None and pr > 0:
            g_ = c / pr - 1
            txt, good = fm.pct(g_, signed=True), g_ >= 0
        rows.append({"label": r["name"], "cur": c, "prior": pr, "change_text": txt, "good": good, "page": r.get("page")})
    if p.get("sort", True):
        rows.sort(key=lambda r: -r["cur"])
    labs = (ld.period("cur"), ld.period("prior") or "")
    f = lambda v: fm.amount(v, unit=False)  # noqa: E731
    return {"kind": "paired", "draw": lambda w: charts.paired_bars(rows, w, f, labs, b.get("title", ""), "breakdown_bars", ld.lang),
            "table": [[r["label"], fm.amount(r["cur"]), fm.amount(r["prior"]), r["change_text"], r.get("page") or ""] for r in rows],
            "table_head": [b.get("title", ""), labs[0], labs[1], "同比" if zh else "YoY", "页" if zh else "p."],
            "pages": _pages(*[r.get("page") for r in rows]), "unit": fm.unit_label(),
            "basis": b.get("note", "") or b.get("title", "")}


BUILDERS = {
    "profit_flow": profit_flow, "ni_bridge": ni_bridge, "gp_bridge": gp_bridge, "cfo_bridge": cfo_bridge,
    "cash_bridge": cash_bridge, "margins": margins, "growth": growth, "quality": quality,
    "segments": segments, "segment_mix": segment_mix, "wc_changes": wc_changes, "ccc": ccc,
    "balance_structure": balance_structure, "components": components, "trend": trend,
    "breakdown_bars": breakdown_bars,
}


def build(eid, ld, mx, fm, params=None):
    kind = (params or {}).get("builder", eid.split(":")[0])
    if kind not in BUILDERS:
        raise ExhibitUnavailable(f"unknown exhibit builder {kind}")
    out = BUILDERS[kind](ld, mx, fm, params or {})
    out["id"] = eid
    draw = out.pop("draw")
    out["variants"] = {name: draw(w) for name, w in VARIANTS.items()}
    return out


def available(ld, mx, fm) -> dict:
    """Map builder -> None (available) or reason; used by scaffold to choose exhibits."""
    res = {}
    for k in BUILDERS:
        p = {}
        if k == "trend":
            p = {"key": next((sk for sk, sv in ld.series().items() if len(sv.get("points", [])) >= 3), "revenue")}
        if k == "breakdown_bars":
            p = {"breakdown": next((b["id"] for b in ld.breakdowns() if any(r.get("revenue_prior") for r in b["rows"])), None)}
        try:
            BUILDERS[k](ld, mx, fm, p)
            res[k] = None
        except ExhibitUnavailable as e:
            res[k] = str(e)
    return res
