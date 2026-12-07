"""Analyst workbook + analysis scaffold.

The workbook ranks research tensions by materiality (impact relative to
attributable profit) so that the analyst starts from the biggest question,
not from the first page of the filing.  Leads are *questions*, never
conclusions: each one lists competing explanations and the notes to read.
"""
from __future__ import annotations

import json
from decimal import Decimal

from . import exhibits
from .fmt import Fmt
from .ledger import Ledger
from .metrics import Metrics

ZERO = Decimal(0)


def _sev(impact, base):
    if impact is None or not base:
        return "LOW"
    r = abs(impact) / abs(base)
    return "HIGH" if r >= Decimal("0.15") else "MEDIUM" if r >= Decimal("0.05") else "LOW"


def leads(ld: Ledger, mx: Metrics, fm: Fmt) -> list[dict]:
    m = lambda k, f="value": mx.m.get(k, {}).get(f)  # noqa: E731
    base = mx.g("ni_parent") or mx.g("net_income") or Decimal(1)
    out = []

    def add(lid, impact, text, alts, read, ex):
        out.append({"id": lid, "severity": _sev(impact, base), "impact": impact, "text": text,
                    "competing_explanations": alts, "read_in_filing": read, "exhibits": ex})

    rg, ng = m("revenue_yoy"), m("ni_parent_yoy")
    b = mx.a.get("ni_bridge")
    if rg is not None and ng is not None and b:
        top = sorted([x for x in b["lines"] if x["key"] not in ("revenue", "cogs")], key=lambda x: -abs(x["delta"]))[:3]
        tops = "、".join(f"{x['label']} {fm.amount(x['delta'], signed=True)}" for x in top)
        add("profit_vs_revenue", m("ni_parent_delta"),
            f"归母同比 {fm.pct(ng, True)} vs 收入同比 {fm.pct(rg, True)}（差 {fm.pp(ng - rg)}）。毛利以外影响最大：{tops}。",
            ["经营杠杆（费用刚性被收入摊薄）", "非经常/非经营项目（投资收益、公允价值、补贴、减值转回）", "比较期基数异常", "少数股东结构变化"],
            ["利润表逐行", "非经常性损益表", "费用/减值/投资收益附注"], ["profit_flow", "ni_bridge"])
    d = mx.a.get("gp_decomp")
    if d:
        add("margin_shift", d["margin"],
            f"毛利率 {fm.pct(d['gm_prior'])} → {fm.pct(d['gm'])}（{fm.pp(d['gm'] - d['gm_prior'])}）；"
            f"毛利变动 {fm.amount(d['delta'], signed=True)} = 规模 {fm.amount(d['scale'], signed=True)} + 毛利率 {fm.amount(d['margin'], signed=True)}。",
            ["产品/客户/地区结构", "单位成本（原材料、产能利用率）", "售价", "口径变化（运费、质保入成本）"],
            ["收入成本附注（分产品/地区）", "成本构成表", "经营情况讨论"], ["gp_bridge", "segments", "margins"])
    c, cp = m("cfo_to_ni"), m("cfo_to_ni", "prior")
    if c is not None:
        gap = (mx.g("net_income") or ZERO) - (mx.g("cfo") or ZERO)
        add("cash_vs_profit", gap,
            f"经营现金/净利润 {fm.mult(c)}（上期 {fm.mult(cp)}）；净利润与经营现金相差 {fm.amount(gap)}。",
            ["营运资本占用（存货、应收）", "季节性收付", "收入确认早于收款", "非现金利润（投资收益、公允价值）"],
            ["现金流量表补充资料", "应收与存货附注", "合同负债附注"], ["cfo_bridge", "wc_changes", "cash_bridge"])
    wc = sorted(mx.a.get("wc", []), key=lambda x: x["cash_effect"])
    if wc and wc[0]["cash_effect"] < 0:
        w = wc[0]
        add("working_capital", w["cash_effect"],
            f"{w['label']} 较期初 {fm.amount(w['delta'], signed=True)}（{fm.amount(w['open'])} → {fm.amount(w['close'])}），是最大的资金占用项。",
            ["业务扩张的正常占用", "战略备货/在途", "滞销或跌价风险（需库龄/跌价证据）", "回款放缓/账期延长"],
            ["存货构成与跌价准备", "应收账龄与前五名", "经营讨论中的备货表述"], ["wc_changes", "components", "ccc"])
    segs = [s for s in mx.a.get("segments", []) if s["complete"]]
    if segs:
        rows = [r for r in segs[0]["rows"] if r.get("gm") is not None]
        if len(rows) >= 2:
            hi = max(rows, key=lambda r: r["gm"])
            lo = min(rows, key=lambda r: r["gm"])
            big = max(rows, key=lambda r: abs(r["gp_delta"] or ZERO))
            add("segment_economics", big["gp_delta"],
                f"毛利率最高「{hi['name']}」{fm.pct(hi['gm'])}，最低「{lo['name']}」{fm.pct(lo['gm'])}；"
                f"毛利增量最大的是「{big['name']}」{fm.amount(big['gp_delta'], signed=True)}。",
                ["结构迁移", "定价能力差异", "规模/产能利用率", "分部口径或内部抵销"],
                ["分产品/地区收入成本表"], ["segments", "segment_mix"])
    fr = mx.m.get("finance_ratio", {})
    if fr.get("change") is not None:
        imp = (mx.g("finance_cost") or ZERO) - (mx.g("finance_cost", "prior") or ZERO)
        add("finance_swing", -imp, f"财务费用率 {fm.pct(fr.get('prior'))} → {fm.pct(fr['value'])}；财务费用同比变动 {fm.amount(imp, signed=True)}。",
            ["汇兑损益方向", "利息收入（存款规模/利率）", "有息负债变化"], ["财务费用附注", "汇率敏感性"], ["profit_flow", "ni_bridge"])
    nc = m("non_core_share")
    if nc is not None:
        add("non_core", (mx.g("pretax_income") or ZERO) * nc,
            f"非核心损益（投资、公允价值、其他收益、营业外）占利润总额 {fm.pct(nc)}；扣非/归母 {fm.pct(m('recurring_share'))}。",
            ["可持续的经营性补贴/投资回报", "一次性收益"], ["非经常性损益表", "投资收益附注（权益法对象）"], ["profit_flow", "quality"])
    for fl in mx.a.get("red_flags", []):
        if fl["status"] == "FLAG":
            add("flag:" + fl["id"], None, f"红旗筛查：{fl['zh']} = {fm.value(fl['value'], fl['unit'])}（规则：{fl['rule']}）",
                ["见对应附注"], ["相关附注"], [])
            out[-1]["severity"] = "HIGH"
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    out.sort(key=lambda x: (order[x["severity"]], -abs(x["impact"] or 0)))
    return out


def workbook_md(ld, mx, fm, ls) -> str:
    e, d = ld.data["entity"], ld.data["document"]
    lines = [f"# 分析工作底稿 · {e.get('short_name') or e.get('name')} {d.get('period_label', '')}", "",
             "> 机器从账本逐元计算的**线索**，不是结论。每条 HIGH 线索必须在 analysis.json 的 `workbook_review` 中处置：thesis / support / defer / immaterial（后三者写理由）。", "",
             "## 一、主要数字", "", f"| 指标 | 本期 | 比较期 | 变动 |", "|---|---:|---:|---:|"]
    for mid in ["revenue_yoy", "gross_margin", "operating_margin", "ni_parent_yoy", "ni_recurring_parent_yoy", "cfo_to_ni", "roe", "roic", "ccc", "net_cash"]:
        r = mx.m.get(mid)
        if not r:
            continue
        u = r["unit"]
        ch = fm.value(r.get("change"), "pp" if u == "pct" else u, signed=True) if r.get("change") is not None else ""
        lines.append(f"| {r['zh']} | {fm.value(r['value'], u)} | {fm.value(r.get('prior'), u) if r.get('prior') is not None else '—'} | {ch} |")
    lines += ["", "## 二、按重大性排序的研究张力", ""]
    for i, l in enumerate(ls, 1):
        lines += [f"### {i}. `{l['id']}` · {l['severity']}" + (f" · 影响 {fm.amount(l['impact'], signed=True)}" if l["impact"] is not None else ""), "",
                  l["text"], "", "- 竞争解释：" + "；".join(l["competing_explanations"]),
                  "- 回读原文：" + "；".join(l["read_in_filing"]), "- 候选图：" + "、".join(l["exhibits"] or ["—"]), ""]
    av = exhibits.available(ld, mx, fm)
    lines += ["## 三、可用图表（数据支持）", ""]
    for k, why in av.items():
        lines.append(f"- {'✅' if why is None else '⛔'} `{k}`" + (f" — {why}" if why else ""))
    return "\n".join(lines)


def scaffold(ld, mx, fm, ls) -> dict:
    """Default analysis spec - structure decided by data availability and report type."""
    av = exhibits.available(ld, mx, fm)
    ok = lambda k: av.get(k) is None  # noqa: E731
    zh = ld.lang == "zh"
    T = "TODO"
    ex = lambda eid, **kw: {"type": "exhibit", "exhibit": eid, "title": T + "（以问号结尾的问题）", "takeaway": T,  # noqa: E731
                            "read": T, "counter": T, **kw}
    secs = [{"id": "profit", "kicker": "01 · 利润形成" if zh else "01 · Earnings", "title": T, "summary": T,
             "blocks": [ex("profit_flow", required=True)] + ([ex("ni_bridge")] if ok("ni_bridge") else [])}]
    b2 = [ex(k) for k in ("segments", "gp_bridge", "margins") if ok(k)]
    if b2:
        secs.append({"id": "margin", "kicker": "02 · 毛利与结构" if zh else "02 · Margins & mix", "title": T, "summary": T, "blocks": b2})
    b3 = [ex(k) for k in ("quality", "cfo_bridge", "cash_bridge") if ok(k)]
    secs.append({"id": "cash", "kicker": "03 · 利润质量与现金" if zh else "03 · Quality & cash", "title": T, "summary": T, "blocks": b3})
    b4 = [ex(k) for k in ("wc_changes", "components", "ccc", "balance_structure") if ok(k)]
    if b4:
        secs.append({"id": "capital", "kicker": "04 · 营运资本与资产负债" if zh else "04 · Capital", "title": T, "summary": T, "blocks": b4})
    return {
        "schema": "finkit.analysis.v1", "language": ld.lang, "title": T, "dek": T,
        "kpis": [{"label": ld.label("revenue"), "value": "{{f:revenue}}", "note": "同比 {{m:revenue_yoy|signed}}"},
                 {"label": "毛利率" if zh else "Gross margin", "value": "{{m:gross_margin}}", "note": "{{m:gross_margin.change}}"},
                 {"label": ld.label("ni_parent"), "value": "{{f:ni_parent}}", "note": "同比 {{m:ni_parent_yoy|signed}}"},
                 {"label": "经营现金/净利润" if zh else "CFO / NI", "value": "{{m:cfo_to_ni}}", "note": "上期 {{m:cfo_to_ni.prior}}"}],
        "thesis": {"claim": T, "mechanism": T, "evidence": [T], "alternative": T, "falsifier": T},
        "key_points": [T, T, T],
        "workbook_review": [{"lead": l["id"], "decision": T, "reason": ""} for l in ls if l["severity"] == "HIGH"],
        "sections": secs,
        "scorecard": {"include": True, "comments": {}},
        "red_flags": {"include": True, "comments": {fl["id"]: T for fl in mx.a["red_flags"] if fl["status"] in ("FLAG", "WATCH")}},
        "valuation": {"include": True},
        "watchlist": [{"item": T, "threshold": T, "why": T}] * 3,
        "notes_review": [{"topic": t, "finding": T, "page": ""} for t in
                         (["收入确认", "应收与信用减值", "存货与跌价", "非经常性损益", "现金受限与有息负债", "关联方/担保"] if zh else
                          ["Revenue recognition", "Receivables & ECL", "Inventory", "Non-recurring items", "Restricted cash & debt", "Related parties"])],
        "limitations": [T],
    }


def write(ld_path, out_dir):
    from pathlib import Path
    ld = Ledger.load(ld_path)
    mx = Metrics(ld)
    fm = Fmt(ld.lang, ld.currency, ld.get("revenue"))
    ls = leads(ld, mx, fm)
    out = Path(out_dir)
    (out / "workbook.md").write_text(workbook_md(ld, mx, fm, ls), encoding="utf-8")
    (out / "workbook.json").write_text(json.dumps(ls, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    draft = scaffold(ld, mx, fm, ls)
    (out / "analysis.draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")
    return ls
