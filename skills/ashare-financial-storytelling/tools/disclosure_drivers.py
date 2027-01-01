"""Research questions based on visible source cells, independent of available chart slots."""

from decimal import Decimal as D
import re

import research_capabilities as rc


def conflict_copy(ledger):
    from notes_extract import num

    out = []
    for issue in ledger["segment_conflicts"]:
        observed = sum(num(v["cell"]["printed"]) * D(v["unit"]) for v in issue["amounts"])
        anchor = D(ledger["facts"][issue["scope"] + "_prior"]["yuan"])
        if (
            observed != D(issue["reported"])
            or anchor != D(issue["expected"])
            or observed - anchor != D(issue["gap"])
            or observed == anchor
        ):
            raise ValueError("SEGMENT_CONFLICT_ARITHMETIC")
        pages = lambda field: "、".join(map(str, issue[field]))
        out.append(
            f"第{pages('pages')}页地区上期收入分项合计 {observed:,.2f} 元，"
            f"第{pages('corroborating_pages')}页与同口径总额 {anchor:,.2f} 元闭合，"
            f"两表相差 {abs(observed-anchor):,.2f} 元"
        )
    return "。".join(out)


def current_axes(ledger):
    """Do not infer a second period or a gross margin from a revenue-only partition."""
    facts = ledger["facts"]

    def valid(k):
        f = facts.get(k, {})
        return (
            rc.fact_ok(facts, k, "flow", ledger["issuer"]["fiscal_period"])
            and f.get("classification") == "DISCLOSED"
            and f.get("page")
            and f.get("source_sha256") == ledger["source"]["original_bytes_sha256"]
        )

    def amount(k):
        return D(facts[k]["yuan"])

    for prefix, dimension in [("region", "地区"), ("channel", "渠道")]:
        keys = sorted(k[:-4] for k in facts if re.fullmatch(prefix + r"\d+_rev", k))
        if len(keys) < 2:
            continue
        if any(
            not valid(k + "_rev")
            or not valid(k + "_cost")
            or facts[k + "_cost"]["source_row_label"] != facts[k + "_rev"]["source_row_label"]
            for k in keys
        ):
            continue
        for scope, rev, cost in [("合并", "rev", "cogs"), ("主营", "main_rev", "main_cost")]:
            if (
                valid(rev)
                and valid(cost)
                and sum(amount(k + "_rev") for k in keys) == amount(rev)
                and sum(amount(k + "_cost") for k in keys) == amount(cost)
            ):
                yield scope, dimension, keys
                break


def research(ledger, claims, segments):
    f = ledger["facts"]
    tree = dict(segments=segments, structure=[], expense=[], figures=[])
    for scope, dim, rows in current_axes(ledger):
        labels = [f[k + "_rev"]["source_row_label"] for k in rows]
        if len(set(labels)) != len(rows):
            continue
        items = [label + " [y:" + k + "_rev] / [y:" + k + "_cost]" for label, k in zip(labels, rows)]
        tree["structure"].append(
            scope
            + "口径分"
            + dim
            + "，本期收入 / 成本（亿元）分别为"
            + "，".join(items)
            + "。本期各项与总数相符，单期结构不能说明同比贡献。"
        )
    if not all(rc.pair_ok(ledger, k) for k in ("selling", "selling_payroll", "operating_profit")):
        return tree

    def delta(k):
        return D(f[k]["yuan"]) - D(f[k + "_prior"]["yuan"])

    def terms(k):
        return [[k, 1], [k + "_prior", -1]]

    pay, expense, profit = map(delta, ("selling_payroll", "selling", "operating_profit"))
    if not expense or not pay:
        return tree
    claims["payroll_effect"] = dict(
        expression=[["selling_payroll_prior", 1], ["selling_payroll", -1]],
        scale=100000000,
        decimals=4,
        signed=True,
    )

    # For a fall, divide savings by savings. Both operands keep the
    # same orientation and an offsetting item retains a negative sign.
    def movement(k):
        return [[key, sign if expense > 0 else -sign] for key, sign in terms(k)]

    claims["payroll_share"] = dict(
        expression=movement("selling_payroll"),
        denominator=movement("selling"),
        scale=1,
        multiplier=100,
        decimals=1,
    )
    claims["without_payroll"] = dict(
        expression=terms("operating_profit") + terms("selling_payroll"),
        scale=100000000,
        decimals=4,
        signed=True,
    )
    summary = "销售费用同比 [d:selling] 亿元，其中职工薪酬同比 [d:selling_payroll] 亿元。"
    portion = "薪酬变动占费用变动的 {{payroll_share}}%，对营业利润贡献 {{payroll_effect}} 亿元。"
    reversal = (profit + pay) * profit < 0
    challenge = "保持薪酬费用与上期相同，营业利润同比变动为 {{without_payroll}} 亿元。"
    if reversal:
        challenge += "由增转降。" if profit > 0 else "由降转增。"
    test = (
        "下期若薪酬节约收窄，检验毛利改善能否抵消这部分支撑的减弱。"
        if pay < 0 and profit <= 0 else
        "下期若薪酬节约减少，复核其他项目能否独立支撑营业利润增长。"
        if pay < 0
        else "下期若薪酬增量缩小，复核营业利润能否随之改善。"
    )
    caveat = "薪酬合计还受激励和确认时点影响，不能据此推断人数变化。"
    if reversal:
        tree["figures"].append(
            dict(
                id="selling-sensitivity",
                nav="销售费用",
                family="comparison",
                periods=[ledger["issuer"][k] for k in ("comparative_period", "fiscal_period")],
                common_scale=True,
                pairs=[
                    ["销售费用", "selling_prior", "selling"],
                    ["其中职工薪酬", "selling_payroll_prior", "selling_payroll"],
                    ["营业利润", "operating_profit_prior", "operating_profit"],
                ],
                eyebrow="销售费用附注 · 同期对照",
                question="剔除薪酬变化，营业利润方向会变吗？",
                takeaway=challenge,
                analysis=summary + portion,
                counter=caveat,
                trend=test,
            )
        )
    else:
        tree["expense"] = [summary + portion, challenge + caveat, test]
    return tree


QUANTITY_UNIT = r"(?:(?:亿|万|千|百)?(?:立方米|平方米|千瓦时|千瓦|公斤|吨|件|台|套|辆|只|片|箱|升|米|支|个|条|双|瓶|头|颗|张|块|卷|册|部|根|组|包)|(?:kg|m[²³23]?|[GTKM]Wh))"


def product_volumes(page, rows, unit, year):
    """Read a merged left cell over each sales/production/stock triple."""
    from notes_extract import close_pct, num
    words = page.get_text("words")
    group = []
    active = False
    for i,row in enumerate(rows):
        heading = "".join(w[4] for w in sorted(words,key=lambda w:w[0]) if w[1]<=row["y"]<=w[3])
        if "项目单位" in heading:
            active = bool(re.search(fr"(?:行业分类|产品分类|分产品)项目单位{year}年{year-1}年",heading))
            continue
        if not active or not row["numbers"]:
            continue
        m = re.search(r"(销售量|生产量|库存量)("+unit+r")$",row["label"])
        if not m:
            active=False
            continue
        if m[1] == "销售量":
            group=[]
        if len(group)>2 or m[1]!=("销售量","生产量","库存量")[len(group)]:
            group=[]
            continue
        group.append((row,m[2]))
        if len(group)!=3:
            continue
        sales,production,stock=[item for item,u in group]
        if len({u for item,u in group})!=1:
            continue
        anchors=[w for w in words if w[4]=="销售量" and w[1]<=sales["y"]<=w[3]]
        if len(anchors)!=1:
            continue
        left=sorted((w for w in words if w[2]<anchors[0][0] and
                     sales["y"]-2 <= (w[1]+w[3])/2 <= stock["y"]+2),key=lambda w:(w[1],w[0]))
        if not left or len({w[5] for w in left})!=1:
            continue
        name="".join(w[4] for w in left)
        cells=[item["numbers"] for item,u in group]
        if not all(len(cs)==3 and all(re.fullmatch(r"\d[\d,]*(?:\.\d+)?",c["printed"]) for c in cs[:2])
                   and cs[2]["printed"].endswith("%") and num(cs[1]["printed"])>0
                   and close_pct((num(cs[0]["printed"])/num(cs[1]["printed"])-1)*100,cs[2]["printed"])
                   for cs in cells):
            continue
        from table_evidence import aligned
        if not all(aligned(cs,[c["bbox"] for c in cells[0]]) for cs in cells):
            continue
        yield dict(name=name,unit=m[2],page=page.number+1,labels=[list(w[:5]) for w in left],cells=cells)


def volume_copy(doc,ledger):
    from fin_intake import rows_on_page, squash
    from notes_extract import close_pct, num
    data=ledger.get("revenue_partition",{})
    if data.get("axis")!="disclosed_product_axis":
        return {},[]
    year=int(ledger["issuer"]["fiscal_period"][:4])
    unit=QUANTITY_UNIT
    sections=[]
    proof=[]
    for page in doc:
        text=squash(page.get_text())
        if "库存量" not in text or "销售量" not in text:
            continue
        for group in product_volumes(page,rows_on_page(page),unit,year):
            name=group["name"]
            sales,_,stock=group["cells"]
            def measure(label,cells):
                pct=num(cells[2]["printed"])
                return f"{label}{cells[0]['printed']}{group['unit']}（同比{pct:+.2f}%）"
            line=f"{name}，"+measure("销售量",sales)+"，"+measure("库存量",stock)+"。"
            matching=[row for row in data["rows"] if row["label"]==name]
            if len(matching)==1:
                f=ledger["facts"][matching[0]["rev"]]
                pg=doc[f["page"]-1]
                if "分产品" in squash(pg.get_text()) and "毛利率" in squash(pg.get_text()):
                    margins=[r["numbers"] for r in rows_on_page(pg) if r["label"]==name and len(r["numbers"])==6]
                    if len(margins)==1:
                        c=margins[0]
                        if (all(x["printed"].endswith("%") for x in c[2:])
                            and num(c[0]["printed"])==D(f["yuan"])>0
                            and close_pct(100*(1-num(c[1]["printed"])/D(f["yuan"])),c[2]["printed"])):
                            group["margin"] = dict(page=f["page"],cells=c)
                            line+=f"第{f['page']}页同名产品毛利率{c[2]['printed']}，同比{num(c[5]['printed']):+.2f}个百分点。"
            sections.append(f"第{group['page']}页，"+line)
            proof.append(group)
    return {f"product_volume_{i}":s for i,s in enumerate(sections)},proof


def vertical_volumes(doc, article, issuer, ledger=None):
    """Keep row units, measurement, and dates together. Do not aggregate unlike quantities."""
    import fin_intake as fi

    year = int(issuer["fiscal_period"][:4])
    unit = QUANTITY_UNIT
    handled=set()
    if ledger:
        copy,observations=volume_copy(doc,ledger)
        if observations:
            handled={item["page"] for item in observations}
            article["product_sources"]=observations
            article.setdefault("calculations",[]).append("product_volume")
            article["essays"].append(dict(id="sales-stock",eyebrow="实物量",title="库存和销量是否同步？",
                paragraphs=["[quote:"+key+"]" for key in copy]+["按原表产品和单位分列。期末存量与全年销售量不可相加，未披露分配依据时不能认定哪类产品形成减值。"]))
    measure = r"销售量|生产量|库存量"
    number = r"-?\d[\d,]*(?:\.\d+)?"
    for p, page in enumerate(doc, 1):
        text = " ".join(page.get_text().split())
        compact = fi.squash(text)
        if p in handled or "销售量" not in compact or "生产量" not in compact:
            continue
        rows = fi.rows_on_page(page)
        page_words = page.get_text("words")
        groups = {}
        header = False
        for row in rows:
            label = fi.squash(row["label"])
            words = [w for w in page_words if w[1] <= row["y"] <= w[3]]
            raw = " ".join(w[4] for w in sorted(words, key=lambda w: w[0]))
            line = fi.squash(raw)
            if "单位" in line and not re.search(measure, line):
                header = bool(
                    re.search(str(year) + r"年.*" + str(year - 1) + r"年|本报告期.*上年同期|本期.*上期", line)
                )
                continue
            if not header:
                continue
            # A merged industry cell can be painted between the three
            # measure rows or out of text-stream order. Quote only the
            # contiguous measure/unit/value cells, never invent an industry.
            if (start := re.search(measure,line)) and (caption := re.search(measure,label)):
                line = line[start.start():]
                label = label[caption.start():]
            m = re.fullmatch(
                r"(?P<group>[\u4e00-\u9fff、（）]{0,25}?)(?P<kind>" + measure + r")(?P<unit>" + unit + r")",
                label,
            )
            if not m:
                if not row["numbers"] and len(label) > 20:
                    header = False
                continue
            cells = row["numbers"]
            if len(cells) not in (2, 3) or not all(re.fullmatch(number, c["printed"]) for c in cells[:2]):
                continue
            values = [D(c["printed"].replace(",", "")) for c in cells[:2]]
            if any(x < 0 for x in values):
                continue
            if len(cells) == 3 and cells[2]["printed"].endswith("%") and values[1]:
                from notes_extract import close_pct

                if not close_pct((values[0] / values[1] - 1) * 100, cells[2]["printed"]):
                    continue
            source = re.search(r"\s*".join(map(re.escape, line)), text)
            if not source or len(source.group()) < 12:
                continue
            groups.setdefault(m["unit"], []).append((m["kind"], dict(page=p, text=source.group())))
        for u, entries in groups.items():
            if sum(k=="销售量" for k, _ in entries)!=1:
                continue
            quotes = article.setdefault("source_quotes", {})
            refs = []
            for kind, source in entries:
                key = "volume_row_" + str(len(quotes))
                quotes[key] = source
                refs.append("[quote:" + key + "]")
            article["essays"][0]["paragraphs"].append(
                "按"
                + u
                + "计，数量依次为本期和上期。"
                + "。".join(refs)
                + "。各计量单位单列。并表变化、外采和产品组合未分离，不能推算同口径内生增速或单价。"
            )
