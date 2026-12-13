"""Import a legacy A-share ``source-ledger.json`` into a finkit ledger.

The repository's original CAS extractor (skills/ashare-financial-storytelling/
tools/start_report.py -> fin_intake auto) is a proven asset: it reads the three
consolidated statements of any A-share PDF into source cells with page and
bounding box, and closes the identities to the cent.  For A-share filings the
fastest, most reliable path is therefore:

    python skills/ashare-financial-storytelling/tools/start_report.py filing.pdf
    python scripts/finreport.py import-ashare work/dossiers/<code>/<period>/source-ledger.json out/ledger.json

Every imported fact keeps page, printed text, row label and bbox.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

MAP = {
    # income statement
    "rev": "revenue", "cogs": "cogs", "tax_surcharge": "taxes_surcharges", "selling": "selling_expense",
    "admin": "admin_expense", "rd_expense": "rnd_expense", "finance": "finance_cost",
    "interest_expense": "interest_expense", "interest_income": "interest_income", "other_income": "other_income",
    "investment_income": "investment_income", "associate_income": "associate_income", "fair_value": "fair_value_gain",
    "credit_impairment": "credit_impairment", "asset_impairment": "asset_impairment",
    "asset_disposal": "asset_disposal_gain", "operating_profit": "operating_profit", "nonop_income": "nonop_income",
    "nonop_expense": "nonop_expense", "pretax": "pretax_income", "income_tax": "income_tax",
    "net_profit": "net_income", "parent_net": "ni_parent", "nci": "ni_minority", "oci_net": "oci",
    "comprehensive": "total_comprehensive", "adjusted_parent": "ni_recurring_parent", "fx_loss": "fx_loss",
    "share_payment": "sbc", "net_exposure_hedge": "other_operating_gain",
    # balance sheet
    "money_funds": "cash", "trading_assets": "st_investments", "trading_fin_assets": "st_investments",
    "notes_receivable": "notes_receivable", "ar": "accounts_receivable",
    "receivable_financing": "receivables_financing", "prepayments": "prepayments",
    "other_receivables": "other_receivables", "inventory": "inventory", "contract_assets": "contract_assets",
    "other_current_assets": "other_current_assets", "current_assets": "current_assets",
    "long_equity_investment": "lt_equity_investments", "other_noncurrent_fin_assets": "other_fin_assets_nc",
    "investment_property": "investment_property", "fixed_assets": "ppe", "construction": "cip",
    "rou_assets": "rou_assets", "intangible": "intangibles", "goodwill": "goodwill", "dta": "deferred_tax_assets",
    "noncurrent_assets": "noncurrent_assets", "assets": "total_assets", "short_debt": "short_term_debt",
    "notes_payable": "notes_payable", "ap": "accounts_payable", "contract_liabilities": "contract_liabilities",
    "advance_receipts": "advances_received", "payroll": "payroll_payable", "taxes_payable": "taxes_payable",
    "other_payables": "other_payables", "current_debt": "current_portion_ltd",
    "current_liabilities": "current_liabilities", "long_debt": "long_term_debt", "bonds": "bonds_payable",
    "lease": "lease_liabilities", "provision_liabilities": "provisions", "deferred_income": "deferred_income",
    "dtl": "deferred_tax_liabilities", "noncurrent_liabilities": "noncurrent_liabilities",
    "liabilities": "total_liabilities", "share_capital": "share_capital", "capital_reserve": "capital_reserve",
    "retained": "retained_earnings", "parent_equity": "equity_parent", "nci_equity": "minority_interest",
    "equity": "total_equity", "liabilities_equity": "total_liabilities_equity",
    # cash flow
    "sales_cash": "cash_from_sales", "purchase_cash": "cash_paid_suppliers", "employee_cash": "cash_paid_employees",
    "tax_paid": "taxes_paid", "cfo": "cfo", "cash_capex": "capex", "cfi": "cfi", "borrow_cash": "debt_issued",
    "debt_repay": "debt_repaid", "dividend_interest": "dividends_interest_paid", "cff": "cff",
    "cash_fx": "fx_effect", "net_cash_change": "net_change_cash", "cash_open": "cash_begin",
    "cash_close": "cash_end",
}
DA_PARTS = ["depreciation", "rou_amort", "intangible_amort", "deferred_amort"]
# readable keys for indirect-method reconciliation rows (note.cfo_adj_*), matched on the printed label
RECON_NAMES = [("存货", "inventory"), ("经营性应收", "receivables"), ("经营性应付", "payables"), ("资产减值", "asset_impairment"),
               ("信用", "credit_loss"), ("折旧", "depreciation"), ("投资损失", "investment"), ("投资收益", "investment"),
               ("财务费用", "finance"), ("公允价值", "fair_value"), ("递延所得税资产", "dta"), ("递延所得税负债", "dtl"),
               ("受限", "restricted_cash"), ("递延收益", "deferred_income"), ("股份支付", "sbc"), ("处置", "disposal"),
               ("报废", "scrapping"), ("使用权资产", "rou_amort"), ("无形资产摊销", "intangible_amort"), ("长期待摊", "deferred_amort")]
MONTHS = {"Q1": 3, "H1": 6, "9M": 9, "FY": 12, "Q3": 9}
TYPE = {"Q1": "quarterly", "H1": "interim", "9M": "quarterly", "Q3": "quarterly", "FY": "annual"}


def _months(period: str) -> int:
    m = re.search(r"(Q1|H1|9M|Q3|FY)$", period)
    return MONTHS[m.group(1)] if m else 12


def _bounds(period: str):
    m = re.match(r"(\d{4})(Q1|H1|9M|Q3|FY)$", period)
    if not m:
        return None, None
    y, t = m.group(1), m.group(2)
    end = {"Q1": "03-31", "H1": "06-30", "9M": "09-30", "Q3": "09-30", "FY": "12-31"}[t]
    return f"{y}-01-01", f"{y}-{end}"


def convert(src: dict, source_rel: str | None = None) -> dict:
    iss, facts = src["issuer"], src["facts"]
    cur, prior = iss["fiscal_period"], iss.get("comparative_period")
    periods, out_facts = {}, {}

    def declare(lab, kind):
        if lab in periods:
            return
        if kind == "duration":
            s, e = _bounds(lab)
            periods[lab] = {"kind": "duration", "start": s, "end": e, "months": _months(lab)}
        else:
            periods[lab] = {"kind": "instant", "date": lab}

    def put(key, f, basis="DISCLOSED", label=None):
        kind = "duration" if f.get("type") == "flow" else "instant"
        declare(f["period"], kind)
        rec = {"v": f["yuan"], "page": f.get("page"), "label": label or f.get("label", "").replace("（比较期）", "").replace("（年初）", ""),
               "basis": basis}
        if f.get("source_cells"):
            rec["printed"] = f["source_cells"][0].get("printed")
            rec["bbox"] = f["source_cells"][0].get("bbox")
        if f.get("source_row_label"):
            rec["row"] = f["source_row_label"]
        out_facts.setdefault(key, {})[f["period"]] = rec

    for k, f in facts.items():
        base = k[:-6] if k.endswith("_prior") else k
        if base in MAP:
            put(MAP[base], f)
        elif not re.match(r"(seg|region|part)\d+_(rev|cost)$", base) and not base.startswith("recon_"):
            put("note." + base, f)

    # D&A (derived from the indirect-method reconciliation)
    for suffix in ("", "_prior"):
        parts = [facts.get(p + suffix) for p in DA_PARTS]
        parts = [p for p in parts if p]
        if parts:
            v = sum((Decimal(p["yuan"]) for p in parts), Decimal(0))
            lab = parts[0]["period"]
            declare(lab, "duration")
            out_facts.setdefault("da", {})[lab] = {
                "v": str(v), "page": parts[0].get("page"), "basis": "DERIVED",
                "label": "折旧与摊销（固定资产折旧+使用权资产+无形资产+长期待摊）",
                "formula": " + ".join(p for p in DA_PARTS if facts.get(p + suffix))}

    # periods & roles
    stock = sorted({f["period"] for f in facts.values() if f.get("type") == "stock"}, reverse=True)
    roles = {"cur": cur, "bs_cur": stock[0] if stock else None}
    if prior:
        declare(prior, "duration")
        roles["prior"] = prior
    if len(stock) > 1:
        roles["bs_prior"] = stock[1]
    roles = {k: v for k, v in roles.items() if v}

    # cfo reconciliation (all originally signed rows) + readable note facts for macros
    recon = {}
    used = set()
    for k in src.get("cash_reconciliation_keys", []):
        name = None
        lab0 = facts.get(k, facts.get(k + "_prior", {})).get("label", "")
        for needle, slug in RECON_NAMES:
            if needle in lab0 and slug not in used:
                name = "note.cfo_adj_" + slug
                used.add(slug)
                break
        for suffix in ("", "_prior"):
            f = facts.get(k + suffix)
            if f:
                recon.setdefault(f["period"], []).append(
                    {"label": f["label"].replace("（比较期）", ""), "v": f["yuan"], "page": f.get("page")})
                if name:
                    put(name, f)

    # revenue / cost breakdowns
    breakdowns = []
    groups = {}
    for k, f in facts.items():
        m = re.match(r"(seg|region|part)(\d+)_(rev|cost)(_prior)?$", k)
        if not m:
            continue
        kind, idx, col, pr = m.groups()
        g = groups.setdefault(kind, {}).setdefault(int(idx), {})
        name = re.sub(r"[（(].*$", "", f["label"]).replace("营业成本", "").strip()
        g.setdefault("name", name)
        g[("revenue" if col == "rev" else "cost") + ("_prior" if pr else "")] = f["yuan"]
        if not pr:
            g.setdefault("page", f.get("page"))
    titles = {"seg": ("product", "按产品/业务"), "region": ("region", "按地区"), "part": ("type", "按收入类型")}
    complete_axis = src.get("income_partition", {}).get("axis")
    for kind, rows in groups.items():
        axis, title = titles[kind]
        ordered = [rows[i] for i in sorted(rows)]
        breakdowns.append({"id": axis, "axis": axis, "title": title, "period": "cur",
                           "complete": kind == "seg" and complete_axis is not None or kind == "region",
                           "rows": ordered})

    # inventory composition (instant components)
    components = []
    inv_rows = []
    for k, name in (("inv_raw", "原材料"), ("inv_wip", "在产品"), ("inv_finished", "产成品"), ("inv_contract", "合同履约成本")):
        if k in facts:
            inv_rows.append({"name": name, "cur": facts[k]["yuan"],
                             "prior": facts.get(k + "_prior", {}).get("yuan"), "page": facts[k].get("page")})
    if inv_rows:
        components.append({"id": "inventory", "title": "存货构成（账面余额）", "total_key": "note.inventory_gross",
                           "kind": "instant", "rows": inv_rows})

    std_name = iss.get("name")
    doc_type = TYPE.get(re.sub(r"^\d{4}", "", cur), "interim")
    return {
        "schema": "finkit.ledger.v1",
        "entity": {"name": std_name, "short_name": iss.get("short"), "ticker": iss.get("code"),
                   "exchange": "SZSE" if str(iss.get("code", "")).startswith(("0", "3")) else "SSE",
                   "sector": iss.get("industry"), "language": "zh", "standard": "CAS", "currency": "CNY"},
        "document": {"type": doc_type, "period_label": iss.get("period_label", cur),
                     "file": source_rel or src.get("source", {}).get("source_path"),
                     "sha256": src.get("source", {}).get("original_bytes_sha256"),
                     "pages": src.get("source", {}).get("physical_pages_observed"),
                     "audit": iss.get("audit"), "url": src.get("source", {}).get("official_announcement"),
                     "rounding": "0.01", "imported_from": "legacy ashare source-ledger (fin_intake auto)"},
        "periods": periods, "roles": roles, "facts": out_facts,
        "breakdowns": breakdowns, "components": components, "cfo_reconciliation": recon,
        "unmapped_review": src.get("unmapped_review", {}).get("items", []),
    }


def main(src_path, out_path):
    src = json.loads(Path(src_path).read_text(encoding="utf-8"))
    out = convert(src)
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
