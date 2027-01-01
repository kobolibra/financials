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
            ("手续费能解释全部收入变化吗？", [target, *parts]),
            (
                "营业收入怎样传导到归母利润？",
                [target, "opex_total", "admin_fin", "operating_profit", "parent_net"],
            ),
            ("经纪与回购资金如何影响经营现金？", ["cfo", *cash_keys(ledger)]),
            ("投资与估值的变化能否相互抵消？", ["investment_income", "fair_value"]),
            ("新增手续费能否覆盖管理费增量？", ["fee_net", "admin_fin"]),
            ("投资收益能否等同于自营交易收益？", ["investment_income"]),
            ("下期如何判断收入改善能否延续？", [target, *parts]),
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
    for r in wb["operating_components"]:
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
        result[2] = compare(
            "attribution",
            "支出与利润",
            [
                ("opex_total", "营业总支出"),
                ("admin_fin", "业务及管理费"),
                ("operating_profit", "营业利润"),
                ("parent_net", "归母净利润"),
            ],
        )
        result[3] = compare(
            "cash-boundary",
            "客户与回购资金",
            [("cfo", "经营现金净额")] + [(k, ledger["facts"][k]["label"]) for k in cash_keys(ledger)],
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
        result[2]["note_pages"] = [marker["risk"]["header"]["page"]]
        if marker.get("quarter"):
            result[1]["note_pages"] = [marker["quarter"]["header"]["page"]]
    return result


def cash_keys(ledger):
    return [
        k for k in ("fincf_brokerage_in", "fincf_repo_in", "fincf_interest_fee_in") if rc.pair_ok(ledger, k)
    ]


def coverage(ledger, figures):
    from source_publication import cited

    out = []
    for spec in exhibits(ledger, aw.build(ledger)):
        hits = [f for f in figures if f["id"] == spec["id"]]
        if len(hits) != 1 or any(hits[0].get(k) != v for k, v in spec.items() if k != "nav"):
            raise ValueError("FINANCIAL_FIGURE_DRIFT " + spec["id"])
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
        test += "再看经纪费收入和风险资本准备的变化，检验收费增长能否跟上风险占用。"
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
                else ("total_rev", "fee_net" if broker else "rev", "parent_net")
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
            thesis=dict(title="收入增长有多依赖估值变化？", body="[quote:broker_flip]"),
            essays=[
                dict(
                    id="challenge",
                    eyebrow="下期检验",
                    title="怎样区分规模增长和费率变化？",
                    paragraphs=[
                        "替代解释是收费标准或业务结构改变。把经纪收入与客户成交额、投行收入与承销规模、资管收入与平均管理规模分别比较。若规模增长但收入下降，再按业务组合和收费标准排查。",
                        "下一期若汇兑与估值仍大幅反向，先找同一组合的风险敞口和对冲披露，再判断能否抵消。",
                    ],
                )
            ],
        )
        draft["article"]["notes"][2]["pages"].extend(figures[2]["note_pages"])
        draft["article"]["notes"][1]["pages"].extend(figures[1].get("note_pages", []))
        for fig, trend in zip(
            figures,
            [
                limit,
                test,
                "对照风险资本准备与净资本的增幅，区分资本补充和风险占用。",
                "复核客户净存入与回购到期后资金的变化。",
                "把交易处置、持有估值与汇率变化分开跟踪。",
            ],
        ):
            fig["trend"] = trend
        figures[0]["trend"] = "下期对照客户成交、承销项目和管理规模，分别检验三条收费线。"
        figures[1]["identity"] = "从零起算，只累计顶层项目的同比贡献。手续费子项已含在净额中。"
        figures[2]["eyebrow"] = "合并利润表 · 下表单列母公司风险指标"
        figures[2][
            "identity"
        ] = "营业总收入减营业总支出等于营业利润。风险覆盖率另按母公司净资本除以各项风险资本准备之和复核。"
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
        if "风险覆盖率" not in text and "年初至报告期末" not in text:
            continue
        for prefix, rows in ruled(pg):
            h = rows[0]["text"]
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
            if (
                len(h) == 5
                and h[1] == "本报告期"
                and h[3] == "年初至报告期末"
                and h[2].startswith("本报告期比上年同期")
                and h[4].startswith("年初至报告期末比上年同期")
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
        "cfo",
        *(k for k, _ in FEES),
        *(k for k, _, _ in rows),
    }
    if "nci" in f or "nci_prior" in f:
        required.add("nci")
    for key in required:
        if not rc.pair_ok(ledger, key) or any(
            f[key + s].get("classification") != "DISCLOSED"
            or f[key + s].get("source_sha256") != scope.get("sha")
            or f[key + s].get("table") != ("合并现金流量表" if key == "cfo" else "合并利润表")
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
            or value("net_profit") - value("parent_net") != (value("nci") if "nci" in required else D(0))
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

    fee = delta("fee_net")
    ranked = sorted(FEES, key=lambda item: -abs(delta(item[0])))
    parts = "、".join(name + " [d:" + k + "]" for k, name in ranked)
    remain = movement("unassigned_fees", [("fee_net", 1)] + [(k, -1) for k, _ in FEES])
    fixed = movement("flat_fees", [("total_rev", 1), ("fee_net", -1)])
    after = delta("total_rev") - fee
    verdict = (
        "方向反转"
        if after * delta("total_rev") < 0
        else "仍有增长" if after > 0 else "仍有下降" if after < 0 else "恰好持平"
    )
    spread = movement("fee_vs_admin", [("fee_net", 1), ("admin_fin", -1)])
    markets = [("investment_income", 1), ("fair_value", 1)]
    investment = movement("combined_result", markets)
    fx = (
        "汇兑损益变动 [d:fx_gain] 亿元，三项合计变动"
        + movement("market_fx", markets + [("fx_gain", 1)])
        + "。"
        if book.pair("fx_gain")
        else ""
    )
    cash = "；".join(ledger["facts"][k]["label"] + "同比 [d:" + k + "] 亿元" for k in cash_keys(ledger))
    if book.pair("fincf_brokerage_in"):
        cash += "。扣除两期代理买卖证券净流入后，经营现金同比变动" + movement(
            "cash_without_clients", [("cfo", 1), ("fincf_brokerage_in", -1)]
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
            "若净手续费维持上年同期水平，营业总收入同比变动" + fixed + "，" + verdict + "。",
            "[quote:broker_period]",
        ),
        (
            "净手续费增量减去业务及管理费增量为" + spread + "。",
            "营业总支出同比 [d:opex_total] 亿元，其中业务及管理费 [d:admin_fin] 亿元。"
            "营业利润同比 [d:operating_profit] 亿元，归母净利润同比 [d:parent_net] 亿元。",
            "管理费用于多种业务，比较增量不等于核算手续费业务利润。[quote:broker_capital]",
        ),
        (
            "经营活动现金流量净额 [y:cfo] 亿元，同比 [d:cfo] 亿元。",
            (cash or "原表未取得代理买卖证券及回购的可比净流入，不能剥离客户资金") + "。",
            "经纪客户资金和回购资金有不同的偿付义务，剔除单项后的现金仍非自由现金。",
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
    period = "按合并利润表本期累计对上年同期。"
    if q:
        _, _, single, _, ytd = q["row"]["text"]
        period = (
            f"第三季度单季收入{D(q['yuan'])/10**8:.2f}亿元，同比{single.rstrip('%')}%；"
            f"前三季度累计同比{ytd.rstrip('%')}%。下文收入归因只解释累计变化。"
        )
    book = aw.Book(ledger)

    def change(key):
        a, b = book.pair(key)
        return a - b

    rev = change("total_rev")
    mark = change("fair_value")
    fixed = rev - mark
    flip = (
        f"公允价值变动损益同比贡献{mark/10**8:+.2f}亿元。若仅该项维持上年同期水平，"
        f"营业总收入同比变动{fixed/10**8:+.2f}亿元，"
        + ("增减方向反转。" if fixed * rev < 0 else "两期收入相同。" if not fixed else "仍需对照其他贡献。")
        + "固定估值与固定手续费是两次独立测算，不能相加。"
    )
    return dict(broker_period=period, broker_capital=cap, broker_flip=flip), grid
