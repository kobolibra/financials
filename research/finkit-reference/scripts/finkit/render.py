"""Render ledger + metrics + analysis spec into one self-contained HTML report.

The analyst writes words; numbers come from macros so every figure in the text
is traceable to a ledger fact or a computed metric:

    {{f:revenue}}            current-period fact, formatted amount
    {{f:inventory@bs_prior}} fact at another role/period label
    {{m:gross_margin}}       metric value (unit-aware)
    {{m:gross_margin.prior}} / {{m:gross_margin.change}}  (pp for ratios)
    {{a:gp_decomp.scale}}    structured analysis value (amounts)
    {{d:inventory}}          change: stock bs_cur − bs_prior, flow cur − prior
    {{g:inventory}}          growth on the same basis (undefined when base ≤ 0)
    {{v:pe_ttm}}             valuation output;  {{p:revenue}} -> page ref
    modifiers: |abs  |signed  |pct (force percent)  |x (multiple)
"""
from __future__ import annotations

import datetime as _dt
import html
import json
import re
from decimal import Decimal
from pathlib import Path

from . import checks, exhibits, metrics, taxonomy
from .fmt import Fmt
from .ledger import Ledger, D

HERE = Path(__file__).resolve().parent
CSS = (HERE.parent.parent / "templates" / "report.css")
MACRO = re.compile(r"\{\{([fmavpdgr]):([A-Za-z0-9_.@/\-\[\]]+)(?:\|([a-z]+))?\}\}")

I18N = {
    "zh": {"fig": "图", "read": "读图", "counter": "反证与边界", "src": "来源", "page": "原文页", "unit": "单位",
           "data": "核对原始数据与计算口径", "export": "导出 SVG", "thesis": "核心判断", "claim": "判断",
           "mech": "机制", "evidence": "证据", "alt": "最强替代解释", "fals": "证伪条件", "points": "关键结论",
           "score": "财务体检", "scoresub": "按七个维度对照上年同期；比率口径见附录。",
           "dupont": "ROE 杜邦拆解", "flags": "红旗信号扫描", "flagsub": "机器筛查给出“该去哪里看”，结论以附注核验为准。",
           "val": "估值与情景", "watch": "下一次披露检验", "lim": "研究边界与未核验事项", "notes": "重大附注核验",
           "app": "附录", "is": "利润表（合并）", "bs": "资产负债表（合并）", "cf": "现金流量表（合并）",
           "tie": "勾稽与校验结果", "defs": "指标定义", "doc": "来源文件", "item": "项目", "cur": "本期", "prior": "比较期",
           "chg": "变动", "status": "状态", "na": "无法计算", "ok": "正常", "watch_s": "关注", "flag_s": "红旗",
           "na_s": "不适用", "toc_take": "结论", "metric": "指标", "value": "数值", "rule": "规则", "comment": "分析",
           "why": "为什么重要", "threshold": "阈值/观察口径", "topic": "主题", "finding": "核验结论",
           "generated": "生成", "disclaimer": "本报告由公开披露数据自动计算并经分析师撰写，不构成投资建议。会计归因不等于经济因果；未核验事项已在文中列明。"},
    "en": {"fig": "Figure", "read": "How to read", "counter": "Counterpoint & limits", "src": "Source", "page": "p.",
           "unit": "Unit", "data": "Data & calculation basis", "export": "Export SVG", "thesis": "Core thesis",
           "claim": "Thesis", "mech": "Mechanism", "evidence": "Evidence", "alt": "Best alternative", "fals": "Falsifier",
           "points": "Key takeaways", "score": "Financial health check", "scoresub": "Seven dimensions vs the comparative period; definitions in the appendix.",
           "dupont": "ROE DuPont", "flags": "Red-flag screen", "flagsub": "Screens tell you where to look; conclusions rest on the notes.",
           "val": "Valuation & scenarios", "watch": "What would change the view", "lim": "Limits & unverified items",
           "notes": "Notes review", "app": "Appendix", "is": "Income statement (consolidated)",
           "bs": "Balance sheet (consolidated)", "cf": "Cash flow statement (consolidated)", "tie": "Tie-out checks",
           "defs": "Metric definitions", "doc": "Source document", "item": "Item", "cur": "Current", "prior": "Comparative",
           "chg": "Change", "status": "Status", "na": "n/a", "ok": "OK", "watch_s": "Watch", "flag_s": "Flag", "na_s": "n/a",
           "toc_take": "Takeaways", "metric": "Metric", "value": "Value", "rule": "Rule", "comment": "Analysis",
           "why": "Why it matters", "threshold": "Threshold", "topic": "Topic", "finding": "Finding", "generated": "Generated",
           "disclaimer": "Computed from public disclosures and written by an analyst; not investment advice. Accounting attribution is not economic causality."},
}
GROUPS = [("growth", "增长", "Growth"), ("margin", "盈利能力", "Profitability"), ("quality", "利润质量", "Earnings quality"),
          ("cash", "现金质量", "Cash quality"), ("wc", "营运资本", "Working capital"), ("returns", "资本回报", "Returns"),
          ("balance", "资本结构与偿债", "Balance sheet")]
SCORE_DEFAULT = ["revenue_yoy", "ni_parent_yoy", "ni_recurring_parent_yoy", "gross_margin", "operating_margin",
                 "parent_margin", "opex_ratio", "recurring_share", "non_core_share", "tax_rate", "minority_share",
                 "cfo_to_ni", "fcf", "cash_sales_ratio", "capex_to_da", "accruals_ratio", "dso", "dio", "dpo", "ccc",
                 "roe", "roic", "dupont_turnover", "interest_bearing_debt", "net_cash", "debt_to_assets",
                 "current_ratio", "interest_cover"]


class RenderError(ValueError):
    pass


class Report:
    def __init__(self, ld: Ledger, analysis: dict):
        self.ld = ld
        self.an = analysis
        self.lang = analysis.get("language", ld.lang)
        self.t = I18N["zh" if self.lang == "zh" else "en"]
        self.mx = metrics.Metrics(ld)
        self.fm = Fmt(self.lang, ld.currency, ld.get("revenue") or ld.get("total_assets", "bs_cur"))
        self.checks = checks.run(ld)
        self.fig_no = 0
        self.unresolved: list[str] = []
        self.used_pages: set = set()
        self.exhibit_log: list[dict] = []
        sc = (analysis.get("valuation") or {}).get("scenarios")
        self.scen = metrics.scenarios(self.mx, sc) if sc else None

    # -------------------------------------------------------------- macros
    def _macro(self, m):
        kind, ref, mod = m.group(1), m.group(2), m.group(3)
        fm = self.fm
        try:
            if kind == "f":
                key, _, role = ref.partition("@")
                v = self.ld.get(key, role or "cur")
                if v is None and key in ("gross_profit", "da"):
                    v = self.mx.g(key, role or "cur")
                if v is None:
                    raise KeyError(ref)
                pg = self.ld.page(key, role or "cur")
                if pg:
                    self.used_pages.add(pg)
                if mod == "abs":
                    v = abs(v)
                if mod == "pct":
                    return fm.pct(v)
                if mod == "num":
                    return f"{v:,.0f}"
                if mod == "x":
                    return fm.mult(v)
                if mod == "ps":
                    return fm.per_share(v)
                return fm.amount(v, signed=(mod == "signed"))
            if kind == "r":
                # ratio of two facts at one role: {{r:note.inventory_allowance/note.inventory_gross@bs_cur}}
                body, _, role = ref.partition("@")
                a_k, _, b_k = body.partition("/")
                a, b = self.ld.get(a_k, role or "cur"), self.ld.get(b_k, role or "cur")
                if a is None or not b:
                    raise KeyError(ref)
                v = a / b
                return fm.mult(v) if mod == "x" else fm.pct(v)
            if kind in ("d", "g"):
                # d: change (stock: bs_cur − bs_prior; flow: cur − prior); g: growth rate on the same basis
                stock = self.ld.has(ref, "bs_cur")
                a, b = (self.ld.get(ref, "bs_cur"), self.ld.get(ref, "bs_prior")) if stock else \
                       (self.ld.get(ref, "cur"), self.ld.get(ref, "prior"))
                if a is None or b is None:
                    raise KeyError(ref)
                for r_ in (("bs_cur", "bs_prior") if stock else ("cur", "prior")):
                    if self.ld.page(ref, r_):
                        self.used_pages.add(self.ld.page(ref, r_))
                if kind == "g":
                    if b <= 0:
                        raise KeyError(ref + " (base ≤ 0: growth undefined)")
                    v = a / b - 1
                    return fm.pct(abs(v) if mod == "abs" else v, signed=(mod == "signed"))
                v = a - b
                return fm.amount(abs(v) if mod == "abs" else v, signed=(mod == "signed"))
            if kind == "p":
                key, _, role = ref.partition("@")
                pg = self.ld.page(key, role or "cur")
                if not pg:
                    raise KeyError(ref)
                return f"第{pg}页" if self.lang == "zh" else f"p.{pg}"
            if kind == "m":
                mid, _, field = ref.partition(".")
                rec = self.mx.m[mid]
                unit = rec["unit"]
                v = rec.get(field or "value")
                if field == "change" and unit == "pct":
                    unit = "pp"
                if v is None:
                    raise KeyError(ref + " (" + rec.get("na", "n/a") + ")")
                if mod == "abs":
                    v = abs(v)
                if mod == "pct":
                    unit = "pct"
                if mod == "x":
                    unit = "x"
                return fm.value(v, unit, signed=(mod == "signed"))
            if kind == "a":
                path = ref.split(".")
                obj = self.mx.a
                for p in path:
                    obj = obj[int(p)] if isinstance(obj, list) else obj[p]
                v = Decimal(obj)
                if mod == "abs":
                    v = abs(v)
                if mod == "pct" or path[-1] in ("gm", "gm_prior"):
                    return fm.pct(v, signed=(mod == "signed"))
                return fm.amount(v, signed=(mod == "signed"))
            if kind == "v":
                src = dict(self.mx.a.get("valuation") or {})
                if self.scen:
                    src.update({"scen_" + k: v for k, v in self.scen.items() if not isinstance(v, list)})
                v = src.get(ref)
                if v is None:
                    raise KeyError(ref)
                v = Decimal(v)
                if ref.startswith(("pe", "ps", "ev_", "pb")):
                    return fm.mult(v, 1)
                if "yield" in ref or "upside" in ref:
                    return fm.pct(v, signed="upside" in ref)
                if ref in ("price", "scen_prob_weighted_value", "eps_ttm"):
                    return fm.per_share(v)
                return fm.amount(v)
        except (KeyError, IndexError, TypeError) as e:
            self.unresolved.append(f"{m.group(0)} → {e}")
            return f'<span class="unresolved">⟦{html.escape(m.group(0))}⟧</span>'
        return m.group(0)

    def txt(self, s: str | None) -> str:
        """Inline text: escape, macros, **bold**."""
        if not s:
            return ""
        out = html.escape(str(s), quote=False)
        out = MACRO.sub(self._macro, out)
        out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
        return out

    def md(self, s: str | None) -> str:
        if not s:
            return ""
        blocks, out = re.split(r"\n\s*\n", str(s).strip()), []
        for b in blocks:
            lines = b.strip().split("\n")
            if all(l.strip().startswith(("- ", "• ")) for l in lines):
                out.append("<ul>" + "".join(f"<li>{self.txt(l.strip()[2:])}</li>" for l in lines) + "</ul>")
            else:
                out.append(f"<p>{self.txt(' '.join(l.strip() for l in lines))}</p>")
        return "".join(out)

    # -------------------------------------------------------------- pieces
    def masthead(self):
        e, d = self.ld.data["entity"], self.ld.data["document"]
        eb = [e.get("short_name") or e.get("name"), f"{e.get('ticker', '')}{('.' + e['exchange']) if e.get('exchange') else ''}",
              d.get("period_label", ""), e.get("standard", ""), d.get("audit") or ""]
        eb = "".join(f"<span>{html.escape(str(x))}</span>" for x in eb if x)
        kp = []
        for k in self.an.get("kpis", [])[:6]:
            note = self.txt(k.get("note", ""))
            cls = ""
            if k.get("tone") in ("up", "down"):
                cls = k["tone"]
            kp.append(f'<div class="kpi"><div class="k-l">{self.txt(k["label"])}</div>'
                      f'<div class="k-v">{self.txt(k["value"])}</div><div class="k-n {cls}">{note}</div></div>')
        meta = self.txt(self.an.get("meta", ""))
        return (f'<header class="mast"><div class="wrap"><div class="eyebrow">{eb}</div>'
                f'<h1>{self.txt(self.an["title"])}</h1><p class="dek">{self.txt(self.an.get("dek", ""))}</p>'
                f'<div class="kpis" style="grid-template-columns:repeat({max(len(kp), 1)},1fr)">{"".join(kp)}</div>'
                + (f'<div class="meta">{meta}</div>' if meta else "") + "</div></header>")

    def takeaways(self):
        th = self.an.get("thesis") or {}
        t = self.t
        rows = []
        for key, lab in (("mechanism", t["mech"]), ("evidence", t["evidence"]), ("alternative", t["alt"]),
                         ("falsifier", t["fals"])):
            v = th.get(key)
            if isinstance(v, list):
                v = "；".join(v) if self.lang == "zh" else "; ".join(v)
            if v:
                rows.append(f"<dt>{lab}</dt><dd>{self.txt(v)}</dd>")
        pts = "".join(f"<li>{self.txt(p)}</li>" for p in self.an.get("key_points", []))
        return (f'<div class="wrap" id="takeaways"><div class="take"><div class="thesis"><div class="kicker">{t["thesis"]}</div>'
                f'<h2>{self.txt(th.get("claim", ""))}</h2><dl>{"".join(rows)}</dl></div>'
                f'<div class="points"><h3>{t["points"]}</h3><ol>{pts}</ol></div></div></div>')

    def toc(self):
        items = [("takeaways", self.t["toc_take"])]
        for s in self.an.get("sections", []):
            items.append((s["id"], s.get("nav") or s["title"]))
        for key, lab in (("scorecard", self.t["score"]), ("flags", self.t["flags"]), ("valuation", self.t["val"]),
                         ("watch", self.t["watch"]), ("appendix", self.t["app"])):
            if self._module_on(key):
                items.append((key, lab))
        links = "".join(f'<a href="#{i}">{html.escape(self._plain(l))}</a>' for i, l in items)
        return f'<nav class="toc"><div class="wrap">{links}</div></nav>'

    def _plain(self, s):
        return re.sub(r"<[^>]+>", "", self.txt(s))

    def _module_on(self, key):
        spec = {"scorecard": "scorecard", "flags": "red_flags", "valuation": "valuation", "watch": "watchlist",
                "appendix": "appendix"}[key]
        v = self.an.get(spec, {} if key != "watch" else [])
        if key == "watch":
            return bool(v)
        return v is None or v == {} or (isinstance(v, dict) and v.get("include", True))

    def figure(self, b):
        t = self.t
        try:
            ex = exhibits.build(b["exhibit"], self.ld, self.mx, self.fm, b.get("params"))
        except exhibits.ExhibitUnavailable as e:
            self.exhibit_log.append({"exhibit": b["exhibit"], "status": "UNAVAILABLE", "reason": str(e)})
            if b.get("required"):
                raise RenderError(f"required exhibit {b['exhibit']} unavailable: {e}")
            return f'<div class="na-box">{html.escape(b.get("title", b["exhibit"]))} — {html.escape(str(e))}</div>'
        self.fig_no += 1
        n = self.fig_no
        self.used_pages.update(ex.get("pages") or [])
        self.exhibit_log.append({"exhibit": b["exhibit"], "status": "OK", "kind": ex["kind"], "n": n,
                                 "fallback_reason": ex.get("fallback_reason")})
        v = ex["variants"]
        pages = ex.get("pages") or []
        pg = (f'{t["page"]} ' + ", ".join(str(p) for p in pages)) if pages else ""
        unit = ex.get("unit") or self.fm.unit_label()
        basis = ex.get("basis", "")
        if ex.get("fallback_reason"):
            basis = (basis + "；" if basis else "") + ("桑基图不适用（" if self.lang == "zh" else "Sankey not used (") + ex["fallback_reason"] + ")"
        src_line = " · ".join(x for x in [f'{t["src"]}：{html.escape(self.ld.data["document"].get("period_label", ""))} {pg}',
                                          f'{t["unit"]}：{html.escape(unit)}', html.escape(basis)] if x)
        head = "".join(f"<th>{html.escape(str(h))}</th>" for h in ex.get("table_head", []))
        rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in ex.get("table", []))
        rc = ""
        if b.get("read") or b.get("counter"):
            rc = (f'<div class="rc"><div><b>{t["read"]}</b>{self.txt(b.get("read", ""))}</div>'
                  f'<div class="counter"><b>{t["counter"]}</b>{self.txt(b.get("counter", ""))}</div></div>')
        return (f'<figure class="fig" id="fig-{n}" data-exhibit="{html.escape(b["exhibit"])}">'
                f'<div class="fnum">{t["fig"]} {n:02d}</div><h3>{self.txt(b.get("title", ""))}</h3>'
                f'<p class="tk">{self.txt(b.get("takeaway", ""))}</p>'
                f'<div class="plot v-desk">{v["desk"]}</div><div class="plot v-tab">{v["tab"]}</div>'
                f'<div class="plot v-mob">{v["mob"]}</div>{rc}'
                f'<div class="src"><span>{src_line}</span><button type="button" onclick="exportSvg(this)">{t["export"]}</button></div>'
                f'<details><summary>{t["data"]}</summary><div class="tw"><table><thead><tr>{head}</tr></thead>'
                f'<tbody>{rows}</tbody></table></div></details></figure>')

    def section(self, s):
        parts = [f'<section class="chap wrap" id="{html.escape(s["id"])}"><div class="kicker">{self.txt(s.get("kicker", ""))}</div>'
                 f'<h2 class="ct">{self.txt(s["title"])}</h2>']
        if s.get("summary"):
            parts.append(f'<p class="summary measure">{self.txt(s["summary"])}</p>')
        for b in s.get("blocks", []):
            ty = b.get("type")
            if ty == "exhibit":
                parts.append(self.figure(b))
            elif ty == "text":
                parts.append(f'<div class="prose measure">{self.md(b["md"])}</div>')
            elif ty == "callout":
                parts.append(f'<aside class="callout"><h4>{self.txt(b.get("title", ""))}</h4><div class="prose">{self.md(b["md"])}</div></aside>')
            else:
                raise RenderError(f"unknown block type {ty!r} in section {s['id']}")
        parts.append("</section>")
        return "".join(parts)

    # ------------------------------------------------------------- modules
    def scorecard(self):
        spec = self.an.get("scorecard") or {}
        if spec.get("include") is False:
            return ""
        t, zh = self.t, self.lang == "zh"
        ids = spec.get("metrics") or SCORE_DEFAULT
        comments = spec.get("comments", {})
        rows = []
        for gid, gzh, gen in GROUPS:
            grp = [self.mx.m[i] for i in ids if i in self.mx.m and self.mx.m[i]["group"] == gid]
            if not grp:
                continue
            rows.append(f'<tr class="grp"><td colspan="5">{gzh if zh else gen}</td></tr>')
            for m in grp:
                u = m["unit"]
                cur = self.fm.value(m["value"], u) if m["value"] is not None else f'<span title="{html.escape(m.get("na", ""))}">—</span>'
                pr = self.fm.value(m.get("prior"), u) if m.get("prior") is not None else "—"
                ch, cls = "—", ""
                if m.get("change") is not None:
                    cu = "pp" if u == "pct" else u
                    ch = self.fm.value(m["change"], cu, signed=True)
                    good = m["change"] > 0 if m.get("higher_is") == "better" else m["change"] < 0 if m.get("higher_is") == "lower" else None
                    cls = "pos" if good else "neg" if good is False else ""
                ann = " *" if m.get("annualized") else ""
                rows.append(f'<tr><td>{html.escape(m["zh" if zh else "en"])}{ann}</td><td>{cur}</td><td>{pr}</td>'
                            f'<td class="{cls}">{ch}</td><td style="text-align:left;white-space:normal;color:var(--ink2)">{self.txt(comments.get(m["id"], ""))}</td></tr>')
        m = self.mx.m
        dp = ""
        if m["roe_total"]["value"] is not None:
            fmv = self.fm.value
            dp = (f'<h3 class="sub" style="font-family:var(--serif);font-size:20px;margin:26px 0 10px">{t["dupont"]}</h3><div class="dupont">'
                  f'<div class="dp"><div class="l">{"净利率" if zh else "Net margin"}</div><div class="v">{fmv(m["dupont_margin"]["value"], "pct")}</div><div class="s">{"净利润/收入" if zh else "NI / revenue"}</div></div><div class="op">×</div>'
                  f'<div class="dp"><div class="l">{"资产周转" if zh else "Asset turnover"}</div><div class="v">{fmv(m["dupont_turnover"]["value"], "x")}</div><div class="s">{"年化收入/平均总资产" if zh else "annualised"}</div></div><div class="op">×</div>'
                  f'<div class="dp"><div class="l">{"权益乘数" if zh else "Equity multiplier"}</div><div class="v">{fmv(m["dupont_leverage"]["value"], "x")}</div><div class="s">{"平均总资产/平均权益" if zh else "avg assets / avg equity"}</div></div><div class="op">=</div>'
                  f'<div class="dp res"><div class="l">ROE{"（全部权益，年化）" if zh else " (annualised)"}</div><div class="v">{fmv(m["roe_total"]["value"], "pct")}</div><div class="s">ROIC {fmv(m["roic"]["value"], "pct")}</div></div></div>')
        note = ("* 年化：中期数据 × 12/月数；平均余额取期初与期末。" if zh else "* annualised: interim × 12/months; averages of opening and closing balances.")
        intro = self.txt(spec.get("intro", "")) or t["scoresub"]
        return (f'<section class="chap wrap" id="scorecard"><div class="kicker">{"Scorecard"}</div><h2 class="ct">{t["score"]}</h2>'
                f'<p class="summary measure">{intro}</p>{dp}<div class="tw"><table><thead><tr><th>{t["metric"]}</th><th>{t["cur"]}</th><th>{t["prior"]}</th>'
                f'<th>{t["chg"]}</th><th style="text-align:left">{t["comment"]}</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
                f'<p style="font-size:12px;color:var(--ink3)">{note}</p></section>')

    def flags(self):
        spec = self.an.get("red_flags") or {}
        if spec.get("include") is False:
            return ""
        t, zh = self.t, self.lang == "zh"
        lab = {"OK": t["ok"], "WATCH": t["watch_s"], "FLAG": t["flag_s"], "NA": t["na_s"]}
        cards = []
        order = {"FLAG": 0, "WATCH": 1, "OK": 2, "NA": 3}
        for fl in sorted(self.mx.a["red_flags"], key=lambda x: order[x["status"]]):
            v = self.fm.value(fl["value"], fl["unit"], signed=fl["unit"] == "pp") if fl["value"] is not None else "—"
            c = spec.get("comments", {}).get(fl["id"], "")
            cards.append(f'<div class="flag {fl["status"]}"><div class="h"><span>{html.escape(fl["zh" if zh else "en"])}</span>'
                         f'<span class="st">{lab[fl["status"]]}</span></div><div class="v">{v}</div>'
                         f'<div class="r">{html.escape(fl["rule"])}</div>' + (f'<div class="c">{self.txt(c)}</div>' if c else "") + "</div>")
        missing = [fl["id"] for fl in self.mx.a["red_flags"] if fl["status"] in ("FLAG", "WATCH") and not spec.get("comments", {}).get(fl["id"])]
        self.flags_uncommented = missing
        return (f'<section class="chap wrap" id="flags"><div class="kicker">Forensics</div><h2 class="ct">{t["flags"]}</h2>'
                f'<p class="summary measure">{self.txt(spec.get("intro", "")) or t["flagsub"]}</p><div class="flags">{"".join(cards)}</div>'
                + (f'<div class="prose measure">{self.md(spec.get("md", ""))}</div>' if spec.get("md") else "") + "</section>")

    def valuation(self):
        spec = self.an.get("valuation") or {}
        if spec.get("include") is False:
            return ""
        t, zh, fm = self.t, self.lang == "zh", self.fm
        val = self.mx.a.get("valuation", {})
        parts = [f'<section class="chap wrap" id="valuation"><div class="kicker">Valuation</div><h2 class="ct">{t["val"]}</h2>']
        if spec.get("summary"):
            parts.append(f'<p class="summary measure">{self.txt(spec["summary"])}</p>')
        if not val.get("available"):
            parts.append(f'<div class="na-box">{"未提供带日期的市场价格与股本，估值倍数不计算（不臆造）。" if zh else "No dated market price/share count supplied: multiples not computed."}'
                         f' <code>{html.escape(val.get("reason", ""))}</code></div>')
        else:
            rows = [("股价" if zh else "Price", fm.per_share(val["price"])), ("总市值" if zh else "Market cap", fm.amount(val["market_cap"])),
                    ("企业价值 EV" if zh else "EV", fm.amount(val["ev"])),
                    ("P/E（TTM）" if zh else "P/E (TTM)", fm.mult(val.get("pe_ttm"), 1)),
                    ("P/E（扣非 TTM）" if zh else "P/E recurring", fm.mult(val.get("pe_recurring_ttm"), 1)),
                    ("P/B", fm.mult(val.get("pb"), 2)), ("EV/Sales（TTM）", fm.mult(val.get("ev_sales_ttm"), 2)),
                    ("FCF 收益率（TTM）" if zh else "FCF yield (TTM)", fm.pct(val.get("fcf_yield_ttm")))]
            if val.get("dividend_yield") is not None:
                rows.append(("股息率" if zh else "Dividend yield", fm.pct(val["dividend_yield"])))
            body = "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in rows)
            parts.append(f'<div class="tw" style="max-width:520px"><table><tbody>{body}</tbody></table></div>'
                         f'<p style="font-size:12px;color:var(--ink3)">{html.escape(str(val.get("date", "")))} · {html.escape(str(val.get("source", "")))} · TTM = {html.escape(str(val.get("ttm_basis")))}</p>')
        sc = self.scen
        if sc and sc.get("available"):
            from . import charts
            cases = sc["cases"]
            price = val.get("price") if val.get("available") else None
            if price:
                v = {name: charts.football(cases, price, w, fm.per_share, "scenarios", "valuation", self.lang)
                     for name, w in exhibits.VARIANTS.items()}
                self.fig_no += 1
                parts.append(f'<figure class="fig" id="fig-{self.fig_no}"><div class="fnum">{t["fig"]} {self.fig_no:02d}</div>'
                             f'<h3>{self.txt(spec.get("chart_title", "情景估值与现价" if zh else "Scenario values vs price"))}</h3>'
                             f'<p class="tk">{self.txt(spec.get("chart_takeaway", ""))}</p>'
                             f'<div class="plot v-desk">{v["desk"]}</div><div class="plot v-tab">{v["tab"]}</div><div class="plot v-mob">{v["mob"]}</div>'
                             f'<div class="src"><span>{"情景假设由分析师给定，计算：收入×净利率÷股本×P/E" if zh else "Analyst assumptions; value = revenue × margin ÷ shares × P/E"}</span>'
                             f'<button type="button" onclick="exportSvg(this)">{t["export"]}</button></div></figure>')
            hd = ["情景", "收入增速", "净利率", "P/E", "隐含每股价值", "相对现价", "概率", "依据"] if zh else \
                 ["Case", "Rev growth", "Net margin", "P/E", "Value/share", "vs price", "Prob.", "Rationale"]
            body = "".join(
                f'<tr><td>{html.escape(c["name"])}</td><td>{fm.pct(D(c["revenue_growth"]), True)}</td><td>{fm.pct(D(c["net_margin"]))}</td>'
                f'<td>{fm.mult(D(c["pe"]), 1)}</td><td>{fm.per_share(c["value_per_share"])}</td>'
                f'<td>{fm.pct(c.get("upside"), True) if c.get("upside") is not None else "—"}</td>'
                f'<td>{fm.pct(D(c["probability"]), places=0) if c.get("probability") else "—"}</td>'
                f'<td style="text-align:left;white-space:normal">{self.txt(c.get("rationale", ""))}</td></tr>' for c in cases)
            parts.append(f'<div class="tw"><table class="scen"><thead><tr>{"".join(f"<th>{h}</th>" for h in hd)}</tr></thead><tbody>{body}</tbody></table></div>')
            if sc.get("prob_weighted_value") is not None:
                parts.append(f'<p class="measure" style="font-size:14px">{"概率加权价值" if zh else "Probability-weighted value"}：'
                             f'<strong>{fm.per_share(sc["prob_weighted_value"])}</strong>'
                             + (f'（{fm.pct(sc.get("prob_weighted_upside"), True)}）' if sc.get("prob_weighted_upside") is not None else "") + "</p>")
        elif sc and not sc.get("available"):
            parts.append(f'<div class="na-box">{html.escape(sc.get("reason", ""))}</div>')
        if spec.get("md"):
            parts.append(f'<div class="prose measure">{self.md(spec["md"])}</div>')
        parts.append("</section>")
        return "".join(parts)

    def watchlist(self):
        w = self.an.get("watchlist") or []
        if not w:
            return ""
        t = self.t
        body = "".join(f'<tr><td>{self.txt(x.get("item", ""))}</td><td style="text-align:left;white-space:normal">{self.txt(x.get("threshold", ""))}</td>'
                       f'<td style="text-align:left;white-space:normal">{self.txt(x.get("why", ""))}</td></tr>' for x in w)
        lim = "".join(f"<li>{self.txt(x)}</li>" for x in self.an.get("limitations", []))
        notes = self.an.get("notes_review") or []
        nt = ""
        if notes:
            nb = "".join(f'<tr><td>{self.txt(n.get("topic", ""))}</td><td style="text-align:left;white-space:normal">{self.txt(n.get("finding", ""))}</td>'
                         f'<td>{html.escape(str(n.get("page", "")))}</td></tr>' for n in notes)
            nt = (f'<h3 style="font-family:var(--serif);font-size:20px;margin:30px 0 10px">{t["notes"]}</h3><div class="tw"><table class="watch"><thead><tr>'
                  f'<th>{t["topic"]}</th><th style="text-align:left">{t["finding"]}</th><th>{t["page"]}</th></tr></thead><tbody>{nb}</tbody></table></div>')
        return (f'<section class="chap wrap" id="watch"><div class="kicker">Next disclosure</div><h2 class="ct">{t["watch"]}</h2>'
                f'<div class="tw"><table class="watch"><thead><tr><th>{t["item"]}</th><th style="text-align:left">{t["threshold"]}</th>'
                f'<th style="text-align:left">{t["why"]}</th></tr></thead><tbody>{body}</tbody></table></div>{nt}'
                + (f'<h3 style="font-family:var(--serif);font-size:20px;margin:30px 0 10px">{t["lim"]}</h3><ul class="lim measure">{lim}</ul>' if lim else "")
                + "</section>")

    def statements(self):
        t, zh, fm, ld = self.t, self.lang == "zh", self.fm, self.ld
        out = []
        for st, title, roles in (("IS", t["is"], ("cur", "prior")), ("BS", t["bs"], ("bs_cur", "bs_prior")),
                                 ("CF", t["cf"], ("cur", "prior"))):
            rows = []
            for key, meta in taxonomy.T.items():
                if meta["st"] != st or not ld.has(key, roles[0]):
                    continue
                c, p = ld.get(key, roles[0]), ld.get(key, roles[1]) if roles[1] in ld.roles else None
                if p is not None and p > 0 and c is not None and st != "BS":
                    ch = fm.pct(c / p - 1, signed=True)
                elif p is not None and c is not None:
                    ch = fm.amount(c - p, signed=True)
                else:
                    ch = "—"
                rows.append(f"<tr><td>{html.escape(ld.label(key))}</td><td>{fm.amount(c, unit=False)}</td>"
                            f"<td>{fm.amount(p, unit=False)}</td><td>{ch}</td><td>{ld.page(key, roles[0]) or ''}</td></tr>")
            if rows:
                out.append(f'<h3>{title}</h3><div class="tw"><table><thead><tr><th>{t["item"]}（{fm.unit_label()}）</th>'
                           f'<th>{ld.period(roles[0])}</th><th>{ld.period(roles[1]) or ""}</th><th>{t["chg"]}</th><th>{t["page"]}</th>'
                           f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
        return "".join(out)

    def appendix(self):
        spec = self.an.get("appendix") or {}
        if spec.get("include") is False:
            return ""
        t, ld = self.t, self.ld
        ck = "".join(f'<tr><td>{html.escape(c["title"])}</td><td>{html.escape(str(c.get("period", "")))}</td>'
                     f'<td class="check-{c["status"]}">{c["status"]}</td><td>{html.escape(str(c.get("residual", c.get("reason", ""))))}</td></tr>'
                     for c in self.checks)
        defs = "".join(f'<tr><td>{html.escape(m["zh" if self.lang == "zh" else "en"])}</td><td style="text-align:left;white-space:normal;font-family:monospace;font-size:12px">'
                       f'{html.escape(m["formula"])}</td></tr>' for m in self.mx.m.values() if not m["id"].endswith("_delta"))
        d, e = ld.data["document"], ld.data["entity"]
        doc = [("文件" if self.lang == "zh" else "File", d.get("file")), ("SHA-256", d.get("sha256")),
               ("页数" if self.lang == "zh" else "Pages", d.get("pages")), ("审计" if self.lang == "zh" else "Audit", d.get("audit")),
               ("准则" if self.lang == "zh" else "Standard", e.get("standard")), ("币种" if self.lang == "zh" else "Currency", e.get("currency")),
               ("URL", d.get("url"))]
        docr = "".join(f'<tr><td>{a}</td><td style="text-align:left;white-space:normal;word-break:break-all">{html.escape(str(b))}</td></tr>' for a, b in doc if b)
        return (f'<section class="chap wrap appendix" id="appendix"><div class="kicker">Appendix</div><h2 class="ct">{t["app"]}</h2>'
                f'{self.statements()}<h3>{t["tie"]}</h3><div class="tw"><table><thead><tr><th>{t["item"]}</th><th>期间</th><th>{t["status"]}</th><th>残差/原因</th></tr></thead>'
                f'<tbody>{ck}</tbody></table></div><h3>{t["defs"]}</h3><div class="tw"><table><tbody>{defs}</tbody></table></div>'
                f'<h3>{t["doc"]}</h3><div class="tw"><table><tbody>{docr}</tbody></table></div></section>')

    # -------------------------------------------------------------- page
    def html(self) -> str:
        blocking = checks.summary(self.checks)["blocking"]
        if blocking and not self.an.get("allow_failed_checks"):
            raise RenderError("tie-out checks FAIL: " + ", ".join(blocking) + " — fix the ledger first")
        body = [self.masthead(), self.toc(), self.takeaways()]
        body += [self.section(s) for s in self.an.get("sections", [])]
        body += [self.scorecard(), self.flags(), self.valuation(), self.watchlist(), self.appendix()]
        gen = _dt.date.today().isoformat()
        foot = (f'<footer><div class="wrap">{html.escape(self.t["disclaimer"])}<br>{self.t["generated"]} {gen} · finkit · '
                f'{html.escape(self.ld.data["document"].get("sha256") or "")[:16]}</div></footer>')
        css = CSS.read_text(encoding="utf-8")
        title = self._plain(self.an["title"])
        js = """function exportSvg(btn){var f=btn.closest('figure');var s=[].slice.call(f.querySelectorAll('.plot')).filter(function(p){return p.offsetParent!==null})[0].querySelector('svg');
var x=new XMLSerializer().serializeToString(s);var a=document.createElement('a');a.href=URL.createObjectURL(new Blob([x],{type:'image/svg+xml'}));
a.download=(f.id||'figure')+'.svg';a.click();}"""
        lang = "zh-CN" if self.lang == "zh" else "en"
        return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{html.escape(title)} · {html.escape(self.ld.name() or "")}</title><style>{css}</style></head><body>'
                + "".join(body) + foot + f"<script>{js}</script></body></html>")

    def manifest(self) -> dict:
        return {"unresolved_macros": self.unresolved, "exhibits": self.exhibit_log, "figures": self.fig_no,
                "pages_cited": sorted(self.used_pages), "checks": checks.summary(self.checks),
                "uncommented_flags": getattr(self, "flags_uncommented", [])}


def render(ledger_path, analysis_path, out_html):
    ld = Ledger.load(ledger_path)
    an = json.loads(Path(analysis_path).read_text(encoding="utf-8"))
    rp = Report(ld, an)
    page = rp.html()
    Path(out_html).write_text(page, encoding="utf-8")
    man = rp.manifest()
    Path(out_html).with_suffix(".manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return man
