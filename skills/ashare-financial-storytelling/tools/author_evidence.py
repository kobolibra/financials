"""Evidence for author-selected questions. Tables are identified by their economics,
not by page number. Preserve both lanes and their physical provenance for replay."""

from decimal import Decimal as D
import re
from research_capabilities import periods, pair_ok
from table_evidence import ruled, money_header
from fin_intake import squash

E = D(10**8)


def dates(issuer):
    p = periods(issuer)
    if not p:
        raise ValueError("AUTHOR_PERIOD")
    m = {"Q1": 3, "H1": 6, "9M": 9, "FY": 12}[p["flow_current"][4:]]
    return {
        kind: (
            [p[kind + "_" + side] for side in ("current", "prior")]
            if kind == "stock"
            else [p["flow_" + side][:4] + f"年1-{m}月" for side in ("current", "prior")]
        )
        for kind in ("stock", "flow")
    }


def canonical(text):
    text = re.sub("[至—–]", "-", text)
    match = re.fullmatch(r"(\d{4})年(\d+)月(\d+)日", text)
    if match:
        y, m, d = map(int, match.groups())
        return f"{y:04}-{m:02}-{d:02}"
    return text


def number(x):
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", x):
        raise ValueError("AUTHOR_AMOUNT_MISSING " + x)
    return D(x.replace(",", ""))


def sections(rows, basis):
    """New dates always terminate the previous segment, even if unrecognised."""
    current = None
    for i, row in enumerate(rows):
        name, *cells = row["text"]
        if any(re.search(r"20\d\d[年-]|本报告期|上年同期|上年度末", v) for v in cells[:1]):
            current = None
            cols = [canonical(x) for x in row["text"]]
            for kind, pair in basis.items():
                if kind == "flow" and "本报告期" in cols and "上年同期" in cols:
                    cols = [
                        pair[0] if x == "本报告期" else pair[1] if x == "上年同期" else x for x in cols
                    ]
                if not all(cols.count(k) == 1 for k in pair):
                    continue
                ix = [cols.index(k) for k in pair]
                sub = rows[i + 1] if i + 1 < len(rows) else None
                if sub and any(x in ("并表", "非并表", "集团", "本行", "合并") for x in sub["text"]):
                    if sorted(ix) != [1, 3] or len(cols) != 5:
                        raise ValueError("AUTHOR_GROUP_HEADER")
                    for j in ix:
                        if sub["text"][j : j + 2] not in (
                            ["并表", "非并表"],
                            ["集团", "本行"], ["集团", "银行"],
                            ["合并", "母公司"],
                        ):
                            raise ValueError("AUTHOR_GROUP_LANE")
                    current = (kind, ix, [row, sub], "consolidated")
                else:
                    current = (kind, ix, [row], "reported")
            continue
        if current and name:
            kind, ix, headers, scope = current
            if not all(j < len(row["text"]) for j in ix):
                raise ValueError("AUTHOR_HEADER_DRIFT")
            yield kind, scope, headers, ix, row


def extend(rows, following, issuer):
    """Only a first grid under the same running issuer and period, without a fresh heading."""
    if not following or not rows:
        return rows
    prefix, more = following[0]
    issuer_name = issuer["name"]
    period = issuer["fiscal_period"]
    report = {"Q1": "第一季度", "H1": "半年度", "9M": "第三季度", "FY": "年度"}[period[4:]]
    running = issuer_name + period[:4] + "年" + report + "报告"
    if not re.fullmatch(re.escape(running) + r"(?:全文)?\d*", prefix):
        return rows
    from table_evidence import continued

    if not more or not more[0]["text"][0] or any("项目" == x for x in more[0]["text"]):
        return rows
    result = continued(rows, [("", more)])
    if len(result) > len(rows):
        for row in more:
            if len(row["boxes"]) != len(rows[-1]["boxes"]) or any(
                not a or not b or max(abs(a[j] - b[j]) for j in (0, 2)) > 2
                for a, b in zip(rows[-1]["boxes"], row["boxes"])
            ):
                raise ValueError("AUTHOR_CONTINUATION_LANE")
    return result


def pair(l, key):
    if not pair_ok(l, key):
        raise ValueError("AUTHOR_FACT_PAIR " + key)
    return tuple(D(l["facts"][key + s]["yuan"]) for s in ("", "_prior"))


def tie(rows, totals):
    if not rows or tuple(map(sum, zip(*rows))) != tuple(totals):
        raise ValueError("AUTHOR_TOTAL_DRIFT")


def ratio(a, b, printed):
    for x, y, z in zip(a, b, printed):
        if y <= 0 or abs(100 * x / y - z) > D(".5").scaleb(z.as_tuple().exponent):
            raise ValueError("AUTHOR_RATIO_DRIFT")


def ordered(items):
    return sorted(items, key=lambda x: (-abs(x[1] - x[2]), -abs(x[1]), x[0]))


def grid(title, headers, rows, pages, axis=None):
    result = dict(title=title, labels=headers, rows=rows, pages=sorted(set(pages)))
    if axis:
        result["axis"] = axis
    return result


def changes(name, items, pages):
    return grid(
        name + " · 亿元",
        ["项目", "上期", "本期", "同比变动"],
        [[n, f"{b/E:.2f}", f"{a/E:.2f}", f"{(a-b)/E:+.2f}"] for n, a, b in ordered(items)],
        pages,
        [3],
    )


def measure(issuer, header, ix, row, unit, kind, scope):
    # Physical text and boxes are retained even when the normalized unit changes.
    data = [row["text"][i] for i in ix]
    if any(not row["boxes"][i] for i in ix):
        raise ValueError("AUTHOR_CELL_MISSING")
    if all(x.endswith("%") for x in data):
        values = [number(x[:-1]) for x in data]
        unit = {"printed": "%", "scale": "1"}
    elif unit:
        values = [number(x) * D(unit["scale"]) for x in data]
    else:
        raise ValueError("AUTHOR_UNIT_MISSING")
    return dict(
        scope=scope,
        kind=kind,
        dates=dates(issuer)[kind],
        unit=unit,
        headers=header,
        columns=ix,
        row=row,
        values=list(map(str, values)),
    )


def products(l, history, mix):
    """Join on exact labels and current amounts. Never reconstruct prior cost from a rounded rate."""
    segments = l.get("segments", [])
    if not segments or not history:
        return None
    from research_capabilities import fact_ok

    rev = pair(l, "rev")
    labels = {x["label"] for x in segments}
    if len(labels) != len(segments) or set(history) != labels:
        return None
    data = []
    for seg in segments:
        name = seg["label"]
        h = history[name]
        if (
            h["dates"] != dates(l["issuer"])["flow"]
            or h["kind"] != "flow"
            or h["scope"] not in ("reported", "consolidated")
            or h["unit"]["printed"] == "%"
            or not all(
                fact_ok(l["facts"], seg[k], "flow", l["issuer"]["fiscal_period"]) for k in ("rev", "cost")
            )
        ):
            raise ValueError("AUTHOR_PRODUCT_BASIS")
        now, old = map(D, h["values"])
        sales, cost = [D(l["facts"][seg[k]]["yuan"]) for k in ("rev", "cost")]
        if sales != now or sales <= 0:
            raise ValueError("AUTHOR_PRODUCT_SCOPE")
        data.append((name, now, old, cost, seg))
    tie([(a, b) for _, a, b, _, _ in data], rev)
    tie([(sum(x[3] for x in data),)], (pair(l, "cogs")[0],))
    data = ordered(data)
    gross = rev[0] - pair(l, "cogs")[0]
    pages = [history[n]["row"]["page"] for n in labels] + [l["facts"][x["rev"]]["page"] for x in segments]
    rows = []
    for n, a, b, c, seg in data:
        rows.append(
            [
                n,
                f"{(a-b)/E:+.2f}",
                f"{a/E:.2f}",
                f"{c/E:.2f}",
                f"{(a-c)/E:.2f}",
                f"{100*(a-c)/a:.2f}%",
                f"{100*(a-c)/gross:.2f}%" if gross > 0 else "不可比",
            ]
        )
    panel = grid(
        "产品 · 按收入变动绝对额排序（亿元）",
        ["产品", "收入增减", "收入", "成本", "毛利", "毛利率", "毛利权重"],
        rows,
        pages,
        [1],
    )
    first = data[0]
    leader = max(data, key=lambda x: x[1] - x[3])
    n, a, b, c, _ = first
    total = rev[0] - rev[1]
    fraction = f"，占净增量的{100*(a-b)/total:.2f}%" if total and 0 < (a - b) / total <= 1 else ""
    summary = f"{n}收入同比{(a-b)/E:+.2f}亿元{fraction}，本期毛利率{100*(a-c)/a:.2f}%。"
    g, x, y, z, _ = leader
    key = f"{g}收入同比{(x-y)/E:+.2f}亿元，毛利率{100*(x-z)/x:.2f}%，毛利{(x-z)/E:.2f}亿元。"
    before = (rev[1] - pair(l, "cogs")[1]) / rev[1] if rev[1] > 0 else None
    rates = {
        item["label"]: item["cells"].get("points")
        for m in mix
        if m["axis"] == "产品"
        for item in m["rows"]
    }
    extra = ""
    if rates.get(n) and rates.get(g) and n != g:
        extra = f"{n}、{g}毛利率分别变动{number(rates[n].rstrip('%')):+.2f}、{number(rates[g].rstrip('%')):+.2f}个百分点。"
    if before is not None:
        extra += f"合并毛利率由{100*before:.2f}%变为{100*gross/rev[0]:.2f}%，变动{100*(gross/rev[0]-before):+.2f}个百分点。"
    return panel, dict(sales_lead=summary, gross_lead=key, mix_rates=extra), [x[-1]["rev"] for x in data]


def capital_metrics(values):
    capital, rwa = values["资本净额"], values["风险加权资产"]
    ratio(capital, rwa, values["资本充足率"])
    for label in ("核心一级资本", "一级资本"):
        if label + "净额" in values and label + "充足率" in values:
            ratio(values[label + "净额"], rwa, values[label + "充足率"])
    risks = ["信用风险加权资产", "市场风险加权资产", "操作风险加权资产"]
    if all(n in values for n in risks):
        tie([values[n] for n in risks], rwa)
    if capital[1] <= 0:
        raise ValueError("AUTHOR_CAPITAL_BASE")
    return [100 * (a / b - 1) for a, b in (capital, rwa)]


def build(doc, l):
    from economic_evidence import paired_note
    from economic_tables import operating_mix

    issuer = l["issuer"]
    basis = dates(issuer)
    bank = issuer["statement_format"] == "bank"
    panels, quotes, trace = {}, {}, {}
    import income_components

    parts = income_components.discover(doc, l)
    for part in parts.values():
        part["dates"] = basis["flow"]
    if l.get("source_review"):
        import source_review
        source_review.replay(doc,l)
        trace["source_map"]=l["source_review"]
        source_review.render(l["source_review"],l,panels,quotes)
    history = {}
    labels = {
        seg["label"] for seg in l.get("segments", []) if seg.get("dimension") == "disclosed_product_axis"
    }
    control = {
        "stock": {"拨备覆盖率", "不良贷款率", "贷款拨备率"},
        "flow": {"资产利润率（年化）", "总资产收益率", "成本收入比", "加权平均净资产收益率"},
    }
    cap = {
        "资本净额",
        "风险加权资产",
        "核心一级资本净额",
        "一级资本净额",
        "资本充足率",
        "核心一级资本充足率",
        "一级资本充足率",
        "信用风险加权资产",
        "市场风险加权资产",
        "操作风险加权资产",
    }

    def save(group, name, obj):
        if name in trace.setdefault(group, {}):
            raise ValueError("AUTHOR_AMBIGUOUS " + name)
        trace[group][name] = obj

    cache = {}

    def tables(i):
        if i not in cache:
            cache[i] = ruled(doc[i])
        return cache[i]

    for i, pg in enumerate(doc):
        flat = squash(pg.get_text())
        if not any(
            k in flat
            for k in (
                "营业收入构成",
                "分产品",
                "分业务",
                "财务费用",
                "变动原因",
                "变动主要原因",
                "风险加权资产",
                "资本净额",
                "拨备覆盖率",
                "成本收入比",
                "资产利润率",
            )
        ):
            continue
        for pre, rows in tables(i):
            if re.search("母公司口径|本行单体|本行口径|母公司报表|外币", pre[-90:]):
                continue
            unit = money_header(pre)
            # Merged rule cells may cover multiple rows. The selected physical
            # row map has already been checked for this exact stock table.
            if l.get("source_review") and source_review.mapped_grid(
                l["source_review"], i + 1, rows
            ):
                continue
            if (
                bank
                and unit
                and any("并表" in x["text"] or "集团" in x["text"] for x in rows[:2])
                and i + 1 < len(doc)
            ):
                rows = extend(rows, tables(i + 1), issuer)
            axis = None
            segment = None
            for kind, scope, headers, ix, row in sections(rows, basis):
                if headers[0] is not segment:
                    axis = None
                    segment = headers[0]
                cells = row["text"]
                name = cells[0].removeprefix("其中：")
                if not any(cells[1:]) and name.startswith("分"):
                    axis = name
                    continue
                if bank and scope == "consolidated" and name in cap:
                    if kind != "stock" or not unit:
                        raise ValueError("AUTHOR_CAPITAL_HEADER")
                    v = measure(issuer, headers, ix, row, unit, kind, scope)
                    if ("率" in name) != (v["unit"]["printed"] == "%"):
                        raise ValueError("AUTHOR_CAPITAL_UNIT")
                    save("capital", name, v)
                if (
                    bank
                    and name in control[kind]
                    and scope == "reported"
                    and all(cells[j].endswith("%") for j in ix)
                ):
                    save(kind, name, measure(issuer, headers, ix, row, unit, kind, scope))
                if (
                    not bank
                    and unit
                    and labels
                    and axis in ("分产品", "分产品或服务", "分业务")
                    and kind == "flow"
                    and name in labels
                ):
                    if name in history:
                        raise ValueError("AUTHOR_PRODUCT_DUPLICATE")
                    history[name] = measure(issuer, headers, ix, row, unit, kind, scope)
                if kind == "flow" and "原因" in headers[0]["text"][-1] and cells[-1]:
                    if (
                        unit
                        and any(x["name"] == name for x in parts.values())
                        and not re.search(r"(?<!归属于)母公司|非并表口径|本行口径", pre[-90:])
                        and row["boxes"][-1]
                        and cells[-1] not in ("-", "—")
                    ):
                        income_components.match_reason(
                            parts, name, measure(issuer, headers, ix, row, unit, kind, scope)
                        )
                    key = {
                        "财务费用": "finance",
                        "信用减值损失": "credit_impairment",
                        "经营活动产生的现金流量净额": "cfo",
                    }.get(name)
                    if not key or not pair_ok(l, key):
                        continue
                    # Some MD&A grids omit a unit. Require an exact two-cell match before citing prose.
                    v = measure(
                        issuer,
                        headers,
                        ix,
                        row,
                        unit or {"scale": "1", "printed": "双期原元匹配"},
                        kind,
                        scope,
                    )
                    vals = tuple(map(D, v["values"]))
                    if vals == pair(l, key) or (
                        key == "credit_impairment" and tuple(-x for x in vals) == pair(l, key)
                    ):
                        save("explanation", key, v)
                        quotes[key + "_reason"] = f"第{i+1}页管理层解释为“{cells[-1]}”。"

    if parts:
        trace["components"] = parts
        income_components.exhibits(parts, panels, quotes)

    def amounts(group):
        return {k: tuple(map(D, x["values"])) for k, x in trace.get(group, {}).items()}

    def pages(group):
        return sorted(
            {x["row"]["page"] for x in trace[group].values()}
            | {x["headers"][0]["page"] for x in trace[group].values()}
        )

    def pct(group, names, kind, label):
        data = amounts(group)
        rows = [[k, f"{b}%", f"{a}%", f"{a-b:+.2f}"] for k, (a, b) in data.items() if k in names]
        if rows:
            panels[label] = grid(
                label, ["指标", *basis[kind][::-1], "变化（百分点）"], rows, pages(group), [1, 2]
            )
            quotes[{"flow": "returns", "stock": "quality", "capital": "buffer"}[group]] = (
                "，".join(f"{k}由{b}变为{a}" for k, b, a, _ in rows) + "。"
            )

    if bank:
        pct("flow", control["flow"], "flow", "经营效率")
        pct("stock", control["stock"], "stock", "资产质量")
        data = amounts("capital")
        pct("capital", [n for n in cap if n.endswith("率")], "stock", "并表资本充足率")
        if {"资本净额", "风险加权资产", "资本充足率"} <= data.keys():
            growth = capital_metrics(data)
            quotes["capital_growth"] = (
                f"较上年末，资本净额增长{growth[0]:.2f}%，风险加权资产增长{growth[1]:.2f}%。"
            )
            panels["资本占用"] = grid(
                "并表资本与风险加权资产 · 亿元",
                ["项目", *basis["stock"][::-1], "变动"],
                [
                    [k, f"{b/E:.2f}", f"{a/E:.2f}", f"{(a-b)/E:+.2f}"]
                    for k, (a, b) in data.items()
                    if not k.endswith("率")
                ],
                pages("capital"),
                [1, 2],
            )
            if "信用风险加权资产" in data:
                quotes["credit_rwa"] = (
                    f"信用风险加权资产增加{(data['信用风险加权资产'][0]-data['信用风险加权资产'][1])/E:.2f}亿元，风险加权资产合计变动{(data['风险加权资产'][0]-data['风险加权资产'][1])/E:+.2f}亿元。"
                )
    else:
        mixes = operating_mix(doc, l)
        if "利润结构" in panels and source_review.same_margin(l["source_review"], mixes):
            # The full operating table already shows cost and the change in points.
            del panels["利润结构"]
        part = products(l, history, mixes)
        if part:
            panels["产品经济性"], words, order = part
            trace["products"] = history
            trace["order"] = order
            quotes.update(words)
        note = paired_note(doc, l, "finance", "财务费用", sparse=True)
        if note:
            start, end, items, evidence, u = note
            f = pair(l, "finance")
            if items and all(a is not None and b is not None for _, a, b in items):
                tie([(a, b) for _, a, b in items], f)
                trace["finance"] = dict(
                    unit=u, rows=evidence, dates=basis["flow"], scope="consolidated", parent="finance"
                )
                n, a, b = ordered(items)[0]
                change = f[0] - f[1]
                share = f"，占费用增量的{100*(a-b)/change:.2f}%" if 0 < a - b <= change else ""
                quotes["expense_driver"] = (
                    f"财务费用中的{n}从{b/E:.4f}亿元变为{a/E:.4f}亿元，同比{(a-b)/E:+.4f}亿元{share}。"
                )
                quotes["expense_total"] = (
                    f"财务费用同比{change/E:+.4f}亿元，对营业利润贡献{-change/E:+.4f}亿元。"
                )
                panels["费用拆解"] = changes(
                    "财务费用明细 · 按费用方向列示", items, range(start, end + 1)
                )
    return dict(
        pdf=issuer["filing_sha256"],
        period=issuer["fiscal_period"],
        entity=issuer["name"],
        trace=trace,
        quotes=quotes,
        panels=panels,
    )
