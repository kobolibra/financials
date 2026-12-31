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
        # A useful offset need not reverse the result. Keep the existing lead chart.
        discussion = [quote("balance"), quote("test")]
        if detail:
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
        if quotes.get("profit_" + k) and detail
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
        analysis=quote("detail") if detail else quote("test"),
        counter=(
            quote("test")
            if detail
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
                for info in detail.values()
                for n in range(info["start"], info["end"] + 1)
            }
        ),
    )
    if any(0 < abs(x["change"]) < 1000000 for x in lines):
        chart["display_unit"] = "万元"
    index = 1 if bank else 2
    figures.insert(index, chart)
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
        and any(
            f["id"] == "gross-profit-change" and "[quote:gross_split]" in f["analysis"]
            for f in figures
        )
    ):
        draft["order"].remove(duplicate)
        draft["roles"].pop(duplicate)
        figures[:] = [f for f in figures if f["id"] != duplicate]


def cash_summary(ledger):
    change = delta(ledger, "cfo") - delta(ledger, "cash_capex")
    capex = -delta(ledger, "cash_capex")
    f = ledger["facts"]
    if (
        not change
        or change * capex <= 0
        or any(D(f["cash_capex" + s]["yuan"]) < 0 for s in ("", "_prior"))
    ):
        return {}
    old, now = [
        D(f["cfo" + s]["yuan"]) - D(f["cash_capex" + s]["yuan"]) for s in ("_prior", "")
    ]
    return {
        "profit_cash": f"经营现金扣除购建付现后，余量从{amount(old)}变为{amount(now)}。"
        f"购建{'少付' if capex>0 else '多付'}{abs(capex)/10000:,.2f}万元，占余量变动的{capex/change:.2%}。"
        f"经营现金净额贡献{amount(change-capex)}。"
    }
