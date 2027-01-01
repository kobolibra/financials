"""Adapt verified industrial dossier facts to the shared complete-profit flow."""
from decimal import Decimal

from full_profit_chain import amount, compile_chain
from income_flow_v3 import plan
from source_income_adapter import compile_disclosed_income
from revenue_period_axis import AXIS, source_rows


OPERATING_ADJUSTMENTS = (
    ("税金及附加", "tax_surcharge", -1),
    ("销售费用", "selling", -1),
    ("管理费用", "admin", -1),
    ("研发费用", "rd_expense", -1),
    ("财务费用", "finance", -1),
    ("其他收益", "other_income", 1),
    ("投资净损益", "investment_income", 1),
    ("公允价值变动", "fair_value", 1),
    ("汇兑损益", "fx_gain", 1),
    ("套期损益", "hedge_gain", 1),
    ("信用减值", "credit_impairment", 1),
    ("资产减值", "asset_impairment", 1),
    ("资产处置", "asset_disposal", 1),
)


# 营业总收入 / 营业总成本 lines of a finance company or insurer consolidated into a general-format
# group.  A net line (利息净收入) replaces its gross pair; its expense leg is then not a separate cost.
FINANCIAL_ADJUSTMENTS = (
    ("利息收入", "fin_interest_income", 1),
    ("利息净收入", "nii", 1),
    ("手续费及佣金收入", "fee_income", 1),
    ("手续费及佣金净收入", "fee_net", 1),
    ("已赚保费", "earned_premium", 1),
    ("利息支出", "fin_interest_expense", -1),
    ("手续费及佣金支出", "fee_expense", -1),
    ("退保金", "surrender", -1),
    ("赔付支出净额", "claims_net", -1),
    ("提取保险责任准备金净额", "reserve_net", -1),
    ("保单红利支出", "policy_dividend", -1),
    ("分保费用", "reinsurance_cost", -1),
)


def financial_adjustments(facts):
    netted = set()
    if "nii" in facts:
        netted |= {"fin_interest_income", "fin_interest_expense"}
    if "fee_net" in facts:
        netted |= {"fee_income", "fee_expense"}
    return tuple(row for row in FINANCIAL_ADJUSTMENTS if row[1] not in netted)


def statement_stages(facts):
    def stages_row(key, label, terms, adjustments=()):
        return {
            "id": key, "label": label, "terms": terms,
            "adjustments": [{"label": name, "terms": [[fact, sign]]}
                            for name, fact, sign in adjustments if fact in facts],
        }

    return [
        stages_row("revenue", "营业收入", [["rev", 1]]),
        stages_row("gross", "营业毛利", [["rev", 1], ["cogs", -1]], [("营业成本", "cogs", -1)]),
        stages_row("operating", "营业利润", [["operating_profit", 1]],
                   financial_adjustments(facts) + OPERATING_ADJUSTMENTS),
        stages_row("pretax", "税前利润", [["pretax", 1]],
                   [("营业外收入", "nonop_income", 1), ("营业外支出", "nonop_expense", -1)]),
        stages_row("net", "合并净利润", [["net_profit", 1]], [("所得税费用", "income_tax", -1)]),
        stages_row("parent", "归母净利润", [["parent_net", 1]], [("少数股东损益", "nci", -1)]),
    ]


def build(ledger):
    issuer = ledger["issuer"]
    if issuer.get("statement_format") != "general":
        raise ValueError("DOSSIER_PROFIT_CHAIN_REQUIRES_INDUSTRIAL_STATEMENT")
    facts, source = ledger["facts"], ledger["source"]
    current, prior = issuer["fiscal_period"], issuer["comparative_period"]
    stages = statement_stages(facts)
    stage_keys = {key for stage in stages for group in (stage, *stage["adjustments"])
                  for key, _ in group["terms"]}
    revenue_parts = ledger.get("segments", [])
    if revenue_parts:
        compile_disclosed_income(ledger)
    elif partition := ledger.get("revenue_partition"):
        if (partition["period"] != current or partition["scope"] != "consolidated"
                or len({r["rev"] for r in partition["rows"]}) != len(partition["rows"])
                or any(facts[r["rev"]]["classification"] != "DISCLOSED" for r in partition["rows"])):
            raise ValueError("DOSSIER_REVENUE_PARTITION_BASIS")
        revenue_parts = partition["rows"]
    sources = [{"label": row["label"], "terms": [[row["rev"], 1]]} for row in revenue_parts]
    q3 = facts.get("q3_rev")
    use_periods = (not sources and current.endswith("9M") and q3
                   and 0 < Decimal(q3["yuan"]) < Decimal(facts["rev"]["yuan"]))
    if use_periods:
        sources = source_rows()
    if not sources:
        sources = [{"label": "合并营业收入", "terms": [["rev", 1]]}]
    source_keys = {key for group in sources for key, _ in group["terms"]}

    def flow(key, period):
        fact = facts[key]
        if (fact["period"] != period or fact["type"] != "flow" or fact["scope"] != "consolidated"
                or fact.get("unit") != "元" or fact.get("currency") != "CNY"):
            raise ValueError("DOSSIER_PROFIT_CHAIN_INCOMPATIBLE_FACT " + key)
        return fact

    for key in sorted(stage_keys):
        flow(key, current)
    # A current-date Sankey can stand on its own. Missing comparison cells
    # suppress comparison annotations for new dossiers instead of implying zero.
    compare_keys = {key + "_prior" for key in stage_keys}
    allow_current_only = issuer.get("source_coverage_version") == 1
    comparatives = {}
    if allow_current_only:
        # Browser SVG audit also calls this adapter outside the authoring CLI.
        import sys
        from pathlib import Path
        tools = str(Path(__file__).resolve().parents[2] / 'skills/ashare-financial-storytelling/tools')
        if tools not in sys.path:
            sys.path.insert(0, tools)
        from research_capabilities import pair_ok
    if not allow_current_only or all(pair_ok(ledger, k) for k in stage_keys):
        comparatives = {key: flow(key, prior) for key in sorted(compare_keys)}
        for key in sorted(source_keys - stage_keys - {"q3_rev"}):
            other = key + "_prior"
            if other in facts and (not allow_current_only or pair_ok(ledger, key)):
                comparatives[other] = flow(other, prior)
    bundle = {
        "issuer": issuer["code"], "period": current,
        "scope": "consolidated", "currency": "CNY", "unit": "元",
        "source_pdf": {"source_sha256": source["original_bytes_sha256"]},
        "facts": {key: flow(key, current if key != "q3_rev" else current[:4] + "Q3")
                  for key in sorted(stage_keys | source_keys)},
        "comparatives": {"period": prior, "facts": comparatives},
        "sources": sources,
        "stages": stages,
        "editorial": {"layout": "INCOME_FLOW_V3", "show_disclosed_checkpoints": True},
    }
    if issuer.get("operating_evidence_version"):
        bundle["editorial"]["margin_decimals"] = 2
    if issuer.get("flow_display") == "RAW_YI_V1":
        bundle["editorial"]["amount_unit"] = "亿"
    if use_periods:
        bundle["revenue_source_axis"] = AXIS
    compile_chain(bundle)
    # The same exact six-step closure must hold in the comparison column.
    prior_stages = [
        {**stage, "terms": [[key + "_prior", c] for key, c in stage["terms"]],
         "adjustments": [{**group, "terms": [[key + "_prior", c] for key, c in group["terms"]]}
                         for group in stage["adjustments"]]}
        for stage in stages
    ]
    comparison = {"facts": comparatives}
    if comparatives:
        for previous, following in zip(prior_stages, prior_stages[1:]):
            if (amount(comparison, previous["terms"])
                    + sum(amount(comparison, group["terms"]) for group in following["adjustments"])
                    != amount(comparison, following["terms"])):
                if not allow_current_only:
                    raise ValueError("DOSSIER_PROFIT_CHAIN_PRIOR_STAGE_NOT_CLOSED " + following["id"])
                bundle["comparatives"]["facts"] = {}
                break
    plan(bundle)
    return bundle
