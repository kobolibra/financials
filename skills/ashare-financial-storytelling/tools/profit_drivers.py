"""Rank same-basis signed changes, then test their independently closed note details."""

from decimal import Decimal as D
import re

from economic_evidence import amount, delta, fixed, paired_note


def rank(ledger):
    from analysis_workbook import PROFIT_LINES
    from sector_analysis import BANK_LINES

    facts = ledger["facts"]
    bank = ledger["issuer"]["statement_format"] == "bank"
    partition = ledger.get("table_evidence", {}).get("income_partition")
    if not all("operating_profit" + s in facts for s in ("", "_prior")):
        return []
    change = delta(ledger, "operating_profit")
    lines = []
    if bank:
        if not all(
            k + s in facts
            for k in ("nii", "fee_net", "rev", "opex_total")
            for s in ("", "_prior")
        ):
            return []
        for key, label in BANK_LINES:
            if all(key + s in facts for s in ("", "_prior")):
                lines.append((key, label, [(key, 1)]))
            elif (key in facts or key + "_prior" in facts) and not partition:
                return []
        if partition:
            from analysis_workbook import Book
            from sector_analysis import bank_revenue

            if bank_revenue(Book(ledger))["status"] != "EXACT":
                raise ValueError("PROFIT_PARTITION_DRIFT")
            # Keep the unresolved item inside a group, never infer a missing amount.
            selected = [
                x
                for x in lines
                if x[0] in ("nii", "investment_income", "fair_value", "fee_net")
            ]
            rest = [("rev", 1)] + [(k, -1) for k, _, _ in selected]
            lines = selected + [("remaining", "其余非息合计", rest)]
        lines.append(("opex_total", "营业支出", [("opex_total", -1)]))
    else:
        if not all(k + s in facts for k in ("rev", "cogs") for s in ("", "_prior")):
            return []
        lines.append(("gross", "毛利", [("rev", 1), ("cogs", -1)]))
        for key, label, sign in PROFIT_LINES:
            if key == "nonop_income":
                break
            if key in ("rev", "cogs") or not (key in facts or key + "_prior" in facts):
                continue
            if not all(key + s in facts for s in ("", "_prior")):
                return []
            lines.append((key, label, [(key, sign)]))
    for suffix in ("", "_prior"):
        total = sum(
            D(facts[k + suffix]["yuan"]) * sign
            for _, _, terms in lines
            for k, sign in terms
        )
        if total != D(facts["operating_profit" + suffix]["yuan"]):
            return []
    result = []
    for key, label, terms in lines:
        value = sum(delta(ledger, k) * sign for k, sign in terms)
        result.append(
            dict(
                key=key,
                label=label,
                terms=terms,
                change=value,
                fixed=change - value,
                flip=change * (change - value) < 0,
            )
        )
    return sorted(result, key=lambda x: -abs(x["change"]))


def product_mix(ledger):
    partition = ledger.get("revenue_partition", {})
    if partition.get("axis") != "disclosed_product_axis":
        return ""
    facts = ledger["facts"]
    rows = partition["rows"]
    for suffix in ("", "_prior"):
        if any(
            facts.get(row["rev"] + suffix, {}).get("source_row_label") != row["label"]
            for row in rows
        ):
            return ""
        if sum(D(facts[row["rev"] + suffix]["yuan"]) for row in rows) != D(
            facts["rev" + suffix]["yuan"]
        ):
            return ""
    total = delta(ledger, "rev")
    if not total or len(rows) < 2:
        return ""
    changes = [(delta(ledger, row["rev"]), row) for row in rows]
    v, row = max(changes, key=lambda x: x[0] * total)
    page = facts[row["rev"]]["page"]
    return (
        f"第{page}页，{row['label']}收入同比{amount(v)}，占合并收入变动的{v/total:.2%}。"
        "这是收入结构，不能把收入贡献率当作利润贡献率。"
    )


def contextual(doc, key):
    from fin_intake import squash

    patterns = {
        "investment_income": r"投资收益中[^。]{0,18}股权处置收益[^。]{0,32}不具有可持续性",
        "fair_value": r"债券利率[^。；]{1,20}债券类资产公允价值同比下降",
    }
    if key in patterns:
        for n, pg in enumerate(doc, 1):
            text = squash(pg.get_text())
            if "合并资产负债表" in text and "财务报表" in text:
                break
            m = re.search(patterns[key], text)
            if m:
                return f"公司在第{n}页说明，{m[0]}。"
    return ""


def explain(ledger, doc, lines):
    op = delta(ledger, "operating_profit")
    bank = ledger["issuer"]["statement_format"] == "bank"
    by_key = {x["key"]: x for x in lines}
    named = [x for x in lines if x["key"] != "remaining"]
    lead = next((x for x in named if x["flip"]), named[0])
    quotes = {}
    evidence = {}
    rev = delta(ledger, "rev")
    # Fixed-item tests are alternatives, never steps added to the bridge.
    quotes["profit_balance"] = (
        f"营业利润同比{amount(op)}。按对利润的影响，"
        + "，".join(x["label"] + amount(x["change"]) for x in lines[:3])
        + "。"
    )
    quotes["profit_test"] = (
        f"若{lead['label']}保持上期水平，营业利润同比{fixed(op,lead['change'])}。"
        "只改变这一项，未重算所得税和少数股东损益。"
    )
    quotes["profit_context"] = contextual(doc, lead["key"])
    if bank:
        fair = by_key.get("fair_value")
        inv = by_key.get("investment_income")
        nii = by_key["nii"]["change"]
        if fair and lead == fair and rev * (rev - fair["change"]) < 0:
            v = fair["change"]
            quotes["profit_title"] = "估值变动如何改变营收方向？"
            quotes["profit_deck"] = (
                f"营收同比{amount(rev)}，其中公允价值变动损益贡献{amount(v)}。"
                f"固定该项后，营收{fixed(rev,v)}。"
            )
            quotes["profit_watch"] = "下期分别核对公允价值损益与净利息收入。" + (
                "估值亏损收窄可减轻拖累，但净利息同比转正才支持息收改善。"
                if v < 0 and D(ledger["facts"]["fair_value"]["yuan"]) < 0 and nii < 0
                else "若固定估值后的营收不再反向，估值决定增减方向的判断就不再成立。"
            )
        else:
            quotes["profit_title"] = f"{lead['label']}如何影响营业利润？"
            quotes["profit_deck"] = (
                f"营业利润同比{amount(op)}，{lead['label']}贡献{amount(lead['change'])}。"
                f"若该项不变，营业利润{fixed(op,lead['change'])}。"
            )
            quotes["profit_watch"] = (
                "下期把投资持有收益与处置收益分开。若处置贡献回落，"
                "观察净息收入能否覆盖手续费和信用成本的压力。"
                if inv and lead == inv
                else "下期比较净利息、手续费与投资收益各自的同比贡献。"
            )
        fee = by_key["fee_net"]["change"]
        quotes["profit_mix"] = (
            f"净利息收入同比{amount(nii)}，手续费净收入{amount(fee)}。"
            f"其余收入合计{amount(rev-nii-fee)}"
            + ("，其中" if inv or fair else "")
            + "、".join(x["label"] + amount(x["change"]) for x in (inv, fair) if x)
            + "。"
        )
        if "remaining" in by_key:
            part = ledger["table_evidence"]["income_partition"]
            quotes["profit_mix"] += (
                f"第{part['page']}页非息净收入同比{amount(rev-nii)}。"
                "披露横杠的项目只保留在组合内，不推算单项同比。"
            )
        from analysis_workbook import bank_credit_calc, Book

        credit = D(bank_credit_calc(Book(ledger))["expected_yuan"])
        quotes["profit_risk"] = (
            f"信用减值对利润的同比贡献为{amount(credit)}，已计入营业支出。"
            "下一期还需逐项对照新增不良、核销、转回和信用成本。减值覆盖非贷款资产，不良率不能单独解释损失。"
        )
    else:
        quotes["profit_mix"] = product_mix(ledger)
        quotes["profit_watch"] = (
            "下期按同一合并口径比较毛利、期间费用和投资收益。若固定主因后利润方向不再改变，撤回反转判断。"
        )
    # Trace the largest positive and negative contributors even if the result stays on one side.
    leaders = [
        next((x for x in lines if x["change"] * sign > 0), None) for sign in (1, -1)
    ]
    for x in sorted(lines, key=lambda row: not row["flip"]):
        k = x["key"]
        if k not in ("investment_income", "asset_impairment") or not (
            x["flip"] or x in leaders
        ):
            continue
        found = paired_note(doc, ledger, k, x["label"])
        if not found:
            continue
        p, q, items, trace, unit = found
        pages = str(p) if p == q else f"{p}–{q}"
        evidence[k] = dict(start=p, end=q, unit=unit, rows=trace)
        name, cur, prior = max(items, key=lambda row: abs(row[1] - row[2]))
        v = cur - prior
        quotes["profit_detail"] = (
            f"第{pages}页，{x['label']}的{len(items)}项明细两期均与合并表相符。"
            f"{name}从{amount(prior)}变为{amount(cur)}，同比贡献{amount(v)}。"
            f"单独固定这项，营业利润同比{fixed(op,v)}。"
        )
        quotes["profit_breakdown"] = (
            "同一附注中，其余项目的同比影响为"
            + "，".join(
                label + amount(a - b)
                for label, a, b in sorted(items, key=lambda z: -abs(z[1] - z[2]))
                if label != name
            )
            + "。分项包含在合计内，两种固定测算不能相加。"
        )
        if len(items) == 1:
            quotes["profit_breakdown"] = "该明细已构成整项金额，只计算一次。"
        if k == "asset_impairment" and "存货" in name:
            quotes["profit_watch"] = (
                "下一期对照存货周转、库龄和跌价准备。数量变化提供风险线索，"
                "未核实分产品减值金额，不能把损失归到任何单一板块。"
            )
        elif k == "investment_income" and not bank:
            quotes["profit_watch"] = (
                "下期单列股权处置与持续经营收益。若剔除处置波动后营业利润仍下降，"
                "需回到毛利、费用和减值查找原因。"
                if "股权" in name and "处置" in name and op < 0
                else "下期拆开处置与持有收益，再检验经营利润的增减方向。"
            )
        break
    if "credit_impairment" in by_key:
        quotes["profit_credit"] = (
            f"营业利润同比{amount(op)}。固定信用减值后，"
            f"变动为{amount(by_key['credit_impairment']['fixed'])}。"
        )
    quotes.update(
        cash_summary(ledger)
        if not bank
        and all(
            k + s in ledger["facts"]
            for k in ("cfo", "cash_capex")
            for s in ("", "_prior")
        )
        else {}
    )
    expand_notes(doc, ledger, by_key, quotes, evidence)
    operating_readout(doc,ledger,quotes,evidence)
    return quotes, evidence


def attach(ledger, draft, doc, brief=None):
    """Bind the bridge and the note narrative to the same raw evidence."""
    lines = rank(ledger)
    named = [x for x in lines if x["key"] != "remaining"]
    if len(named) < 2 or not any(x["change"] for x in named):
        return
    quotes, detail = explain(ledger, doc, lines)
    article = draft["article"]
    article.setdefault("calculations", []).append("profit_sensitivity")
    article["sensitivity_sources"] = detail
    figures = draft["new_figures"]
    bank = ledger["issuer"]["statement_format"] == "bank"

    def quote(k):
        return "[quote:profit_" + k + "]"

    if not any(x["flip"] for x in named):
        apply_disclosures(ledger, draft, quotes)
        # A useful offset need not reverse the result. Keep the existing lead chart.
        discussion = [quote("balance"), quote("test")]
        if quotes.get("profit_detail"):
            discussion.extend([quote("detail"), quote("breakdown")])
        article.setdefault("essays", []).append(
            dict(
                id="profit-offsets",
                eyebrow="同比贡献",
                title="哪些损益影响了营业利润？",
                paragraphs=discussion,
            )
        )
        return

    if bank:
        from analysis_workbook import Book, yoy_calc, calc_keys

        main = next(x for x in lines if x["flip"] and x["key"] != "remaining")
        rival = next(x for x in lines if x != main and x["key"] != "remaining")
        calcs = [
            yoy_calc(k, x["terms"], Book(ledger))
            for k, x in (("driver", main), ("rival", rival))
        ]
        thesis = brief["theses"][0]
        thesis.update(
            question=quotes["profit_title"],
            conclusion=main["label"] + "的变动足以改变营业利润同比方向。",
            mechanism="两期营业利润分别减去当期同一项有符号损益，再比较差额。",
            strongest_alternative=rival["label"]
            + "也影响营业利润，需要比较两期有符号贡献。",
            calculations=calcs,
            discriminating_evidence=dict(
                status="SOURCE_FACTS", source_fact_keys=calc_keys([calcs[1]])
            ),
        )
        check = thesis["next_disclosure_test"]
        check.update(
            metric=main["label"] + "同比贡献",
            metric_terms=[list(t) for t in main["terms"]],
            baseline_yuan=calcs[0]["expected_yuan"],
            operator="LE" if main["change"] > 0 else "GE",
            falsifies_when=quotes["profit_watch"]
            + "若贡献换向、被赶超或并列，撤回唯一主因判断。",
        )
        brief["question_review"]["Q8"].update(
            answer=check["falsifies_when"], source_fact_keys=calc_keys(calcs)
        )
        selection = brief["editorial_selection"]
        selection["candidates"][0].update(
            question=thesis["question"],
            source_fact_keys=calc_keys(calcs),
            rationale=thesis["conclusion"],
        )
        selection["lead_exhibit"].update(
            figure_id="operating-drivers",
            answer=thesis["conclusion"],
            alternative="仅看净利息变动",
            tradeoff="并列投资、估值与经营支出，检验固定主因后的方向。",
        )
        target = "rev" if "营收" in quotes["profit_title"] else "operating_profit"
        facts = ledger["facts"]
        metrics = [
            dict(
                label=facts[k]["label"],
                value="[y:" + k + "] 亿元",
                context="上期 [y:" + k + "_prior] 亿元",
            )
            for k in (target, main["key"], "parent_net")
            if k in facts
        ]
        article.update(
            title=quote("title"),
            deck=quote("deck"),
            metrics=metrics,
            thesis=dict(
                title="从收入到风险",
                body=(quote("context") if quotes["profit_context"] else "")
                + main["label"]
                + "的波动足以改变营业利润的增减方向。"
                + rival["label"]
                + "也在改变盈利，但它的持续性需要另行验证。"
                + "若下一期固定前者后，营业利润仍与报表同向，就应重新判断主因。",
            ),
        )
        boundaries = [
            "投资与估值分别观察，不把交易损益当作稳定息差。",
            "合并营业收入未扣税费和信用成本。",
            "归母口径还须扣除少数股东损益。",
            "需结合不良生成、核销与拨备变化。",
            "利息净额与净息差的分母不同。",
            "期末账面值不能代替日均余额。",
            "账面权益不能替代监管资本。",
            "比较期和合并范围须一致。",
        ]
        for note, boundary in zip(article.get("notes", []), boundaries):
            note["boundary"] = boundary
        if len(article.get("notes", [])) == 8:
            article["notes"][-1].update(
                finding=quote("watch"),
                pages=sorted({facts[k]["page"] for k in calc_keys(calcs)}),
            )
        for essay in article.get("essays", []):
            if essay["id"] == "challenge":
                essay["paragraphs"] = [
                    quote("watch"),
                    "若原主因的贡献换向，或被其他同向项目追平、超越，就重排主因。",
                ]
            if essay["id"] == "income":
                essay["paragraphs"] = essay["paragraphs"][1:3] + essay["paragraphs"][4:]
        draft["glance"] = [quote("mix"), quote("risk"), quote("watch")]
        figures[0].update(
            analysis="营业收入变动 {{rev}} 亿元，支出变动 {{opex_total}} 亿元。两者之差是营业利润的变化。",
            counter="投资收益可能来自处置，也可能来自持有，不能把两类收益都当成稳定利息。",
            trend="下一期比较净利息和非息收入对增量的贡献，再看营业支出吸收了多少收入。",
        )
        for f in figures:
            if f["id"] == "parent-profit-change":
                f.update(
                    takeaway=quote("risk"),
                    analysis="从合并营业收入逐层扣除支出、税费和少数股东损益。营业外收支单列，避免把税前变化当成归母增量。",
                    counter="减值的有符号贡献取决于本期与上期列报，不能把所有信用成本归给贷款。",
                    trend="若信用成本回升，重新检验收入改善能否传导至归母。",
                )
            elif f["id"] == "balances":
                f.update(
                    trend="下一期同时看日均负债成本和存款结构，期末规模增长不必然降低付息成本。"
                )
            elif f["id"] == "performance":
                f.update(
                    trend="核对所得税与少数股东损益是否扩大收入和归母利润的增速差。"
                )
    else:
        for figure in figures:
            if figure["id"] == "profit-formation":
                figure.update(gain_key=True)
        if quotes["profit_mix"] and "d_rev" in article.get("quantified_claims", {}):
            figures[0].update(
                analysis="营业收入同比 {{d_rev}} 亿元。" + quote("mix"),
                counter="收入增长与盈利变化分开衡量。成本、费用与投资损益按各自列报方向进入营业利润。",
            )
        if (
            "cash_capex" in ledger["facts"]
            and "cash_capex_prior" in ledger["facts"]
            and not ledger["facts"].get("cfo_ex_fin")
            and "购建" in article["title"]
        ):
            if "profit_cash" in quotes:
                article["deck"] = quote("cash")
                draft["glance"] = [quote("balance"), quote("test"), quote("watch")]
        credit = next((f for f in figures if f["id"] == "operating-credit-test"), None)
        if credit and "profit_credit" in quotes:
            credit.update(takeaway=quote("credit"))
    paragraphs = [
        quote(k)
        for k in ("breakdown", "context")
        if quotes.get("profit_" + k) and quotes.get("profit_detail")
    ]
    if paragraphs:
        article["essays"].insert(
            1,
            dict(
                id="profit-origin",
                eyebrow="附注穿透",
                title="哪些变化不能简单外推？",
                paragraphs=paragraphs,
            ),
        )
    rows = [["上期营业利润", "operating_profit_prior", "start"]]
    for x in lines:
        expr = [
            [k + s, m * sign]
            for s, m in (("", 1), ("_prior", -1))
            for k, sign in x["terms"]
        ]
        rows.append([x["label"], expr, "step"])
    rows.append(["本期营业利润", "operating_profit", "total"])
    ident = "operating-drivers"
    chart = dict(
        id=ident,
        nav="营业利润变动",
        family="signed_bridge",
        eyebrow="按绝对贡献排序 · 同比",
        adaptive_layout="BRIDGE_LABEL_CLEARANCE_V1",
        rows=rows,
        question="哪些项目改变了营业利润的方向？",
        takeaway=quote("balance"),
        analysis=quote("detail") if quotes.get("profit_detail") else quote("test"),
        counter=(
            quote("test")
            if quotes.get("profit_detail")
            else (
                quote("context")
                if quotes["profit_context"]
                else "各项按原表符号独立计量。固定一项不能推断其他项目也会保持不变。"
            )
        ),
        trend=quote("watch"),
        note_pages=sorted(
            {
                n
                for key,info in detail.items() if key not in ("income_tax","summary","margin","bank_metrics","mix","initiatives")
                for n in range(info["start"], info["end"] + 1)
            }
        ),
    )
    if quotes.get("profit_expense"):
        chart["analysis"] = quote("expense")
        chart["counter"] = quote("test") + "两项为独立敏感性测算，不能相加。"
        # Keep the headline to one result. Note-level comparisons belong
        # directly below the bridge, not in its one-sentence heading.
        chart["takeaway"] = "营业利润变动 {{profit_delta}} 亿元，财务费用贡献 {{finance_effect}} 亿元。"
        for key, sign, alias in (("operating_profit",1,"profit_delta"), ("finance",-1,"finance_effect")):
            article["quantified_claims"][alias] = dict(
                expression=[[key, sign], [key+"_prior", -sign]], scale=100000000, decimals=2, signed=True
            )
    elif bank and quotes.get("profit_investment") and not quotes.get("profit_detail"):
        chart["counter"] = "投资收益已包含在非息变动中，信用减值也已计入营业支出。不能把它们再加到合计上。"
    elif bank and main["key"] == "nii":
        chart["counter"] = "净利息收入同时受收息、付息和资产负债规模影响，增量不能直接解释为利差扩大。"
    if any(0 < abs(x["change"]) < 1000000 for x in lines):
        # The new original-grid disclosures can coexist with a large company
        # statement bridge: keep its dominant scale in 亿 and retain signed
        # sub-unit precision in the label and exact 原元 in the proof table.
        chart["display_unit"] = ("亿元" if any(t.get('basis')=='disclosure' for t in ledger.get('source_review',{}).get('tables',[]))
                                 and any(abs(x['change'])>=10**9 for x in lines) else "万元")
    index = 1 if bank else 2
    figures.insert(index, chart)
    apply_disclosures(ledger, draft, quotes)
    draft["roles"][ident] = "secondary"
    for supporting in ("parent-profit-change", "cash-formation", "gross-profit-change"):
        if supporting in draft["roles"] and draft["roles"][supporting] != "primary":
            draft["roles"][supporting] = "reference"
    draft["order"].insert(index, ident)
    if any(
        f.get("id") == "effects" and f.get("family") == "signed_bridge" for f in figures
    ):
        if draft["roles"].get("cash-reinvestment") == "secondary":
            draft["roles"]["cash-reinvestment"] = "reference"
    # The gross bridge already carries both margin and point change in the tax story.
    duplicate = "margin-transmission"
    if (
        duplicate in draft["order"]
        and duplicate not in draft["required_relationships"]
        and any(f["id"] == "gross-profit-change" and "[quote:gross_split]" in f["analysis"] for f in figures)
    ):
        draft["order"].remove(duplicate)
        draft["roles"].pop(duplicate)
        figures[:] = [f for f in figures if f["id"] != duplicate]


def cash_summary(ledger):
    change = delta(ledger, "cfo") - delta(ledger, "cash_capex")
    capex = -delta(ledger, "cash_capex")
    f = ledger["facts"]
    if not change or change * capex <= 0 or any(D(f["cash_capex" + s]["yuan"]) < 0 for s in ("", "_prior")):
        return {}
    old, now = [D(f["cfo" + s]["yuan"]) - D(f["cash_capex" + s]["yuan"]) for s in ("_prior", "")]
    return {
        "profit_cash": f"经营现金扣除购建付现后，余量从{amount(old)}变为{amount(now)}。"
        f"购建{'少付' if capex>0 else '多付'}{abs(capex)/10000:,.2f}万元，占余量变动的{capex/change:.2%}。"
        f"经营现金净额贡献{amount(change-capex)}。"
    }


def note_effect(rows, key, op):
    """For an expense subtract its signed change. Never synthesize the missing side."""
    sign = -1 if key == "finance" else 1
    return sorted(
        [
            (label, sign * (a - b), op - sign * (a - b))
            for label, a, b in rows
            if a is not None and b is not None
        ],
        key=lambda x: -abs(x[1]),
    )


def billions(v):
    return f"{v/10**8:+,.2f}亿元" if abs(v) >= 1000000 else amount(v)


def expand_notes(doc, ledger, by_key, quotes, evidence):
    from disclosure_checks import bank_note, summary_cash, reported_margin

    op = delta(ledger, "operating_profit")
    if ledger["issuer"]["statement_format"] == "bank":
        if "nii" not in by_key:
            return
        margin = reported_margin(doc, ledger)
        if margin:
            quotes["profit_margin"], evidence["margin"] = margin
        for key, title in (
            ("nii", "利息净收入"),
            ("investment_income", "投资收益"),
            ("income_tax", "所得税费用"),
        ):
            if key not in ledger["facts"] or key + "_prior" not in ledger["facts"]:
                continue
            note = bank_note(doc, ledger, key, title)
            if not note:
                continue
            groups, source = note
            evidence[key] = source
            page = source["start"]

            def top(group):
                moves = sorted(((name, a - b) for name, a, b in group[0]), key=lambda x: -abs(x[1]))
                return "、".join(name + billions(v) for name, v in moves[:2])

            if key == "nii":
                inc = delta(ledger, "fin_interest_income")
                saving = -delta(ledger, "fin_interest_expense")
                if inc + saving != by_key[key]["change"]:
                    raise ValueError("INTEREST_CONTRIBUTION_DRIFT")
                quotes["profit_interest"] = (
                    f"第{page}页，收息贡献{billions(inc)}，其中{top(groups[0])}。"
                    f"付息变动对净额的贡献为{billions(saving)}，其中{top(groups[1])}。"
                )
            elif key == "investment_income":
                quotes["profit_investment"] = (
                    f"第{page}页，投资收益同比{billions(delta(ledger,key))}，变动最大的两项为{top(groups[0])}。"
                    "这部分和金融投资收息分列，不能合并解释净息差。"
                )
            elif {r[0] for r in groups[0][0]} == {"当期所得税费用", "递延所得税费用"}:
                quotes["profit_tax"] = (
                    f"第{page}页，税费同比变化为{top(groups[0])}，合计税费同比{billions(delta(ledger,key))}。"
                    "税费影响合并净利，不影响营业利润，递延部分也不能等同于缴税现金。"
                )
        return

    summary = summary_cash(doc, ledger)
    if summary:
        quotes["profit_gap"], quotes["profit_reason"], evidence["summary"] = summary
    # Check material totals and their offsets. A settled derivative belongs to
    # investment income, not to floating P&L, even if the instrument is the same.
    for key, title in (
        ("finance", "财务费用"),
        ("fair_value", "公允价值变动收益"),
        ("investment_income", "投资收益"),
        ("income_tax", "所得税费用表"),
    ):
        if key not in by_key and key != "income_tax":
            continue
        if key == "income_tax" and key + "_prior" not in ledger["facts"]:
            continue
        result = paired_note(doc, ledger, key, title, sparse=True)
        if not result:
            continue
        delta(ledger, key)
        p, q, items, trace, unit = result
        evidence[key] = dict(start=p, end=q, unit=unit, rows=trace)
        pages = str(p) if p == q else f"{p}–{q}"
        if key == "income_tax":
            if {x[0] for x in items} == {"当期所得税费用", "递延所得税费用"} and all(
                a is not None and b is not None for _, a, b in items
            ):
                quotes["profit_tax"] = (
                    f"第{pages}页，税费同比变化为"
                    + "、".join(k + amount(a - b) for k, a, b in items)
                    + f"。合计对合并净利润的影响为{billions(-delta(ledger,key))}，不计入营业利润。"
                )
            continue
        moves = note_effect(items, key, op)
        if key == "finance" and moves:
            name, v, remaining = moves[0]
            if not (op * remaining < 0 or by_key[key]["flip"]):
                continue
            a, b = next((a, b) for k, a, b in items if k == name)
            quotes["profit_expense"] = (
                f"第{pages}页，财务费用中的{name}从{amount(b)}变为{amount(a)}，对营业利润贡献{amount(v)}。"
                f"仅将{name}固定在上期，营业利润同比{fixed(op,v)}。"
                f"其余财务费用合计贡献{amount(by_key[key]['change']-v)}。"
            )
            if "汇兑" in name:
                quotes["profit_watch"] = (
                    "下期分别核对汇兑损益、衍生工具估值和实际结算。"
                    "若固定汇兑后利润仍下降，需重新检查主营毛利和费用。"
                    if op < 0 and remaining > 0
                    else "下期分别核对汇兑损益、衍生工具估值和实际结算。"
                )
        elif key in ("fair_value", "investment_income"):
            paired = [name + billions(v) for name, v, _ in moves if "衍生" in name]
            single = [
                f"{name}仅披露" + ("本期" + billions(a) if b is None else "上期" + billions(b))
                for name, a, b in items
                if a is None or b is None
            ]
            if paired or single:
                quotes["profit_" + key] = (
                    f"第{pages}页，{title}同比{billions(by_key[key]['change'])}。"
                    + ("其中" + "、".join(paired) + "。" if paired else "")
                    + ("，".join(single) + "，不推算单项同比。" if single else "")
                )


def apply_disclosures(ledger, draft, quotes):
    article = draft["article"]
    figures = {f["id"]: f for f in draft["new_figures"]}
    if "profit_interest" in quotes and "nii-change" in figures:
        f = figures["nii-change"]
        f["analysis"] = "利息收入同比贡献 {{interest_in}} 亿元，付息变化贡献 {{interest_out}} 亿元，净利息同比变动 {{nii}} 亿元。"
        for key, sign, alias in (("fin_interest_income",1,"interest_in"), ("fin_interest_expense",-1,"interest_out")):
            article["quantified_claims"][alias] = dict(
                expression=[[key,sign],[key+"_prior",-sign]], scale=100000000, decimals=2, signed=True
            )
        article["essays"].append(dict(id="interest-sources",after="nii-change",eyebrow="利息收支附注",
            title="哪些资产和负债改变了净利息？",paragraphs=["[quote:profit_interest]"]))
        if "profit_margin" in quotes:
            f["counter"] = (
                "[quote:profit_margin]利息净额衡量金额，净息差衡量单位生息资产的收益。金额增长不能证明息差扩大。"
            )
        f["trend"] = "下期分开看收息和付息。业务余额和利率共同影响收息，不能由收息增加推出利差扩大。"

        if "profit_investment" in quotes and "净利息" in quotes.get("profit_title", ""):
            article["thesis"] = dict(
                title="哪些因素抵消了净息增长？" if delta(ledger, "nii") > 0 else "利息之外的影响",
                body="[quote:profit_investment]" + "[quote:profit_risk]",
            )
    if "profit_tax" in quotes:
        f = figures.get("performance") or figures.get("profit-formation")
        if f:
            f["counter"] = "[quote:profit_tax]"

    focus = figures.get("effects")
    claims = article.get("quantified_claims", {})
    if (
        focus
        and {"conversion_wc", "conversion_profit", "conversion_total"} <= claims.keys()
    ):
        from delivery_research import WC

        total = delta(ledger, "cfo")
        moves = sorted(((k, delta(ledger, k)) for k in WC), key=lambda x: -abs(x[1]))
        key, v = moves[0]
        if v and total > 0 and abs(v) > abs(moves[1][1]) and not ledger.get("facts", {}).get("cfo_ex_fin"):
            metrics = []
            for k, label in (
                ("conversion_total", "经营现金净增量"),
                ("conversion_wc", "营运资金贡献"),
                ("conversion_profit", "合并净利贡献"),
            ):
                claims["lead_" + k] = dict(claims[k], decimals=2)
                metrics.append(dict(label=label, value="{{lead_" + k + "}} 亿元", context="较上年同期"))
            article["metrics"] = metrics
            article["deck"] = (
                "经营现金同比变动 {{lead_conversion_total}} 亿元，三项营运资金调节合计贡献 "
                "{{lead_conversion_wc}} 亿元"
                + ("，占增量的 {{conversion_share}}%。" if "conversion_share" in claims else "。")
                + "合并净利润贡献 {{lead_conversion_profit}} 亿元。"
            )
            claims["lead_driver"] = dict(
                expression=[[key, 1], [key + "_prior", -1]], scale=100000000, decimals=2, signed=True
            )
            claims["lead_excluding"] = dict(
                expression=[["cfo", 1], ["cfo_prior", -1], [key, -1], [key + "_prior", 1]],
                scale=100000000,
                decimals=2,
                signed=True,
            )
            article["thesis"] = dict(
                title="营运资金中哪一项影响最大？",
                body=WC[key] + "同比贡献 {{lead_driver}} 亿元。若仅这一项保持上年同期水平，经营现金同比变动 "
                "{{lead_excluding}} 亿元。" + focus["counter"],
            )
            focus["takeaway"] = (
                WC[key]
                + "同比贡献 {{lead_driver}} 亿元。固定该项后，经营现金同比变动 {{lead_excluding}} 亿元。"
            )
            if key == "operating_ap_change" and total - v < 0:
                focus["counter"] = (
                    "经营性应付调节包含采购等往来的结算时点变化，不能据此认定付款周期延长。"
                    "若后续集中支付，现金改善可能回吐。"
                )
                article["thesis"].update(
                    title="若经营性应付调节不变，现金还能改善吗？",
                    body="经营性应付调节同比贡献 {{lead_driver}} 亿元。仅将该项固定在上年同期，"
                         "经营现金同比变动为 {{lead_excluding}} 亿元。" + focus["counter"],
                )
                article["deck"] = (
                    "经营现金同比增加 {{lead_conversion_total}} 亿元，合并净利润同比变动 "
                    "{{lead_conversion_profit}} 亿元。经营性应付调节贡献 {{lead_driver}} 亿元，"
                    "超过三项营运资金合计贡献的 {{lead_conversion_wc}} 亿元。"
                    if v > sum(x[1] for x in moves) else article["deck"]
                )
    if focus and quotes.get("profit_gap"):
        focus["counter"] = "[quote:profit_gap]"

    if "profit_expense" in quotes or quotes.get("profit_fair_value"):
        discussion = [
            "[quote:" + k + "]" for k in ("profit_reason", "profit_fair_value", "profit_investment_income") if quotes.get(k)
        ]
        if discussion:
            article.setdefault("essays", []).insert(
                1,
                dict(
                    id="financial-detail", after="operating-drivers" if "operating-drivers" in figures else "end",
                    eyebrow="财务费用与投资损益",
                    title="估值、结算与汇兑如何区分？",
                    paragraphs=discussion
                    + [
                        "浮动损益反映估值变动，结算另列投资收益。未核对被套期项目、时点及敞口，不能据此判断套保成效。"
                    ] if quotes.get("profit_investment_income") else discussion,
                ),
            )
    apply_operations(ledger,draft,quotes,figures)
    # Once one section is anchored the renderer expects an anchor for every
    # essay. Keep the cash and earnings tests beside their corresponding chart.
    essays = article.get("essays", [])
    if any(x.get("after") for x in essays):
        targets = {"section-0":"profit-formation", "section-2":"effects", "section-3":"cash-reinvestment",
                   "section-1":"profit-quality", "tax-notes":"operating-drivers", "income":"operating-drivers",
                   "business-drivers":"margin-transmission", "funding":"balances"}
        for essay in essays:
            target = targets.get(essay["id"])
            essay.setdefault("after", target if target in figures else "end")


def apply_operations(ledger, draft, quotes, figures):
    article = draft['article']

    def q(k):
        return '[quote:profit_' + k + ']' if 'profit_' + k in quotes else ''

    def update(target, **values):
        if target in figures:
            figures[target].update({k: v for k, v in values.items() if v})

    def movement(alias, terms):
        article['quantified_claims'][alias] = dict(
            expression=[[k + s, sign * m] for k, m in terms for s, sign in (('', 1), ('_prior', -1))],
            scale=100000000,
            decimals=2,
            signed=True,
        )
        return '{{' + alias + '}} 亿元。'

    if (q('segment') or q('precision')) and 'cogs_prior' in ledger['facts']:
        update(
            'margin-transmission',
            analysis='合并毛利同比'
            + movement('gross_move', [('rev', 1), ('cogs', -1)])
            + q('segment')
            + q('geography'),
            counter=q('precision'),
            trend='下期对照各项收入和毛利率，看销售规模与单位盈利能否同步改善。缺上期分项成本原值时，不按舍入的增速倒推。',
        )
        if q('initiatives'):
            article['essays'].append(
                dict(
                    id='initiatives',
                    eyebrow='管理层披露',
                    title='新业务进展能解释当期利润吗？',
                    after=(
                        'margin-transmission' if 'margin-transmission' in figures else 'profit-formation'
                    ),
                    paragraphs=[q('initiatives')],
                )
            )
        if q('segment') and len(draft['glance']) > 1:
            draft['glance'][0] = q('segment')
        update('profit-formation', trend='收入贡献看销售额的增量，盈利能力还要看每百元销售额留下的毛利。')
    if q('return'):
        update(
            'performance',
            question='归母利润与股东回报率同向吗？',
            takeaway='对照两期收入、减值与归母利润，区分利润金额与回报率。',
            analysis='归母利润同比变动' + movement('parent_move', [('parent_net', 1)]) + q('return'),
            trend='判断盈利效率能否持续，应对照息差、资产收益率和信用减值，而非只看利润规模。',
        )
        draft['glance'] = [
            x for x in (q('return'), q('offsets') or q('mix'), q('buffer') or q('risk')) if x
        ]
        if q('snapshot') and q('receipts') and q('margin') and '净利息' in quotes.get('profit_title',''):
            article['deck']=q('deck')+q('margin')
        if q('investment') and q('offsets') and '净利息' in quotes.get('profit_title', ''):
            article['thesis'] = dict(
                title='净息增长为何没有等额转化为利润？',
                body=q('investment') + '信用减值还会吸收收入增量，但减值覆盖的资产范围比贷款更广。',
            )
        update(
            'parent-profit-change',
            takeaway='税前利润、所得税和少数股东损益共同决定归母增量。',
            trend='若利润增长而资本回报率回落，还要核对加权净资产的变化。',
        )
    if q('buffer'):
        update(
            'balances',
            question='存贷余额和资本缓冲怎样变化？',
            analysis='贷款账面额较年初变动' + movement('loan_move', [('loans', 1)]) + q('buffer'),
            counter='不良率与拨备覆盖率的分母不同。贷款余额增长会影响不良率，核销和新增不良也会影响覆盖率。',
            trend=q('efficiency') + '判断扩张空间还需要风险加权资产与适用资本要求。',
        )
        for note in article['notes']:
            if '资本充足' in note['theme']:
                metrics = article['sensitivity_sources']['bank_metrics']
                pages = {x['row']['page'] for x in metrics['ratios'].values()}
                if 'capital_sentence' in metrics:
                    pages.add(metrics['capital_sentence']['page'])
                note.update(finding=q('buffer'), pages=sorted(pages))
        article['essays'] = [
            e
            for e in article['essays']
            if e['id'] != 'funding' or 'daily_interest' in article['calculations']
        ]
    if q('receipts'):
        for n in article['notes']:
            if '规模还是利率' in n['theme']:
                n['finding'] = q('receipts')
    if q('snapshot'):
        update(
            'nii-change',
            counter=q('margin')+'净额增长还可能来自资产扩张或资金结构改变，仅凭收息增加无法确认定价改善。',
            analysis='净利息收入同比变动' + movement('interest_move', [('nii', 1)]) + q('snapshot'),
            trend='这张表只列本期平均余额，缺少可比上期数据，不能把利息增量拆成规模与定价贡献。',
        )
        for note in article['notes']:
            if '规模还是利率' in note['theme']:
                metrics=article['sensitivity_sources']['bank_metrics']
                ratios=metrics.get('ratios',{})
                note.update(
                    finding=q('receipts') + q('snapshot'),
                    boundary='平均余额不等同期末余额，未明示日均时不作日均解释。',
                    pages=sorted(
                        {
                            r['page']
                            for name in ('average', 'fin_interest_income', 'fin_interest_expense')
                            for r in metrics.get(name, {}).get('rows', [])
                        } | {ratios[k]['row']['page'] for k in ('spread','nim') if k in ratios}
                    ),
                )


def operating_readout(doc, ledger, quotes, evidence):
    """Recompute quotes with their original cells on both authoring and replay."""
    if not ledger['issuer'].get('operating_evidence_version'):
        return
    facts = ledger['facts']

    def v(k):
        return D(facts[k]['yuan'])

    if ledger['issuer']['statement_format'] != 'bank':
        from economic_tables import operating_mix, operating_context

        tables = operating_mix(doc, ledger)
        if not tables:
            return
        evidence['mix'] = tables
        for tab in tables:
            if tab['axis'] in ('产品','服务'):
                lines = [x for x in tab['rows'] if {'growth','points'} <= x['cells'].keys()]
                def points(x):
                    return D(x['cells']['points'][:-1])
                if lines and min(map(points,lines)) < 0 < max(map(points,lines)):
                    def describe(x):
                        c=x['cells']
                        verb='上升' if points(x)>0 else '下降'
                        return (f"{x['label']}收入同比{c['growth']}，毛利率{verb}"
                                f"{abs(points(x))}个百分点至{c['rate']}")
                    # Rank economically significant movements, not tiny extremes.
                    def weight(x):
                        sales,cost=map(D,x['amounts'])
                        return (abs(sales),abs(sales-cost))
                    positives=max((x for x in lines if points(x)>0),key=weight)
                    negatives=max((x for x in lines if points(x)<0),key=weight)
                    scope='' if tab['complete'] else '表列项目只覆盖部分业务。'
                    quotes['profit_segment']=describe(positives)+'；'+describe(negatives)+'。'+scope
                    continue
            if not tab['complete']:
                continue
            if (
                len(tab['rows']) == 1
                and 'points' in tab['rows'][0]['cells']
                and 'cogs_prior' in facts
                and 'rev_prior' in facts
                and v('rev_prior') > 0
            ):
                cell = tab['rows'][0]['cells']
                now, old = [100 * (1 - v('cogs' + s) / v('rev' + s)) for s in ('', '_prior')]
                quotes['profit_precision'] = (
                    f"按合并原元复算，毛利率从{old:.2f}%变为{now:.2f}%，变化{now-old:+.2f}个百分点。"
                    f"第{tab['header']}页{tab['axis']}表列示变化{D(cell['points'][:-1]):+.2f}个百分点。"
                    "披露值与复算值分别保留，不按舍入的增速倒算上期成本。"
                )
            if tab['axis'] == '产品':
                compression = [
                    r
                    for r in tab['rows']
                    if D(r['cells'].get('growth', '0%')[:-1]) > 0
                    and D(r['cells'].get('points', '0%')[:-1]) < 0
                ]
                if compression:
                    r = max(compression, key=lambda line: D(line['amounts'][0]))
                    c = r['cells']
                    quotes['profit_segment'] = (
                        f"{r['label']}收入同比增长{c['growth']}，毛利率却下降{abs(D(c['points'][:-1]))}个百分点至{c['rate']}。"
                        "增收不等于单位盈利改善。"
                    )
            elif tab['axis'] in ('地区', '区域'):
                falling = [r for r in tab['rows'] if D(r['cells'].get('growth', '0%')[:-1]) < 0]
                if falling:
                    item = min(falling, key=lambda r: D(r['cells']['growth'][:-1]))
                    c = item['cells']
                    quotes['profit_geography'] = (
                        f"{item['label']}收入同比下降{abs(D(c['growth'][:-1]))}%，本期毛利率{c['rate']}。"
                    )
        context = operating_context(doc, ledger)
        if context:
            quotes['profit_initiatives'] = ''.join(
                f"第{x['page']}页，管理层称“{x['raw']}”。" for x in context
            ) + ("现有分部表没有单独量化这些进展的利润贡献。后续需用分项收入和成本检验其盈利能力。")
            evidence['initiatives'] = context
        return
    from disclosure_checks import bank_tables

    info = bank_tables(doc, ledger)
    if not info:
        return
    evidence['bank_metrics'] = info
    ratios = info.get('ratios', {})

    def move(k):
        a, b = ratios[k]['values']
        return f'{b}%→{a}%'

    if {'roa', 'roe'} <= ratios.keys() and v('parent_net_prior') > 0:
        growth = 100 * delta(ledger, 'parent_net') / v('parent_net_prior')
        quotes['profit_return'] = (
            f"归母净利润同比{growth:+.2f}%，加权平均净资产收益率（ROE）{move('roe')}，"
            f"总资产收益率（ROA）{move('roa')}。"
        )
        if growth > 0 and all(
            D(ratios[k]['values'][0]) < D(ratios[k]['values'][1]) for k in ('roe', 'roa')
        ):
            quotes['profit_return'] += '利润增加，但每单位净资产和总资产产生的回报均下降。'
    if {'npl', 'coverage', 'capital'} <= ratios.keys():
        cap = info.get('capital_sentence')
        buffer = f"期末核心一级资本充足率{cap['values'][0]}%（第{cap['page']}页）。" if cap else ''
        quotes['profit_buffer'] = (
            f"上年末至本期末，不良贷款率{move('npl')}，拨备覆盖率{move('coverage')}，资本充足率{move('capital')}。"
            + buffer
        )
        if all(
            D(ratios[k]['values'][0]) < D(ratios[k]['values'][1]) for k in ('npl', 'coverage', 'capital')
        ):
            quotes['profit_buffer'] += '不良率略降，但拨备对不良贷款的覆盖和资本缓冲同步收窄。'
    if 'efficiency' in ratios:
        dates = ratios['efficiency']['dates']
        quotes['profit_efficiency'] = (
            f"成本收入比按表列{dates[1]}与{dates[0]}比较，为{move('efficiency')}。"
        )
        if D(ratios['efficiency']['values'][0]) < D(ratios['efficiency']['values'][1]):
            quotes['profit_efficiency'] += '每百元收入负担的管理成本降低，但效率改善不能代替资本补充。'
    if 'average' in info and not ledger.get('table_evidence', {}).get('daily'):
        a = info['average']['values']

        def level(k):
            value, rate = a[k]
            return f"{k}平均余额{D(value)/10**8:,.2f}亿元，平均利率{rate}%"

        quotes['profit_snapshot'] = level('生息资产') + '，' + level('付息负债') + '。'
        if 'spread' in ratios and 'nim' in ratios:
            quotes['profit_snapshot'] += (
                f"表列净利差{ratios['spread']['values'][0]}%反映两端利率之差，"
                f"净息差{ratios['nim']['values'][0]}%衡量净利息收入相对平均生息资产的水平。"
            )
    if {'fin_interest_income', 'fin_interest_expense'} <= info.keys():
        a = delta(ledger, 'fin_interest_income')
        b = -delta(ledger, 'fin_interest_expense')
        if a + b != delta(ledger, 'nii'):
            raise ValueError('BANK_INTEREST_NET_DRIFT')
        quotes['profit_receipts'] = (
            f"收息贡献{billions(a)}，付息变动贡献{billions(b)}，两者合计{billions(a+b)}。"
        )
    if {'credit_impairment', 'rev', 'nii'} <= facts.keys():
        prior = v('rev_prior') - v('nii_prior')
        loss = abs(v('credit_impairment_prior'))
        if prior > 0 and loss and v('credit_impairment') <= 0 and v('credit_impairment_prior') < 0:
            non = delta(ledger, 'rev') - delta(ledger, 'nii')
            diff = abs(v('credit_impairment')) - loss
            quotes['profit_offsets'] = (
                f"非息净收入同比{non/prior*100:+.2f}%（{billions(non)}），"
                f"信用减值损失金额同比{diff/loss*100:+.2f}%（{billions(diff)}）。"
                "前者改变收入，后者计入营业支出，不能重复扣减。"
            )
