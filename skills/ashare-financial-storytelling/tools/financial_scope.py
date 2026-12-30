"""Consolidated evidence only. A statement layout does not determine business scope."""

from decimal import Decimal as D
import re

import analysis_workbook as aw
import research_capabilities as rc

ROUTES = ("trust", "financial_group")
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
        if marker != identify(ledger, pages):
            raise ValueError("FINANCIAL_SCOPE_SOURCE_DRIFT")
        components(ledger)


def components(ledger):
    from sector_analysis import bank_revenue

    marker, facts = ledger["financial_scope"], ledger["facts"]
    book = aw.Book(ledger)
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
    return [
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
    if trust:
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
    copy = [
        (head, basis, limit),
        (label + "同比 [d:" + target + "] 亿元。", answer, challenge),
        (
            "合并净利润 [y:net_profit] 亿元，归母净利润 [y:parent_net] 亿元。",
            "营业利润同比 [d:operating_profit] 亿元，税前利润同比 [d:pretax] 亿元，归母同比 [d:parent_net] 亿元。",
            "营业外项目、所得税和少数股东损益影响不同层次，不将税前贡献直接作为归母贡献。",
        ),
        ("合并经营现金净额 [y:cfo] 亿元。", money, "资金收付和利润确认时点不同，净流入也未必可以分配。"),
    ]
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
        glance=[head, challenge, copy[3][0] + money],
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
                ("rev", "operating_profit", "parent_net") if trust else ("total_rev", "rev", "parent_net")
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
    return brief, draft
