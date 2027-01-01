"""Net-format futures brokerage. No industrial revenue alias or cash surplus."""

from decimal import Decimal as D
import re

import analysis_workbook as aw
from comparison_basis import require_pair

QUESTIONS = [
    ("营业总收入与支出如何影响营业利润？", ["total_rev", "opex_total", "operating_profit"]),
    (
        "现货差额与金融损益如何变化？",
        ["other_business_rev", "other_business_cost", "investment_income", "fair_value"],
    ),
    ("经纪手续费、净手续费合计与净利息怎样变化？", ["fee_net", "nii"]),
    ("准备与减值如何影响利润？", ["credit_impairment", "asset_impairment", "futures_reserve"]),
    (
        "营业利润怎样传导到归母？",
        [
            "operating_profit",
            "nonop_income",
            "nonop_expense",
            "pretax",
            "income_tax",
            "net_profit",
            "parent_net",
        ],
    ),
    ("哪些调节拉开了净利润与经营现金？", ["net_profit", "cfo", "operating_ar_change", "operating_ap_change"]),
    ("保证金能否视为自有资金？", ["other_op_in", "other_op_out"]),
    (
        "下期应核对哪些头寸？",
        ["investment_income", "fair_value", "other_business_rev", "other_business_cost"],
    ),
]


def note_rows(doc, ledger):
    """Read the actual paired note columns and match their printed consolidated totals."""
    from fin_intake import squash, rows_on_page
    from material_notes import money

    pages = [squash(p.get_text()) for p in doc]
    result = {}
    for key, heading, first, labels in [
        ("fee_net", "手续费及佣金净收入情况", "经纪业务手续费净收入", ["经纪业务手续费净收入"]),
        ("investment_income", "投资收益情况", "权益法核算的长期股权投资收益", ["处置金融工具取得的收益"]),
        ("other_business_rev", "其他业务收入", "销售货物收入", ["销售货物收入"]),
        ("other_business_cost", "其他业务成本", "销售货物成本", ["销售货物成本"]),
        ("other_op_in", "收到的其他与经营活动有关的现金", None, ["保证金及定期存款减少"]),
        (
            "other_op_out",
            "支付的其他与经营活动有关的现金",
            "交易所保证金净额",
            ["交易所保证金净额", "客户保证金净额", "保证金及定期存款增加"],
        ),
    ]:
        expected = [D(ledger["facts"][key + s]["yuan"]) for s in ("", "_prior")]
        for i, text in enumerate(pages):
            if re.search(r"[一二三四五六七八九十]+、母公司财务报表主要项目注释", text) and "目录" not in text:
                break
            if not all(label in text for label in labels):
                continue
            context = (pages[i - 1] if i else "") + text.split(labels[0], 1)[0]
            if heading not in context or not re.search(
                r"单位：元(?:币种：人民币)?(?:项目|类别)本期发生额上期发生额[^合]*$",
                context.rsplit(heading, 1)[1],
            ):
                continue
            rows = rows_on_page(doc[i])
            indices = [j for j, r in enumerate(rows) if squash(r["label"]) == (first or heading)]
            if len(indices) != 1:
                raise ValueError("FUTURES_NOTE_AMBIGUOUS " + key)
            begin = indices[0]
            end = next((j for j in range(begin + 1, len(rows)) if squash(rows[j]["label"]) == "合计"), None)
            if end is None:
                raise ValueError("FUTURES_NOTE_TOTAL_ABSENT " + key)
            total = rows[end]["numbers"]
            if [money(c["printed"]) for c in total] != expected:
                raise ValueError("FUTURES_NOTE_TOTAL_DRIFT " + key)
            sums = [D(0), D(0)]
            if key == "investment_income":
                # Nested “其中” rows repeat the parent. Check the signed top-level equation only.
                body = text.split(heading, 1)[-1].split("合计", 1)[0]
                from material_notes import NUMBER

                parts = []
                for item, sign in [
                    ("权益法核算的长期股权投资收益", 1),
                    ("金融工具持有期间的投资收益", 1),
                    ("处置金融工具取得的收益", 1),
                    ("减：结构化主体其他投资者享有的收益", -1),
                ]:
                    hit = re.findall(re.escape(item) + "(" + NUMBER + ")(" + NUMBER + ")", body)
                    if len(hit) != 1:
                        raise ValueError("FUTURES_INVESTMENT_BASIS")
                    parts.append([sign * money(x) for x in hit[0]])
                if list(map(sum, zip(*parts))) != expected:
                    raise ValueError("FUTURES_INVESTMENT_TOTAL")
            for r in rows[begin:end]:
                label = squash(r["label"])
                if key == "investment_income" and label not in labels:
                    continue
                cols = [None, None]
                for cell in r["numbers"]:
                    # Right-aligned monetary columns, rounded to the PDF point.
                    matches = [
                        j for j, t in enumerate(total) if round(cell["bbox"][2]) == round(t["bbox"][2])
                    ]
                    if len(matches) != 1 or cols[matches[0]] is not None:
                        raise ValueError("FUTURES_NOTE_COLUMN " + key)
                    j = matches[0]
                    sums[j] += money(cell["printed"])
                    cols[j] = cell["printed"]
                if label in labels:
                    if label in result or not any(cols) or (label in labels[:2] and first and not all(cols)):
                        raise ValueError("FUTURES_NOTE_AMBIGUOUS " + label)
                    result[label] = dict(page=i + 1, printed=cols, parent=key, cells=r["numbers"])
            if key == "investment_income":
                if sums != parts[2]:
                    raise ValueError("FUTURES_DISPOSAL_COLUMN")
            elif sums != expected:
                raise ValueError("FUTURES_NOTE_COMPONENT_MISMATCH " + key)
    if len(result) != 8:
        raise ValueError("FUTURES_NOTES_UNPROVEN")
    return result


def note_facts(ledger, notes):
    import fact_fields
    from notes_extract import _fact

    facts = {}
    for key, label in [
        ("broker_fee", "经纪业务手续费净收入"),
        ("tool_disposal", "处置金融工具取得的收益"),
        ("client_margin_out", "客户保证金净额"),
        ("exchange_margin_out", "交易所保证金净额"),
    ]:
        rec = notes[label]
        parent = rec["parent"]
        for j, suffix in enumerate(("", "_prior")):
            ref = ledger["facts"][parent + suffix]
            matches = [c for c in rec["cells"] if c["printed"] == rec["printed"][j] and c["col"] == j + 1]
            if len(matches) != 1:
                raise ValueError("FUTURES_NOTE_COLUMN " + label)
            cell = matches[0]
            fact = _fact(cell, 1, label, rec["page"], ref["period"], bool(j), label)
            fact.update(
                table=ledger["facts"][parent]["label"] + "附注",
                table_title_basis="EXTRACTOR_TABLE_FAMILY",
                source_sha256=ledger["source"]["original_bytes_sha256"],
            )
            facts[key + suffix] = fact
    return fact_fields.annotate(dict(issuer=dict(ledger["issuer"]), facts=facts))["facts"]


def exhibits(ledger, wb):
    periods = [ledger["issuer"][k] for k in ("comparative_period", "fiscal_period")]

    def compare(i, nav, keys):
        return dict(
            id=i,
            nav=nav,
            family="comparison",
            periods=periods,
            common_scale=True,
            pairs=[[label, key + "_prior", key] for label, key in keys],
        )

    bridge = [["上期营业利润", "operating_profit_prior", "start"]]
    for row in wb["operating_components"]:
        bridge.append([row["name"], [[k, int(s)] for k, s in row["proof"]["terms"]], "step"])
    bridge.append(["本期营业利润", "operating_profit", "total"])
    from mechanism_exhibits import cash_reconciliation

    cash = cash_reconciliation(ledger)
    if not cash:
        raise ValueError("FUTURES_RECON_UNPROVEN")
    cash.update(
        id="cash-flows",
        nav="利润到经营现金",
        question=QUESTIONS[5][0],
        adaptive_layout="BRIDGE_LABEL_CLEARANCE_V1",
    )
    for k in [*ledger["cash_reconciliation_keys"], "net_profit", "cfo"]:
        if k + "_prior" not in ledger["facts"]:
            raise ValueError("FUTURES_RECON_PRIOR")
        require_pair(ledger, k, k + "_prior")
    for suffix in ("", "_prior"):

        def val(key):
            return D(ledger["facts"][key + suffix]["yuan"])

        if val("net_profit") + sum(map(val, ledger["cash_reconciliation_keys"])) != val("cfo"):
            raise ValueError("FUTURES_RECON_DRIFT")
        if val("operating_profit") + val("nonop_income") - val("nonop_expense") != val("pretax"):
            raise ValueError("FUTURES_PRETAX_DRIFT")
    return [
        compare(
            "turnover",
            "收入支出",
            [("营业总收入", "total_rev"), ("营业总支出", "opex_total"), ("营业利润", "operating_profit")],
        ),
        dict(
            id="operating-change",
            family="signed_bridge",
            nav="营业利润",
            note_pages=[ledger["futures_notes"]["处置金融工具取得的收益"]["page"]],
            rows=bridge,
            adaptive_layout="BRIDGE_LABEL_CLEARANCE_V1",
        ),
        compare(
            "net-lines",
            "经纪与资金",
            [("净手续费合计", "fee_net"), ("其中经纪业务", "broker_fee"), ("利息净收入", "nii")],
        ),
        compare(
            "risk",
            "风险成本",
            [
                ("风险准备支出", "futures_reserve"),
                ("信用减值", "credit_impairment"),
                ("其他资产减值", "asset_impairment"),
            ],
        ),
        compare(
            "attribution",
            "税后归属",
            [
                ("营业利润", "operating_profit"),
                ("营业外收入", "nonop_income"),
                ("营业外支出", "nonop_expense"),
                ("利润总额", "pretax"),
                ("所得税", "income_tax"),
                ("合并净利润", "net_profit"),
                ("归母净利润", "parent_net"),
            ],
        ),
        cash,
        compare(
            "margins",
            "保证金边界",
            [
                ("其他经营流出", "other_op_out"),
                ("其中客户保证金", "client_margin_out"),
                ("其中交易所保证金", "exchange_margin_out"),
            ],
        ),
    ]


def coverage(ledger, figures):
    from source_publication import cited

    out = []
    for template in exhibits(ledger, aw.build(ledger)):
        hits = [f for f in figures if f["id"] == template["id"]]
        if len(hits) != 1 or any(hits[0].get(k) != v for k, v in template.items() if k != "nav"):
            raise ValueError("FUTURES_FIGURE_DRIFT " + template["id"])
        out.append(
            dict(
                topic=template["id"],
                source_keys=cited(template),
                figures=[template["id"]],
                status="COVERED_WITH_SOURCE_KEYS",
            )
        )
    return out


def compile_futures(ledger, wb, doc):
    import v2_builder as vb

    notes = note_rows(doc, ledger)
    ledger["futures_notes"] = notes
    ledger["facts"].update(note_facts(ledger, notes))
    book = aw.Book(ledger)
    keys = set(k for _, ks in QUESTIONS for k in ks)
    rows = wb["operating_components"]
    calculations = [r["proof"] for r in rows]
    keys.update(k.removesuffix("_prior") for k in aw.calc_keys(calculations))
    for k in keys:
        require_pair(ledger, k, k + "_prior")
    support = sorted(k + s for k in keys for s in ("", "_prior"))

    def delta(k):
        a, b = book.pair(k)
        return a - b

    if any(a - b != c for a, b, c in zip(book.pair("op_inflow"), book.pair("op_outflow"), book.pair("cfo"))):
        raise ValueError("FUTURES_CASH_MISMATCH")
    if book.pair("nci") and any(
        a + b != c for a, b, c in zip(book.pair("parent_net"), book.pair("nci"), book.pair("net_profit"))
    ):
        raise ValueError("FUTURES_ATTRIBUTION_DRIFT")
    if book.pair("parent_net") != book.pair("net_profit") and not book.pair("nci"):
        raise ValueError("FUTURES_ATTRIBUTION_UNPROVEN")
    change = delta("operating_profit")
    ranked = sorted((r for r in rows if D(r["change"]) * change > 0), key=lambda r: -abs(D(r["change"])))
    if not ranked or len(ranked) > 1 and abs(D(ranked[0]["change"])) == abs(D(ranked[1]["change"])):
        raise ValueError("FUTURES_NO_UNIQUE_DRIVER")
    driver = ranked[0]
    rival = max((r for r in rows if r != driver), key=lambda r: abs(D(r["change"])))
    title = "营业利润" + ("上升" if change > 0 else "下降") + "，哪项贡献最大？"
    answer = driver["name"] + "是营业利润变动中最大的同向贡献项。"
    alternative = rival["name"] + "的变化也影响营业利润，仍需核对风险敞口和结算时点。"
    test = (
        "下期若"
        + driver["name"]
        + "同比贡献不再"
        + ("为正" if change > 0 else "为负")
        + "，或仍同向但被其他项超过、追平，就撤回单独主导判断。"
    )
    proof = driver["proof"]
    thesis = dict(
        id="profit",
        question=title,
        conclusion=answer,
        mechanism="按原表列示方向逐期净算，同一合计与其子项只取一层。",
        strongest_alternative=alternative,
        evidence_status="ACCOUNTING_ATTRIBUTION",
        calculations=calculations,
        source_fact_keys=support,
        argument=dict(driver=proof["id"], rival=rival["proof"]["id"]),
        discriminating_evidence=dict(status="SOURCE_FACTS", source_fact_keys=aw.calc_keys([rival["proof"]])),
        next_disclosure_test=dict(
            period=str(int(ledger["issuer"]["fiscal_period"][:4]) + 1)
            + ledger["issuer"]["fiscal_period"][4:],
            metric=driver["name"] + "对营业利润的同比贡献",
            baseline_calc=proof["id"],
            baseline_yuan=proof["expected_yuan"],
            threshold_yuan="0",
            operator="LE" if change > 0 else "GE",
            falsifies_when=test,
        ),
    )
    copy = [
        (
            "营业利润 [y:operating_profit] 亿元。",
            "收入与支出须同时看，货物交易规模变化会同时影响两端。",
            "总收入不代表净手续费。",
        ),
        (
            answer,
            "其他业务差额同比 {{effect_0}} 亿元，投资和估值合计同比 {{effect_1}} 亿元。处置金融工具收益同比 [d:tool_disposal] 亿元，已含在投资收益内，公允价值变动损益同比 [d:fair_value] 亿元。",
            "现货和衍生品可能对冲，未经逐笔核实不能把组合损益全部归为套保。",
        ),
        (
            "净手续费 [y:fee_net] 亿元，净利息 [y:nii] 亿元。",
            "经纪手续费同比 {{broker_delta}} 万元，净手续费合计同比 {{fees_delta}} 万元。净手续费与净利息合计贡献 {{effect_2}} 亿元。",
            "经纪是净手续费的子项，须核对其余业务，不能把合计增量都归为经纪。",
        ),
        (
            "两类减值的同比贡献为 {{effect_5}} 亿元。",
            "减值按支出列原符号取反，风险准备、税附及管理合计贡献 {{effect_4}} 亿元。",
            "转回不能直接外推为风险持续下降。",
        ),
        (
            "归母净利 [y:parent_net] 亿元。",
            "营业利润加营业外收入、减营业外支出得到利润总额 [y:pretax] 亿元，扣除所得税后，合并净利 [y:net_profit] 亿元。",
            "核对少数股东归属后再解释两者之差。",
        ),
        (
            "经营活动净额 [y:cfo] 亿元。",
            "经营性应收调节 [y:operating_ar_change] 亿元，应付调节 [y:operating_ap_change] 亿元。两项已含在净利润至经营现金的调节中。",
            "客户资金变动不能当作公司的自由现金。",
        ),
        (
            "其他经营流出 [y:other_op_out] 亿元。",
            "[quote:margin_cash]",
            "结算时点变化不等于业务需求变化。",
        ),
    ]
    brief = aw.brief_draft(ledger, wb, limit=0)
    brief.update(
        status="OFFLINE_RESEARCH",
        theses=[thesis],
        question_review={
            f"Q{i+1}": dict(
                decision="B",
                source_fact_keys=ks,
                thesis_id="profit",
                answer=copy[i][1] if i < len(copy) else test,
            )
            for i, (_, ks) in enumerate(QUESTIONS)
        },
        workbook_review={
            r["proof"]["id"]: dict(
                decision="support",
                thesis_id="profit",
                reason=r["name"] + "按双期原列方向纳入营业利润变化核对。",
            )
            for r in rows
        },
        editorial_selection=dict(
            version=2,
            lead_thesis_id="profit",
            candidates=[
                dict(question=title, decision="lead", source_fact_keys=support, rationale=answer),
                dict(
                    question=QUESTIONS[6][0],
                    decision="support",
                    source_fact_keys=QUESTIONS[6][1],
                    rationale=copy[6][2],
                ),
            ],
            lead_exhibit=dict(
                figure_id="operating-change",
                answer=answer,
                alternative="只列总额",
                tradeoff="有符号桥能同时保留增减贡献并与两端营业利润闭合。",
            ),
        ),
    )
    figs = exhibits(ledger, wb)
    for i, (f, (summary, body, boundary)) in enumerate(zip(figs, copy)):
        f.update(
            eyebrow=f.get("eyebrow", "合并口径 · 同期对照"),
            question=QUESTIONS[i][0],
            takeaway=summary,
            analysis=body,
            counter=boundary,
            trend=test if i == 1 else "下期按相同范围复核" + f["nav"] + "的变动。",
        )
    claims = {
        c["id"]: dict(
            expression=[[k, int(s)] for k, s in c["terms"]], scale=100000000, decimals=2, signed=True
        )
        for c in calculations
    }
    for ident, key in (("broker_delta", "broker_fee"), ("fees_delta", "fee_net")):
        claims[ident] = dict(
            expression=[[key, 1], [key + "_prior", -1]], scale=10000, decimals=2, signed=True
        )
    figs[2]["trend"] = "下期分别比较经纪增量与其余手续费增量，若方向相反，合计不能代表经纪走势。"
    figs[4]["trend"] = "下期剔除营业外收支后，核对税前变动方向是否保持。"
    figs[5]["trend"] = "下期若经营性往来调节回转，复核现金与利润的差距是否收窄。"
    figs[6]["trend"] = "下期分开检查客户与交易所保证金收付，另核定存到期或续存。"
    draft = vb.offline_draft(ledger, vb.rc.assess(ledger))
    draft.update(
        new_figures=figs,
        order=[f["id"] for f in figs],
        roles={f["id"]: "primary" if i == 0 else "secondary" for i, f in enumerate(figs)},
        glance=[
            "净手续费与净利息合计同比 {{effect_2}} 亿元。",
            "经营净额 [y:cfo] 亿元，包含客户和交易所保证金收付，不能当作自由现金。",
            "减值影响 {{effect_5}} 亿元，需区分转回和新增损失。",
        ],
    )
    draft["article"].update(
        evidence_spread="SOURCE_BOUND_V1",
        title=title,
        deck="营业利润同比 [d:operating_profit] 亿元。"
        + driver["name"]
        + "贡献 {{"
        + proof["id"]
        + "}} 亿元，在同向因素中居首。",
        thesis=dict(title="从总额到净损益", body=copy[1][1] + alternative),
        quantified_claims=claims,
        metrics=[
            dict(
                label=ledger["facts"][k]["label"],
                value="[y:" + k + "] 亿元",
                context="同比 [d:" + k + "] 亿元",
            )
            for k in ("total_rev", "opex_total", "operating_profit")
        ],
        essays=[
            dict(
                id="spread",
                eyebrow="附注核对",
                title="货物交易留下多少差额？",
                paragraphs=["[quote:goods_spread]", copy[1][2]],
            ),
            dict(
                id="challenge",
                eyebrow="资金边界",
                title="下期如何复核？",
                paragraphs=["替代解释。" + alternative, "下一期验证。" + test],
            ),
        ],
        calculations=["futures_notes"],
        notes=[
            dict(theme=q, pages=sorted({book.page(k) for k in ks}), finding=body, boundary=boundary)
            for (q, ks), (_, body, boundary) in zip(QUESTIONS, copy)
        ],
        accounting_identities=[
            dict(name="营业利润", left="operating_profit", right=[["total_rev", 1], ["opex_total", -1]]),
            dict(name="税后利润", left="net_profit", right=[["pretax", 1], ["income_tax", -1]]),
        ],
    )
    return brief, draft


def note_copy(ledger):
    import fin_intake as fi
    from material_notes import money

    path = (fi.ROOT / ledger["source"]["source_path"]).resolve()
    path.relative_to(fi.ROOT.resolve())
    with fi.pymupdf().open(path) as doc:
        notes = note_rows(doc, ledger)
    if notes != ledger.get("futures_notes"):
        raise ValueError("FUTURES_NOTE_DRIFT")

    def note(label):
        return tuple(map(money, notes[label]["printed"]))

    sales, cost = note("销售货物收入"), note("销售货物成本")
    spread = sales[0] - cost[0] - sales[1] + cost[1]
    rows = []
    for key in ("客户保证金净额", "交易所保证金净额"):
        now, old = note(key)
        rows.append(f"{key}由{old/10**8:.2f}变为{now/10**8:.2f}")
    for key in ("保证金及定期存款增加", "保证金及定期存款减少"):
        for period, printed in zip(("本期", "上期"), notes[key]["printed"]):
            if printed is not None:
                rows.append(f"{period}{key}{money(printed)/10**8:.2f}")
    return dict(
        goods_spread=f"第{notes['销售货物收入']['page']}、{notes['销售货物成本']['page']}页销售货物收入减成本同比变化{spread/10**8:+.5f}亿元，已含在其他业务差额内。",
        margin_cash=f"第{notes['客户保证金净额']['page']}页其他经营收付中，"
        + "，".join(rows)
        + "（亿元）。未列金额不作零值，上述收付不能推断可动用现金。",
    )
