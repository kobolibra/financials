"""Consolidated evidence only. A statement layout does not determine business scope."""

from decimal import Decimal as D
import re

import analysis_workbook as aw
import research_capabilities as rc

ROUTES = ("trust", "financial_group", "securities")
MIX = {
    "rev": "营业收入",
    "fin_interest_income": "利息收入",
    "nii": "利息净收入",
    "fee_net": "手续费及佣金净收入",
    "fee_income": "手续费及佣金收入",
    "earned_premium": "已赚保费",
}
CASH = ("fincf_deposits_in", "fincf_deposits_out", "fincf_loans_out", "fincf_loans_decrease_in")


def identify(ledger, pages):
    issuer, facts = ledger["issuer"], ledger["facts"]
    if not issuer.get("offline_candidate") or issuer.get("research_contract") != "SOURCE_BOUND_V1":
        return
    fmt = issuer.get("statement_format")
    if fmt == "general" and rc.financial_business_sector(ledger):
        evidence = rc.consolidated_finance_evidence(ledger)
        if evidence["status"] == "CONSOLIDATED_REVENUE_ONLY":
            return dict(model="financial_group", evidence=evidence)
    if (
        fmt != "bank"
        or "银行" in issuer.get("name", "")
        or rc.declared_business_model(issuer) == "bank"
        or {"deposits", "deposits_prior"} & facts.keys()
    ):
        return
    # Business declaration, not a single mention in a counterparty list.
    for page, text in pages.items():
        for sentence in re.split(r"[。！？；]", re.sub(r"\s+", "", text)):
            if (
                "信托" in sentence
                and "固有业务" in sentence
                and "中介业务" in sentence
                and re.search("主营|主要业务|主要从事|从事的主要|为主|经营范围|业务包括", sentence)
                and not re.search("子公司|被投资|联营企业|本行|控股股东", sentence)
                and ("信托" in issuer["name"] or re.search("本公司|本集团|公司主营", sentence))
            ):
                return dict(model="trust", page=page, disclosure=sentence)


def verify(ledger, doc):
    marker = ledger.get("financial_scope")
    if marker:
        pages = {p.number + 1: p.get_text() for p in doc} if marker["model"] == "trust" else {}
        if marker != (
            securities_scope(ledger, doc) if marker["model"] == "securities" else identify(ledger, pages)
        ):
            raise ValueError("FINANCIAL_SCOPE_SOURCE_DRIFT")
        components(ledger)


def components(ledger):
    from sector_analysis import bank_revenue

    marker, facts = ledger["financial_scope"], ledger["facts"]
    book = aw.Book(ledger)
    if marker["model"] == "securities":
        return securities_components(ledger)
    trust = marker["model"] == "trust"
    if trust:
        if (
            ledger["issuer"].get("statement_format") != "bank"
            or "银行" in ledger["issuer"]["name"]
            or {"deposits", "deposits_prior"} & facts.keys()
            or not marker.get("page")
        ):
            raise ValueError("TRUST_MODEL_CONFLICT")
        evidence = bank_revenue(book)
        if evidence["status"] != "EXACT":
            raise ValueError("TRUST_REVENUE_UNPROVEN")
        rows = [(r["key"], r["label"], 1) for r in evidence["rows"] if r["key"] != "rev"]
        rows.append(("opex_total", "营业支出", -1))
        target = "operating_profit"
    else:
        evidence = rc.consolidated_finance_evidence(ledger)
        if (
            ledger["issuer"].get("statement_format") != "general"
            or not rc.financial_business_sector(ledger)
            or evidence["status"] != "CONSOLIDATED_REVENUE_ONLY"
            or marker.get("evidence") != evidence
        ):
            raise ValueError("CONSOLIDATED_SCOPE_DRIFT")
        rows = [(v["key"], MIX[v["key"]], 1) for v in evidence["components"]]
        target = "total_rev"
    required = {k for k, _, _ in rows} | {
        "rev",
        target,
        "operating_profit",
        "pretax",
        "net_profit",
        "parent_net",
        "cfo",
    }
    if trust:
        required.update(("fin_interest_income", "fin_interest_expense"))
    if "nci" in facts or "nci_prior" in facts:
        required.add("nci")
    for k in required:
        if not book.pair(k) or any(
            facts[k + s].get("classification") != "DISCLOSED"
            or not facts[k + s].get("page")
            or facts[k + s].get("source_sha256") != ledger["source"]["original_bytes_sha256"]
            for s in ("", "_prior")
        ):
            raise ValueError("FINANCIAL_PAIR_UNPROVEN " + k)
    for i in range(2):
        if sum(book.pair(k)[i] * s for k, _, s in rows) != book.pair(target)[i]:
            raise ValueError("FINANCIAL_SCOPE_RESIDUAL")
        difference = book.pair("net_profit")[i] - book.pair("parent_net")[i]
        if difference and "nci" not in required or "nci" in required and difference != book.pair("nci")[i]:
            raise ValueError("FINANCIAL_ATTRIBUTION_CONFLICT")
    return target, rows


def questions(ledger):
    target, rows = components(ledger)
    parts = [k for k, _, _ in rows]
    if ledger["financial_scope"]["model"] == "securities":
        return [
            ("哪类服务带动净手续费变化？", ["fee_net", *(k for k, _ in FEES)]),
            (revenue_test(ledger, rows)[-1], [target, *parts]),
            (
                "营业收入怎样传导到归母利润？",
                [
                    target,
                    "opex_total",
                    "admin_fin",
                    "operating_profit",
                    "nonop_income",
                    "nonop_expense",
                    "income_tax",
                    "nci",
                    "parent_net",
                ],
            ),
            ("哪一笔收付对经营现金变化影响最大？", ["cfo", "op_inflow", "op_outflow", *cash_keys(ledger)]),
            ("投资与估值的变化能否相互抵消？", ["investment_income", "fair_value"]),
            ("管理费变化能代表全部营业支出变化吗？", ["opex_total", "admin_fin"]),
            ("投资收益能否等同于自营交易收益？", ["investment_income"]),
            ("下期怎样检验收入变化的主因？", [target, *parts]),
        ]
    trust = target == "operating_profit"
    return [
        (
            "净利息与手续费走势一致吗？" if trust else "营业收入能代表合并总额吗？",
            ["nii", "fee_net", "rev"] if trust else ["total_rev", "rev"],
        ),
        ("哪些项目改变了营业利润？" if trust else "哪些分项改变了营业总收入？", [target, *parts]),
        ("合并利润中多少归属母公司？", ["operating_profit", "pretax", "net_profit", "parent_net"]),
        ("经营净额能代表可支配资金吗？", ["cfo", "net_profit"]),
        ("哪些变化可能逆转？", parts),
        ("合并披露能否拆成分部业绩？", ["rev", target]),
        ("哪些项目需要回到附注？", parts),
        ("下期如何检验判断？", [target, *parts]),
    ]


def workbook(ledger, wb):
    target, rows = components(ledger)
    book = aw.Book(ledger)
    bridge = []
    for k, label, sign in rows:
        a, b = book.pair(k)
        bridge.append(
            dict(
                name=label,
                current=str(sign * a),
                prior=str(sign * b),
                change=str(sign * (a - b)),
                proof=aw.yoy_calc("effect_" + str(len(bridge)), [(k, sign)], book),
            )
        )
    bases = dict(
        parent=max(map(abs, book.pair("parent_net"))),
        parent_change=abs(book.flow("parent_net") - book.flow("parent_net", True)),
        revenue=abs(book.flow("rev" if target == "operating_profit" else target)),
    )
    wb["tensions"] = [
        aw._rank(
            dict(
                id=r["proof"]["id"],
                topic="profit",
                impact_yuan=r["change"],
                headline=r["name"],
                calculations=[r["proof"]],
                evidence_to_read=["合并利润表、经营范围和现金流量表"],
                suggested_candidates=["scope-change"],
                competing_explanations=[x["name"] for x in bridge if x != r],
                source_fact_keys=aw.calc_keys([r["proof"]]),
            ),
            bases,
        )
        for r in bridge
    ]
    wb["tensions"].sort(key=lambda t: -abs(D(t["impact_yuan"])))
    wb["question_matrix"] = [
        dict(id=f"Q{i}", question=q, machine_evidence="AVAILABLE", author_decision="TODO", note=None)
        for i, (q, _) in enumerate(questions(ledger), 1)
    ]
    wb.update(
        status="FINANCIAL_SCOPE_REVIEW_REQUIRED",
        operating_components=bridge,
        financial_scope=ledger["financial_scope"],
        headline=aw.headline(book, wb["sector_route"]),
    )
    return wb


def exhibits(ledger, wb):
    target, rows = components(ledger)
    trust = target == "operating_profit"
    label = "营业利润" if trust else "营业总收入"

    def compare(ident, nav, lines):
        return dict(
            id=ident,
            nav=nav,
            family="comparison",
            common_scale=True,
            periods=[ledger["issuer"][k] for k in ("comparative_period", "fiscal_period")],
            pairs=[[text, k + "_prior", k] for k, text in lines],
        )

    broker = ledger["financial_scope"]["model"] == "securities"
    if broker:
        scope = compare("scope", "收费业务", [("fee_net", "净手续费合计"), *FEES])
    else:
        scope = compare(
            "scope",
            "收入范围",
            (
                [("rev", "营业收入"), ("nii", "利息净收入"), ("fee_net", "手续费及佣金净收入")]
                if trust
                else [("total_rev", label)] + [(k, n) for k, n, _ in rows]
            ),
        )
    if trust:
        scope["note_pages"] = [ledger["financial_scope"]["page"]]
    bridge = [["上期" + label, target + "_prior", "start"]]
    components_order = wb["operating_components"]
    if broker:
        components_order = sorted(components_order, key=lambda r: -abs(D(r["change"])))
    for r in components_order:
        bridge.append([r["name"], [[k, int(s)] for k, s in r["proof"]["terms"]], "step"])
    bridge.append(["本期" + label, target, "total"])
    cash = [("net_profit", "合并净利润"), ("cfo", "经营现金净额")]
    cash.extend((k, ledger["facts"][k]["label"]) for k in CASH if rc.pair_ok(ledger, k))
    result = [
        scope,
        dict(
            id="scope-change",
            nav=label + "变动",
            family="signed_bridge",
            rows=bridge,
            adaptive_layout="BRIDGE_LABEL_CLEARANCE_V1",
        ),
        compare(
            "attribution",
            "利润归属",
            [
                ("operating_profit", "营业利润"),
                ("pretax", "利润总额"),
                ("net_profit", "合并净利润"),
                ("parent_net", "归母净利润"),
            ],
        ),
        compare("cash-boundary", "资金性质", cash),
    ]
    if broker:
        result[2] = dict(
            id="attribution",
            nav="归母变动",
            family="signed_bridge",
            rows=parent_bridge(),
            adaptive_layout="BRIDGE_LABEL_CLEARANCE_V1",
        )
        pairs = cash_breakdown(ledger)[0]
        selected = pairs[:4]
        result[3] = compare(
            "cash-boundary",
            "经营收付",
            [
                (k, ("流入 · " if sign > 0 else "流出 · ") + ledger["facts"][k]["label"])
                for k, sign, _ in selected
            ],
        )
        result.append(
            compare(
                "markets",
                "投资与估值",
                [
                    (k, n)
                    for k, n in [
                        ("investment_income", "投资收益"),
                        ("fair_value", "公允价值变动"),
                        ("fx_gain", "汇兑损益"),
                    ]
                    if rc.pair_ok(ledger, k)
                ],
            )
        )
        marker = ledger["financial_scope"]
        for i, kind in ((2, "income_tax"), (3, "cfo")):
            if kind in marker:
                result[i]["note_pages"] = [marker[kind]["page"]]
        result[3]["note_pages"] = sorted(
            set(result[3].get("note_pages", [])) | set(cash_grid(ledger)["pages"])
        )
        if marker.get("quarter"):
            result[1]["note_pages"] = [marker["quarter"]["header"]["page"]]
    return result


def cash_keys(ledger):
    return [k for k, _, _ in cash_breakdown(ledger)[0]]


def coverage(ledger, figures):
    from source_publication import cited

    out = []
    for spec in exhibits(ledger, aw.build(ledger)):
        hits = [f for f in figures if f["id"] == spec["id"]]
        if len(hits) != 1 or any(hits[0].get(k) != v for k, v in spec.items() if k != "nav"):
            raise ValueError("FINANCIAL_FIGURE_DRIFT " + spec["id"])
        if ledger["financial_scope"]["model"] == "securities" and spec["id"] == "cash-boundary":
            if hits[0].get("operating_tables") != [cash_grid(ledger)]:
                raise ValueError("SECURITIES_CASH_RECONCILIATION_DRIFT")
        out.append(
            dict(
                topic=spec["id"],
                source_keys=cited(spec),
                figures=[spec["id"]],
                status="COVERED_WITH_SOURCE_KEYS",
            )
        )
    return out


def compile_finance(ledger, wb, doc):
    import v2_builder as vb

    verify(ledger, doc)
    target, _ = components(ledger)
    book = aw.Book(ledger)
    trust = target == "operating_profit"
    if trust:
        from bank_candidate import expense_evidence

        proof = expense_evidence(doc, ledger)
        if proof:
            ledger["bank_expense_evidence"] = proof
    label = "营业利润" if trust else "营业总收入"

    def delta(key):
        a, b = book.pair(key)
        return a - b

    rows = wb["operating_components"]
    change = delta(target)
    ranked = sorted(rows, key=lambda row: -abs(D(row["change"])))
    driver = next((r for r in ranked if D(r["change"]) * change > 0), ranked[0])
    rival = next(r for r in ranked if r != driver)
    proof = driver["proof"]
    name = driver["name"]
    qs = questions(ledger)
    keys = sorted({k + s for _, ks in qs for k in ks for s in ("", "_prior")})
    calcs = [r["proof"] for r in rows]
    claims = {
        c["id"]: dict(
            expression=[[k, int(s)] for k, s in c["terms"]], scale=100000000, decimals=2, signed=True
        )
        for c in calcs
    }

    def contribution(r):
        return r["name"] + "贡献 {{" + r["proof"]["id"] + "}} 亿元"

    test = "下期重新排序，若" + name + "方向变化，或其他同向项目追平、超过它，须重估贡献排序。"
    alternative = "同时核对" + rival["name"] + "的变化，避免把合并变化全部归给" + name + "。"
    title = qs[1][0]
    answer = contribution(driver) + "，" + contribution(rival) + "。"
    broker = ledger["financial_scope"]["model"] == "securities"
    if broker:
        copy = securities_copy(ledger, claims)
        head, basis, limit = copy[0]
        answer = copy[1][1]
        challenge = copy[4][1]
        money = copy[3][1]
        alternative = copy[4][2]
        if change * (change - D(driver["change"])) < 0:
            test += "固定该项后若收入与原来同向，便不再由它决定增减方向。"
        if proof["terms"][0][0] == "fair_value":
            alternative = (
                "估值变化可能伴随处置和汇兑变化。先核对投资、估值、汇兑合计，再检查是否有同一组合的对冲披露。"
            )
        elif proof["terms"][0][0] == "fee_net":
            alternative = "把经纪收入与成交额、投行收入与承销规模、资管收入与平均管理规模分别比较，再区分规模、费率和业务组合。"

    elif trust:
        basis = "合并利润表列示固有及中介业务损益，未把受托资产规模计入合并收入。"
        head = "利息净收入同比 [d:nii] 亿元，手续费及佣金净收入同比 [d:fee_net] 亿元。"
        limit = "净手续费可能含不同类型的服务，不能全部归给受托业务。"
        challenge = "核对自营估值、利息收支与受托报酬各自的持续性。"
        if book.pair("fair_value"):
            claims["without_mark"] = dict(
                expression=[
                    ["operating_profit", 1],
                    ["operating_profit_prior", -1],
                    ["fair_value", -1],
                    ["fair_value_prior", 1],
                ],
                scale=100000000,
                decimals=2,
                signed=True,
            )
            challenge = "剔除公允价值变动损益的增量，营业利润同比变动为 {{without_mark}} 亿元。"
            if change * (change - delta("fair_value")) < 0:
                challenge += "方向反转，估值贡献的持续性要与收费业务分开核验。"
        money = "合并经营净额不能代表受托产品回款，受托财产与固有资金须分别看。"
    else:
        basis = "按合并报表列示的金融项目和营业收入逐项相加，避免把营业收入单行当作集团总额。"
        head = "营业收入同比 [d:rev] 亿元，营业总收入同比 [d:total_rev] 亿元。"
        claims["financial_delta"] = dict(
            expression=[["total_rev", 1], ["total_rev_prior", -1], ["rev", -1], ["rev_prior", 1]],
            scale=100000000,
            decimals=2,
            signed=True,
        )
        limit = "合并列示不提供各业务之间抵销的分摊，不能据此推断各分部利润。"
        challenge = "金融项目合计变动 {{financial_delta}} 亿元。"
        if delta("rev") * change < 0:
            challenge += "金融项目反向变化超过了营业收入单行的变动，导致两种收入口径方向相反。"
        money = "经营净额包含金融业务资金，不能据此推断工业回款或可分配现金。"
        partial = [
            k + s
            for k in CASH
            for s in ("", "_prior")
            if k + s in ledger["facts"] and not rc.pair_ok(ledger, k)
        ]
        for k in partial:
            f = ledger["facts"][k]
            money += (
                ("上期" if k.endswith("_prior") else "本期")
                + f["label"]
                + " [y:"
                + k
                + "] 亿元，缺可比列，不求同比。"
            )
    copy = (
        copy
        if broker
        else [
            (head, basis, limit),
            (label + "同比 [d:" + target + "] 亿元。", answer, challenge),
            (
                "合并净利润 [y:net_profit] 亿元，归母净利润 [y:parent_net] 亿元。",
                "营业利润同比 [d:operating_profit] 亿元，税前利润同比 [d:pretax] 亿元，归母同比 [d:parent_net] 亿元。",
                "营业外项目、所得税和少数股东损益影响不同层次，不将税前贡献直接作为归母贡献。",
            ),
            ("合并经营现金净额 [y:cfo] 亿元。", money, "资金收付和利润确认时点不同，净流入也未必可以分配。"),
        ]
    )
    thesis = dict(
        id="profit",
        question=title,
        conclusion=answer,
        mechanism=basis,
        strongest_alternative=alternative,
        evidence_status="ACCOUNTING_ATTRIBUTION",
        calculations=calcs,
        source_fact_keys=keys,
        argument=dict(driver=proof["id"], rival=rival["proof"]["id"]),
        discriminating_evidence=dict(status="SOURCE_FACTS", source_fact_keys=aw.calc_keys([rival["proof"]])),
        next_disclosure_test=dict(
            period=str(int(ledger["issuer"]["fiscal_period"][:4]) + 1)
            + ledger["issuer"]["fiscal_period"][4:],
            metric=name + "对" + label + "的同比贡献",
            baseline_calc=proof["id"],
            baseline_yuan=proof["expected_yuan"],
            threshold_yuan="0",
            operator="LE" if D(driver["change"]) > 0 else "GE",
            falsifies_when=test,
        ),
    )
    answers = [head, answer, copy[2][1], money, challenge, limit, alternative, test]
    if broker:
        answers = [head, answer, copy[2][1], money, challenge, copy[2][0], alternative, test]
    brief = aw.brief_draft(ledger, wb, limit=0)
    brief.update(
        status="OFFLINE_RESEARCH",
        theses=[thesis],
        question_review={
            f"Q{i+1}": dict(decision="B", source_fact_keys=ks, thesis_id="profit", answer=answers[i])
            for i, (_, ks) in enumerate(qs)
        },
        workbook_review={
            r["proof"]["id"]: dict(
                decision="support",
                thesis_id="profit",
                reason=r["name"] + "按两期实际列示方向纳入" + label + "变化。",
            )
            for r in rows
        },
        editorial_selection=dict(
            version=2,
            lead_thesis_id="profit",
            candidates=[
                dict(question=title, decision="lead", source_fact_keys=keys, rationale=basis),
                dict(question=qs[3][0], decision="support", source_fact_keys=qs[3][1], rationale=money),
            ],
            lead_exhibit=dict(
                figure_id="scope-change",
                answer=answer,
                alternative="两期总额比较",
                tradeoff="变动桥按符号保留相反方向的项目，并与原表两期合计闭合。",
            ),
        ),
    )
    figures = exhibits(ledger, wb)
    for i, (f, (takeaway, body, boundary)) in enumerate(zip(figures, copy)):
        f.update(
            eyebrow="合并口径 · 同期对照",
            question=qs[i][0],
            takeaway=takeaway,
            analysis=body,
            counter=boundary,
            trend=test if i == 1 else "下期按相同范围复核" + f["nav"] + "的变动。",
        )
    draft = vb.offline_draft(ledger, rc.assess(ledger))
    draft.update(
        new_figures=figures,
        order=[f["id"] for f in figures],
        roles={f["id"]: "primary" if i == 0 else "secondary" for i, f in enumerate(figures)},
        glance=(
            [head, "[quote:broker_period]", "[quote:broker_capital]"]
            if broker
            else [head, challenge, copy[3][0] + money]
        ),
    )
    draft["article"].update(
        evidence_spread="SOURCE_BOUND_V1",
        title=title,
        deck=copy[1][0] + answer,
        thesis=dict(title="合并口径的边界", body=challenge + basis + limit),
        quantified_claims=claims,
        metrics=[
            dict(
                label=ledger["facts"][k]["label"],
                value="[y:" + k + "] 亿元",
                context="同比 [d:" + k + "] 亿元",
            )
            for k in (
                ("rev", "operating_profit", "parent_net")
                if trust
                else (
                    "total_rev",
                    revenue_test(ledger, components(ledger)[1])[0] if broker else "rev",
                    "parent_net",
                )
            )
        ],
        essays=[
            dict(
                id="challenge",
                eyebrow="复核条件",
                title=qs[7][0],
                paragraphs=["替代解释。" + alternative, "下一期验证。" + test],
            )
        ],
        notes=[
            dict(theme=q, pages=sorted({book.page(k) for k in ks}), finding=body, boundary=boundary)
            for (q, ks), (_, body, boundary) in zip(qs, copy)
        ],
        accounting_identities=[
            dict(
                name=label,
                left=target,
                right=(
                    [["rev", 1], ["opex_total", -1]]
                    if trust
                    else [[k, 1] for k, _, _ in components(ledger)[1]]
                ),
            )
        ],
    )
    if broker:
        draft["article"].update(
            calculations=["broker_evidence"],
            thesis=dict(title="换一个项目固定，结论会变吗？", body="[quote:broker_flip]"),
            essays=[
                dict(
                    id="challenge",
                    eyebrow="下期检验",
                    title=qs[7][0],
                    paragraphs=[
                        "替代解释。" + alternative,
                        "下一期检验。" + test,
                    ],
                )
            ],
        )
        for i in (2, 3):
            draft["article"]["notes"][i]["pages"].extend(figures[i].get("note_pages", []))
        draft["article"]["notes"][1]["pages"].extend(figures[1].get("note_pages", []))
        for fig, trend in zip(
            figures,
            [
                limit,
                test,
                "下期比较营业利润与税前利润的差距，复核应税收入与所得税费用是否同向变化。",
                "下期按同一现金流量表复核最大收付项。若其贡献反向，再核对回购到期与客户净存入。",
                "把交易处置、持有估值与汇率变化分开跟踪。",
            ],
        ):
            fig["trend"] = trend
        figures[0]["trend"] = "下期对照客户成交、承销项目和管理规模，分别检验三条收费线。"
        figures[1]["identity"] = "从零起算，只累计顶层项目的同比贡献。手续费子项已含在净额中。"
        figures[2][
            "identity"
        ] = "营业利润变化加营业外净额变化，扣除所得税和少数股东损益的变化，得到归母增减。"
        figures[3][
            "identity"
        ] = "图中按同比影响绝对额选取收付，金额为原表水平。下表将流出转为负号后逐项对账。"
    return brief, draft


FEES = [("brokerage_fee", "经纪"), ("underwriting_fee", "投行"), ("asset_management_fee", "资管")]
RISKS = ("净资本", "各项风险资本准备之和", "风险覆盖率", "资本杠杆率", "流动性覆盖率", "净稳定资金率")


def capital_rows(rows, scale, prefix):
    result = {}
    for row in rows[1:]:
        name, *cells = row["text"]
        key = re.sub(r"[（(]%[）)]$", "", name)
        if key not in RISKS:
            continue
        ratio = key not in RISKS[:2]
        if (
            key in result
            or ("%" in name) != ratio
            or len(cells) != 2
            or not all(re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", x) for x in cells)
        ):
            raise ValueError("SECURITIES_RISK_CELL " + key)
        values = [str(D(x.replace(",", "")) * (1 if ratio else scale)) for x in cells]
        result[key] = dict(row=row, values=values, unit="%" if ratio else "元")
    if not set(RISKS) <= result.keys():
        raise ValueError("SECURITIES_PARENT_METRICS_MISSING")
    for i in (0, 1):
        capital, risk, cover = [D(result[k]["values"][i]) for k in RISKS[:3]]
        if risk <= 0 or abs(capital * 100 / risk - cover) > D(5).scaleb(cover.as_tuple().exponent - 1):
            raise ValueError("SECURITIES_COVERAGE_DRIFT")
    return dict(scope="parent", heading=prefix[-46:], header=rows[0], metrics=result)


def securities_scope(ledger, doc):
    from table_evidence import ruled
    from statement_extract import unit_of

    f, issuer = ledger["facts"], ledger["issuer"]
    basis = rc.periods(issuer)
    if not basis or not rc.pair_ok(ledger, "total_rev") or not f["total_rev"].get("page"):
        raise ValueError("SECURITIES_TOTAL_UNPROVEN")
    marker = dict(
        model="securities", sha=issuer["filing_sha256"], dates=[basis["stock_current"], basis["stock_prior"]]
    )
    for i in range(f["total_rev"]["page"] - 1):
        pg = doc[i]
        text = re.sub(r"\s+", "", pg.get_text())
        if not any(k in text for k in ("风险覆盖率", "年初至报告期末", "所得税费用")):
            continue
        for prefix, rows in ruled(pg):
            h = rows[0]["text"]
            for row in rows:
                cells = row["text"]
                if (
                    len(cells) == 3
                    and "主要原因" in h[-1]
                    and "变动比例" in h[1]
                    and re.fullmatch("经营活动产生的现金流量净额[_（(]?年初至报告期末[）)]?", cells[0])
                    and rc.pair_ok(ledger, "cfo")
                ):
                    prior = D(f["cfo_prior"]["yuan"])
                    pct = cells[1].rstrip("%")
                    if prior > 0 and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", pct):
                        if "cfo" in marker or abs((D(f["cfo"]["yuan"]) / prior - 1) * 100 - D(pct)) > D(
                            "0.5"
                        ).scaleb(D(pct).as_tuple().exponent):
                            raise ValueError("SECURITIES_CASH_REASON_CONFLICT")
                        marker["cfo"] = row
                if (
                    len(cells) == 5
                    and cells[0] == "所得税费用"
                    and rc.pair_ok(ledger, "income_tax")
                    and all(re.fullmatch(r"-?[\d,]+(?:\.\d+)?", n) for n in cells[1:3])
                    and all(
                        D(cells[j].replace(",", "")) == D(f["income_tax" + s]["yuan"])
                        for j, s in ((1, ""), (2, "_prior"))
                    )
                    and "所致" in cells[-1]
                    and "母公司" not in prefix[-48:]
                ):
                    if "income_tax" in marker:
                        raise ValueError("SECURITIES_TAX_REASON_AMBIGUOUS")
                    marker["income_tax"] = row
            scale = unit_of(prefix[-30:], strict=False)
            if not scale or "外币" in prefix[-30:]:
                continue
            if (
                len(h) == 3
                and h[1] in ("本报告期末", "期末", "本期末")
                and h[2] in ("上年度末", "上年末")
                and re.search(r"母公司(?:的|口径)?净资本及风险控制指标[^。]{0,32}$", prefix)
            ):
                if "risk" in marker:
                    raise ValueError("SECURITIES_MULTIPLE_RISK_TABLES")
                marker["risk"] = capital_rows(rows, scale, prefix)
                confirmed = re.search(r"报告期内，公司净资本等主要风险控制指标均符合监管要求[^。]*。", text)
                if confirmed:
                    marker["risk"]["disclosure"] = confirmed.group()
            if (
                len(h) == 5
                and h[1] in ("本报告期", "第三季度", "本季度")
                and h[3] == "年初至报告期末"
                and h[2].startswith((h[1] + "比上年同期", h[1] + "同比"))
                and h[4].startswith(("年初至报告期末比上年同期", "年初至报告期末同比"))
                and all("%" in h[j] for j in (2, 4))
                and issuer["fiscal_period"].endswith("9M")
                and "母公司" not in prefix[-50:]
            ):
                for row in rows[1:]:
                    if row["text"][0] not in ("营业收入", "营业总收入"):
                        continue
                    _, single, growth, ytd, change = row["text"]
                    prior = D(f["total_rev_prior"]["yuan"])
                    amount = D(f["total_rev"]["yuan"])
                    if (
                        "quarter" in marker
                        or prior <= 0
                        or D(ytd.replace(",", "")) * scale != amount
                        or not all(re.fullmatch(r"[+-]?\d+(\.\d+)?%?", x) for x in (growth, change))
                        or abs((amount / prior - 1) * 100 - D(change.rstrip("%"))) > D(".005")
                    ):
                        raise ValueError("SECURITIES_QUARTER_CONFLICT")
                    marker["quarter"] = dict(
                        row=row,
                        header=rows[0],
                        scale=str(scale),
                        yuan=str(D(single.replace(",", "")) * scale),
                    )
    if "risk" not in marker:
        raise ValueError("SECURITIES_PARENT_CAPITAL_UNPROVEN")
    return marker


PARENT_STEPS = (
    ("营业总收入", (("total_rev", 1),)),
    ("营业总支出", (("opex_total", -1),)),
    ("营业外净额", (("nonop_income", 1), ("nonop_expense", -1))),
    ("所得税", (("income_tax", -1),)),
    ("少数股东损益", (("nci", -1),)),
)


def parent_bridge():
    rows = [["上期归母", "parent_net_prior", "start"]]
    for label, terms in PARENT_STEPS:
        rows.append(
            [label, [[k + s, sign * m] for k, sign in terms for s, m in (("", 1), ("_prior", -1))], "step"]
        )
    return rows + [["本期归母", "parent_net", "total"]]


def revenue_test(ledger, rows):
    """Rank signed top-level changes only. A tie cannot identify a unique lead."""

    def move(k):
        a, b = aw.Book(ledger).pair(k)
        return a - b

    net = move("total_rev")
    ordered = sorted(((k, name, sign * move(k)) for k, name, sign in rows), key=lambda x: -abs(x[2]))
    aligned = [x for x in ordered if net * x[2] > 0]
    primary = (aligned or ordered)[0]
    key, name, impact = primary
    held = net - impact
    tied = len([x for x in aligned if x[2] == impact]) > 1
    direction = "增长" if net > 0 else "下降"
    if not net:
        question = "哪些收入变化相互抵消？"
    elif tied:
        question = f"哪些项目并列推动收入{direction}？"
    elif net * held < 0:
        question = f"若{name}持平，收入还会{direction}吗？"
    else:
        question = f"{name}解释了多少收入{direction}？"
    return key, name, impact, held, question


def cash_breakdown(ledger):
    """A one-sided leg is evidence for one subtotal, never a two-period movement."""
    f = ledger["facts"]
    dates = rc.periods(ledger["issuer"])
    sides = {
        "other_op_in": 1,
        "other_op_out": -1,
        "employee_cash": -1,
        "tax_paid": -1,
        "sales_cash": 1,
        "purchase_cash": -1,
        "tax_refund": 1,
    }
    for key in f:
        stem = key.removesuffix("_prior")
        if stem.startswith("fincf_") and stem.endswith(("_in", "_out")):
            sides[stem] = 1 if stem.endswith("_in") else -1

    def pos(fact):
        return (fact["page"], fact["source_cells"][0]["bbox"][1])

    def value(k):
        return D(f[k]["yuan"])

    paired = []
    residual = []
    for sign, subtotal in [(1, "op_inflow"), (-1, "op_outflow")]:
        rest = [value(subtotal), value(subtotal + "_prior")]
        singles = [[], []]
        for k, direction in sides.items():
            if direction != sign:
                continue
            legs = []
            for i, s in enumerate(("", "_prior")):
                if k + s not in f:
                    continue
                fact = f[k + s]
                if (
                    not rc.fact_ok(f, k + s, "flow", dates["flow_prior" if i else "flow_current"])
                    or fact.get("classification") != "DISCLOSED"
                    or fact.get("table") != "合并现金流量表"
                    or fact.get("source_sha256") != ledger["financial_scope"]["sha"]
                    or pos(fact) >= pos(f[subtotal + s])
                    or (sign < 0 and pos(fact) <= pos(f["op_inflow" + s]))
                ):
                    raise ValueError("SECURITIES_CASH_SCOPE " + k + s)
                legs.append(i)
            if len(legs) == 2:
                if not rc.pair_ok(ledger, k):
                    raise ValueError("SECURITIES_CASH_PAIR " + k)
                a, b = value(k), value(k + "_prior")
                rest[0] -= a
                rest[1] -= b
                paired.append((k, sign, sign * (a - b)))
            elif legs:
                i = legs[0]
                singles[i].append(k + ("_prior" if i else ""))
        if any(sum(value(k) for k in keys) != rest[i] for i, keys in enumerate(singles)):
            raise ValueError("SECURITIES_CASH_UNMAPPED " + subtotal)
        if any(singles):
            residual.append((sign, rest, singles))
    if not paired:
        raise ValueError("SECURITIES_CASH_NO_PAIRS")
    paired.sort(key=lambda x: -abs(x[2]))
    return paired, residual


def cash_grid(ledger):
    f = ledger["facts"]
    paired, residual = cash_breakdown(ledger)

    def amt(key):
        return D(f[key]["yuan"])

    def money(x):
        return f"{x/10**8:+.2f}" if x else "0.00"

    pages = {f[k + s]["page"] for k in ("op_inflow", "op_outflow", "cfo") for s in ("", "_prior")}
    lines = []
    total = amt("cfo") - amt("cfo_prior")
    for k, sign, effect in paired:
        pages.update(f[k + s]["page"] for s in ("", "_prior"))
        lines.append([f[k]["label"], money(sign * amt(k + "_prior")), money(sign * amt(k)), money(effect)])
    for sign, (now, old), singles in residual:
        for keys in singles:
            pages.update(f[k]["page"] for k in keys)
        lines.append(
            [
                "未配对"
                + ("流入" if sign > 0 else "流出")
                + "合计（"
                + "、".join(f[k]["label"].removesuffix("（比较期）") for keys in singles for k in keys)
                + "）",
                money(sign * old),
                money(sign * now),
                money(sign * (now - old)),
            ]
        )
    lines.append(["经营现金净额", money(amt("cfo_prior")), money(amt("cfo")), money(total)])
    grid = dict(
        title="合并经营现金 · 流入为正、流出为负（亿元）",
        labels=["项目", "上年同期", "本期", "同比贡献"],
        rows=lines,
        pages=sorted(pages),
    )
    return grid


def cash_explanation(ledger, claims):
    paired, residual = cash_breakdown(ledger)
    k, sign, impact = paired[0]
    f = ledger["facts"]
    now, before = aw.Book(ledger).pair(k)
    a, b = aw.Book(ledger).pair("cfo")
    total = a - b

    def terms(key, mult=1):
        return [[key, mult], [key + "_prior", -mult]]

    def money(name, expr):
        claims[name] = dict(expression=expr, scale=100000000, decimals=2, signed=True)
        return "{{" + name + "}} 亿元"

    effect = terms(k, sign)
    side = "流出" if sign < 0 else "流入"
    move = "减少" if now < before else "增加" if now > before else "不变"
    desc = (
        f[k]["label"]
        + "从 [y:"
        + k
        + "_prior] 亿元变为 [y:"
        + k
        + "] 亿元，"
        + side
        + move
        + "贡献 "
        + money("cash_effect", effect)
    )
    if total and 0 < impact / total <= 1:
        claims["cash_weight"] = dict(
            expression=effect, denominator=terms("cfo"), scale=1, multiplier=100, decimals=2
        )
        desc += "，占净额变动的 {{cash_weight}}%"
    desc += "。仅固定这一项，经营现金同比变动 " + money("cash_held", terms("cfo") + terms(k, -sign)) + "。"
    if k == "fincf_margin_financing_out" and now < before and now > 0:
        desc += "融出仍在净投放，减少的是新增占款，不能当成存量收回。"
    others = "，".join(
        f[key]["label"] + "贡献 " + money("cash_effect_" + key, terms(key, d)) for key, d, _ in paired[1:3]
    )
    if others:
        desc += others + "。"
    if residual:
        desc += "未配对行按各期小计扣除双期明细列示，横杠不作零值。"
    return desc


def securities_components(ledger):
    from sector_analysis import BANK_LINES

    f, scope = ledger["facts"], ledger["financial_scope"]
    if (
        ledger["issuer"].get("statement_format") != "securities"
        or scope.get("sha") != ledger["source"]["original_bytes_sha256"]
        or scope.get("sha") != ledger["issuer"].get("filing_sha256")
        or scope.get("risk", {}).get("scope") != "parent"
        or not set(RISKS) <= scope["risk"].get("metrics", {}).keys()
    ):
        raise ValueError("SECURITIES_SCOPE_UNPROVEN")
    lines = BANK_LINES + [("hedge_gain", "套期损益")]
    rows = [(k, name, 1) for k, name in lines if k in f or k + "_prior" in f]
    required = {
        "total_rev",
        "nii",
        "fin_interest_income",
        "fin_interest_expense",
        "fee_net",
        "investment_income",
        "fair_value",
        "opex_total",
        "admin_fin",
        "operating_profit",
        "pretax",
        "net_profit",
        "parent_net",
        "nonop_income",
        "nonop_expense",
        "income_tax",
        "nci",
        "op_inflow",
        "op_outflow",
        "cfo",
        *(k for k, _ in FEES),
        *(k for k, _, _ in rows),
    }
    for key in required:
        if not rc.pair_ok(ledger, key) or any(
            f[key + s].get("classification") != "DISCLOSED"
            or f[key + s].get("source_sha256") != scope.get("sha")
            or f[key + s].get("table")
            != ("合并现金流量表" if key in ("op_inflow", "op_outflow", "cfo") else "合并利润表")
            for s in ("", "_prior")
        ):
            raise ValueError("SECURITIES_PAIR_UNPROVEN " + key)
    for suffix in ("", "_prior"):

        def value(k):
            return D(f[k + suffix]["yuan"])

        if (
            sum(value(k) for k, _, _ in rows) != value("total_rev")
            or value("fin_interest_income") - value("fin_interest_expense") != value("nii")
            or value("total_rev") - value("opex_total") != value("operating_profit")
            or value("operating_profit") + value("nonop_income") - value("nonop_expense") != value("pretax")
            or value("pretax") - value("income_tax") != value("net_profit")
            or value("net_profit") - value("nci") != value("parent_net")
            or value("op_inflow") - value("op_outflow") != value("cfo")
        ):
            raise ValueError("SECURITIES_STATEMENT_RESIDUAL")

        def pos(key):
            fact = f[key + suffix]
            if not fact.get("page") or not fact["source_cells"][0].get("bbox"):
                raise ValueError("SECURITIES_SOURCE_POSITION")
            return (fact["page"], fact["source_cells"][0]["bbox"][1])

        top = pos("fee_net")
        end = pos("opex_total")
        if top >= end or not all(top < pos(k) < end for k, _ in FEES):
            raise ValueError("SECURITIES_FEE_HIERARCHY")
        if any(top < pos(k) <= max(pos(child) for child, _ in FEES) for k, _, _ in rows):
            raise ValueError("SECURITIES_FEE_PARENT_CHANGED")
    cash_breakdown(ledger)
    return "total_rev", rows


def securities_copy(ledger, claims):
    book = aw.Book(ledger)

    def delta(k):
        a, b = book.pair(k)
        return a - b

    def movement(key, terms):
        claims[key] = dict(
            expression=[
                [k + suffix, sign * m] for k, sign in terms for suffix, m in (("", 1), ("_prior", -1))
            ],
            scale=100000000,
            decimals=2,
            signed=True,
        )
        return "{{" + key + "}} 亿元"

    _, rows = components(ledger)
    lead, name, impact, held, _ = revenue_test(ledger, rows)
    rev = delta("total_rev")
    verdict = (
        "方向反转" if held * rev < 0 else "转为持平" if not held else "仍为增长" if held > 0 else "仍为下降"
    )
    fixed = movement("flat_driver", [("total_rev", 1), (lead, -1)])
    primary = (
        f"{name}贡献 [d:{lead}] 亿元。若该项维持上年同期水平，收入同比变动" + fixed + "，" + verdict + "。"
    )
    expense = movement("remaining_costs", [("opex_total", 1), ("admin_fin", -1)])
    nonop = movement("nonoperating_change", [("nonop_income", 1), ("nonop_expense", -1)])
    tax = movement("tax_effect", [("income_tax", -1)])
    minority = movement("minority_effect", [("nci", -1)])
    ranked = sorted(FEES, key=lambda item: -abs(delta(item[0])))
    parts = "、".join(name + " [d:" + k + "]" for k, name in ranked)
    remain = movement("unassigned_fees", [("fee_net", 1)] + [(k, -1) for k, _ in FEES])
    markets = [("investment_income", 1), ("fair_value", 1)]
    investment = movement("combined_result", markets)
    fx = (
        "汇兑损益变动 [d:fx_gain] 亿元，三项合计变动"
        + movement("market_fx", markets + [("fx_gain", 1)])
        + "。"
        if book.pair("fx_gain")
        else ""
    )
    associate = (
        "其中联营和合营企业投资收益同比 [d:associate_income] 亿元，已经包含在投资收益内。"
        if book.pair("associate_income")
        else ""
    )
    return [
        (
            "合并手续费及佣金净收入同比 [d:fee_net] 亿元。",
            "三项业务按变动绝对额排序（亿元）：" + parts + "。其余未拆净手续费变动" + remain + "。",
            "经纪、投行和资管是合计中的分项。不能据净收入变化单独判断费率或交易量。",
        ),
        (
            "合并营业总收入同比 [d:total_rev] 亿元。",
            primary,
            "[quote:broker_period]",
        ),
        (
            "营业利润同比 [d:operating_profit] 亿元，归母净利润同比 [d:parent_net] 亿元。",
            "营业总收入同比 [d:total_rev] 亿元，营业总支出同比 [d:opex_total] 亿元。其中业务及管理费变动 [d:admin_fin] 亿元，其余支出变动"
            + expense
            + "。"
            "从营业利润到归母，营业外净额贡献"
            + nonop
            + "，所得税贡献"
            + tax
            + "，少数股东损益贡献"
            + minority
            + "。",
            "[quote:broker_tax]业务及管理费覆盖全公司，不能当作某项收费业务的成本。",
        ),
        (
            "经营现金净额 [y:cfo] 亿元，同比 [d:cfo] 亿元。[quote:broker_reason]",
            cash_explanation(ledger, claims),
            "代理买卖证券款受客户交易和存取影响，回购资金还要偿付。经营净流入不等同于可分配的自由现金。",
        ),
        (
            "投资收益同比 [d:investment_income] 亿元，公允价值变动损益同比 [d:fair_value] 亿元。",
            "投资收益和公允价值变动合计同比" + investment + "。" + fx,
            associate + "没有逐笔头寸和对冲关系，无法把估值变化、汇兑或处置收益直接认作自营交易回报。",
        ),
    ]


def broker_notes(ledger):
    m = ledger["financial_scope"]
    risk = m["risk"]
    data = risk["metrics"]

    def values(k):
        return tuple(map(D, data[k]["values"]))

    def ratio(k):
        now, old = values(k)
        return f"{k}从{old}%变为{now}%"

    rows = []
    for k in RISKS:
        now, old = values(k)
        amount = data[k]["unit"] == "元"
        unit = "亿元" if amount else "%"
        rows.append([k + "（" + unit + "）", *[f"{v/(10**8 if amount else 1):,.2f}" for v in (old, now)]])
    grid = dict(
        title="母公司监管口径 · 与上年末比较",
        labels=["项目", *m["dates"][::-1]],
        rows=rows,
        pages=[risk["header"]["page"]],
    )

    def growth(k):
        now, old = values(k)
        return f"{(now/old-1)*100:+.2f}%" if old else "基期为零，增幅不可比"

    cap = (
        "母公司净资本较上年末变动"
        + growth("净资本")
        + "，风险资本准备合计变动"
        + growth("各项风险资本准备之和")
        + "。"
        + ratio("风险覆盖率")
        + "，"
        + ratio("流动性覆盖率")
        + "。"
    )
    q = m.get("quarter")
    span = {"9M": "前三季度", "Q1": "第一季度", "H1": "上半年", "FY": "全年"}[
        ledger["issuer"]["fiscal_period"][4:]
    ]
    period = f"按合并利润表{span}对上年同期，不从累计数推断单季变化。"
    if q:
        _, _, single, _, ytd = q["row"]["text"]
        period = (
            f"第三季度单季收入{D(q['yuan'])/10**8:.2f}亿元，同比{D(single.rstrip('%')):+.2f}%，"
            f"前三季度累计同比{D(ytd.rstrip('%')):+.2f}%。收入归因按累计口径，不能据此解释单季变化。"
        )
    book = aw.Book(ledger)

    def change(key):
        a, b = book.pair(key)
        return a - b

    rev = change("total_rev")
    _, rows = components(ledger)
    lead, _, _, _, _ = revenue_test(ledger, rows)
    alternatives = sorted(
        ((k, name, change(k)) for k, name, _ in rows if k != lead), key=lambda x: -abs(x[2])
    )
    _, name, impact = alternatives[0]
    hold = rev - impact
    flip = (
        f"{name}同比贡献{impact/10**8:+.2f}亿元。只固定该项，收入同比{hold/10**8:+.2f}亿元，"
        + (
            "方向反转。"
            if hold * rev < 0
            else "收入持平。" if not hold else "增减方向不变。" if rev else "不再持平。"
        )
        + "两次测算各自固定一项，结果不能相加。"
    )
    reason = tax = ""
    if m.get("cfo"):
        reason = "公司解释为“" + m["cfo"]["text"][-1].rstrip("。") + "”。"
    if m.get("income_tax"):
        tax = "公司对所得税费用的解释是“" + m["income_tax"]["text"][-1].rstrip("。") + "”。"
    flows = cash_grid(ledger)
    if risk.get("disclosure"):
        cap += "公司披露主要风险控制指标均符合监管要求。"
    grid["comment"] = cap
    grid["amount_bars"] = [data[k]["values"][::-1] for k in RISKS[:2]]
    return (
        dict(
            broker_period=period,
            broker_capital=cap,
            broker_flip=flip,
            broker_reason=reason,
            broker_tax=tax,
        ),
        grid,
        flows,
    )
