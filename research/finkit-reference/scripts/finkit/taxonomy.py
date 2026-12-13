"""Canonical financial-statement taxonomy shared by every step.

Every fact in a ledger uses one of these keys (or a free ``note.*`` key for
note-level facts).  Each key declares:

* ``st``    statement: IS (income), BS (balance), CF (cash flow), NOTE
* ``kind``  ``duration`` (flow over a period) or ``instant`` (balance at a date)
* ``sign``  how the stored number behaves in a profit chain:
            ``amount``  a plain positive amount (revenue, totals, balances)
            ``expense`` stored positive, reduces profit (cogs, selling ...)
            ``gain``    stored signed as printed, positive increases profit
                        (other income, investment income, impairment *gains*
                        - an impairment loss is therefore negative)
            ``outflow`` stored positive, a cash outflow (capex, dividends paid)
            ``signed``  a signed subtotal (cfo, fx effect, oci ...)
* ``zh`` / ``en`` display labels, ``syn`` extra label synonyms used by the
  extractor and the A-share importer (CAS, IFRS, US GAAP, HKFRS wording).

Sign conventions are the single most common source of silent errors; the
checks module relies on them, so never store an expense as a negative number.
"""
from __future__ import annotations

T: dict[str, dict] = {}


def _k(key, st, kind, sign, zh, en, syn=()):
    T[key] = {"st": st, "kind": kind, "sign": sign, "zh": zh, "en": en, "syn": list(syn)}


D, I = "duration", "instant"
# ---------------------------------------------------------------- income
_k("revenue", "IS", D, "amount", "营业收入", "Revenue",
   ["营业总收入", "主营业务收入", "Total revenue", "Revenues", "Net sales", "Turnover", "Total net sales"])
_k("cogs", "IS", D, "expense", "营业成本", "Cost of revenue",
   ["Cost of sales", "Cost of goods sold", "Cost of revenues"])
_k("gross_profit", "IS", D, "amount", "毛利", "Gross profit", ["Gross margin"])
_k("taxes_surcharges", "IS", D, "expense", "税金及附加", "Taxes and surcharges", ["营业税金及附加"])
_k("selling_expense", "IS", D, "expense", "销售费用", "Selling expenses",
   ["Selling and distribution expenses", "Sales and marketing", "Distribution costs"])
_k("admin_expense", "IS", D, "expense", "管理费用", "Administrative expenses",
   ["General and administrative", "G&A"])
_k("sga_expense", "IS", D, "expense", "销售及管理费用", "SG&A",
   ["Selling, general and administrative"])
_k("rnd_expense", "IS", D, "expense", "研发费用", "R&D expenses",
   ["Research and development", "Research and development expenses"])
_k("other_opex", "IS", D, "expense", "其他经营费用", "Other operating expenses", [])
_k("finance_cost", "IS", D, "expense", "财务费用", "Finance costs, net",
   ["Net finance costs", "Interest expense, net", "Finance expenses"])
_k("interest_expense", "IS", D, "amount", "利息费用", "Interest expense", ["其中：利息费用"])
_k("interest_income", "IS", D, "amount", "利息收入", "Interest income", ["其中：利息收入"])
_k("fx_loss", "NOTE", D, "amount", "汇兑损失", "FX loss (gain)", ["汇兑损益"])
_k("other_income", "IS", D, "gain", "其他收益", "Other income", ["Other gains", "Government grants"])
_k("investment_income", "IS", D, "gain", "投资收益", "Investment income",
   ["Share of profit of associates and JVs plus investment income"])
_k("associate_income", "IS", D, "gain", "对联营及合营企业投资收益", "Share of results of associates & JVs",
   ["对联营企业和合营企业的投资收益", "Share of profits of associates"])
_k("fair_value_gain", "IS", D, "gain", "公允价值变动收益", "Fair-value gains",
   ["公允价值变动损益", "Fair value changes"])
_k("credit_impairment", "IS", D, "gain", "信用减值损失", "Credit impairment",
   ["信用减值利得", "Expected credit losses", "Impairment losses on financial assets"])
_k("asset_impairment", "IS", D, "gain", "资产减值损失", "Asset impairment",
   ["资产减值利得", "Impairment of non-financial assets"])
_k("asset_disposal_gain", "IS", D, "gain", "资产处置收益", "Gains on disposal of assets", [])
_k("other_operating_gain", "IS", D, "gain", "其他经营损益", "Other operating gains (losses)", ["净敞口套期收益"])
_k("operating_profit", "IS", D, "amount", "营业利润", "Operating profit",
   ["Operating income", "Income from operations", "Profit from operations", "EBIT (reported)"])
_k("nonop_income", "IS", D, "amount", "营业外收入", "Non-operating income", [])
_k("nonop_expense", "IS", D, "expense", "营业外支出", "Non-operating expenses", [])
_k("pretax_income", "IS", D, "amount", "利润总额", "Profit before tax",
   ["Income before income taxes", "Earnings before tax"])
_k("income_tax", "IS", D, "expense", "所得税费用", "Income tax expense", ["Provision for income taxes", "Taxation"])
_k("net_income", "IS", D, "amount", "净利润", "Net profit", ["Profit for the period", "Net income"])
_k("ni_parent", "IS", D, "amount", "归母净利润", "Net profit attributable to shareholders",
   ["归属于母公司所有者的净利润", "归属于母公司股东的净利润", "Profit attributable to owners of the parent",
    "Net income attributable to common shareholders"])
_k("ni_minority", "IS", D, "amount", "少数股东损益", "Non-controlling interests",
   ["Profit attributable to non-controlling interests"])
_k("ni_recurring_parent", "IS", D, "amount", "扣非归母净利润", "Recurring net profit (ex non-recurring)",
   ["归属于上市公司股东的扣除非经常性损益的净利润", "Adjusted net income (company definition)"])
_k("oci", "IS", D, "signed", "其他综合收益", "Other comprehensive income", ["其他综合收益的税后净额"])
_k("total_comprehensive", "IS", D, "amount", "综合收益总额", "Total comprehensive income", [])
_k("eps_basic", "IS", D, "amount", "基本每股收益", "Basic EPS", [])
_k("eps_diluted", "IS", D, "amount", "稀释每股收益", "Diluted EPS", [])
_k("depreciation", "NOTE", D, "amount", "折旧", "Depreciation", ["固定资产折旧"])
_k("amortization", "NOTE", D, "amount", "摊销", "Amortisation", [])
_k("da", "NOTE", D, "amount", "折旧与摊销", "Depreciation & amortisation", ["D&A"])
_k("sbc", "NOTE", D, "amount", "股份支付", "Share-based compensation", ["以权益结算的股份支付"])
# --------------------------------------------------------------- balance
_k("cash", "BS", I, "amount", "货币资金", "Cash and cash equivalents", ["Cash and bank balances"])
_k("restricted_cash", "NOTE", I, "amount", "受限资金", "Restricted cash", [])
_k("st_investments", "BS", I, "amount", "交易性金融资产", "Short-term investments",
   ["Financial assets at FVTPL", "Short-term deposits"])
_k("notes_receivable", "BS", I, "amount", "应收票据", "Notes receivable", ["Bills receivable"])
_k("accounts_receivable", "BS", I, "amount", "应收账款", "Accounts receivable", ["Trade receivables"])
_k("receivables_financing", "BS", I, "amount", "应收款项融资", "Receivables at FVOCI", [])
_k("prepayments", "BS", I, "amount", "预付款项", "Prepayments", [])
_k("other_receivables", "BS", I, "amount", "其他应收款", "Other receivables", [])
_k("inventory", "BS", I, "amount", "存货", "Inventories", [])
_k("contract_assets", "BS", I, "amount", "合同资产", "Contract assets", [])
_k("other_current_assets", "BS", I, "amount", "其他流动资产", "Other current assets", [])
_k("current_assets", "BS", I, "amount", "流动资产合计", "Total current assets", [])
_k("lt_equity_investments", "BS", I, "amount", "长期股权投资", "Investments in associates & JVs", [])
_k("other_fin_assets_nc", "BS", I, "amount", "其他非流动金融资产", "Other non-current financial assets", [])
_k("investment_property", "BS", I, "amount", "投资性房地产", "Investment property", [])
_k("ppe", "BS", I, "amount", "固定资产", "Property, plant & equipment", [])
_k("cip", "BS", I, "amount", "在建工程", "Construction in progress", [])
_k("rou_assets", "BS", I, "amount", "使用权资产", "Right-of-use assets", [])
_k("intangibles", "BS", I, "amount", "无形资产", "Intangible assets", [])
_k("goodwill", "BS", I, "amount", "商誉", "Goodwill", [])
_k("deferred_tax_assets", "BS", I, "amount", "递延所得税资产", "Deferred tax assets", [])
_k("noncurrent_assets", "BS", I, "amount", "非流动资产合计", "Total non-current assets", [])
_k("total_assets", "BS", I, "amount", "资产总计", "Total assets", [])
_k("short_term_debt", "BS", I, "amount", "短期借款", "Short-term borrowings", [])
_k("notes_payable", "BS", I, "amount", "应付票据", "Notes payable", ["Bills payable"])
_k("accounts_payable", "BS", I, "amount", "应付账款", "Accounts payable", ["Trade payables"])
_k("contract_liabilities", "BS", I, "amount", "合同负债", "Contract liabilities", ["Deferred revenue"])
_k("advances_received", "BS", I, "amount", "预收款项", "Advances from customers", [])
_k("payroll_payable", "BS", I, "amount", "应付职工薪酬", "Employee benefits payable", [])
_k("taxes_payable", "BS", I, "amount", "应交税费", "Taxes payable", [])
_k("other_payables", "BS", I, "amount", "其他应付款", "Other payables", [])
_k("current_portion_ltd", "BS", I, "amount", "一年内到期的非流动负债", "Current portion of long-term debt", [])
_k("current_liabilities", "BS", I, "amount", "流动负债合计", "Total current liabilities", [])
_k("long_term_debt", "BS", I, "amount", "长期借款", "Long-term borrowings", [])
_k("bonds_payable", "BS", I, "amount", "应付债券", "Bonds payable", [])
_k("lease_liabilities", "BS", I, "amount", "租赁负债", "Lease liabilities", [])
_k("provisions", "BS", I, "amount", "预计负债", "Provisions", [])
_k("deferred_income", "BS", I, "amount", "递延收益", "Deferred income", [])
_k("deferred_tax_liabilities", "BS", I, "amount", "递延所得税负债", "Deferred tax liabilities", [])
_k("noncurrent_liabilities", "BS", I, "amount", "非流动负债合计", "Total non-current liabilities", [])
_k("total_liabilities", "BS", I, "amount", "负债合计", "Total liabilities", [])
_k("share_capital", "BS", I, "amount", "股本", "Share capital", [])
_k("capital_reserve", "BS", I, "amount", "资本公积", "Capital reserve / APIC", [])
_k("retained_earnings", "BS", I, "amount", "未分配利润", "Retained earnings", [])
_k("equity_parent", "BS", I, "amount", "归母所有者权益", "Equity attributable to shareholders",
   ["归属于母公司所有者权益合计", "Equity attributable to owners of the parent"])
_k("minority_interest", "BS", I, "amount", "少数股东权益", "Non-controlling interests (equity)", [])
_k("total_equity", "BS", I, "amount", "所有者权益合计", "Total equity", ["股东权益合计"])
_k("total_liabilities_equity", "BS", I, "amount", "负债和所有者权益总计", "Total liabilities and equity", [])
# ------------------------------------------------------------- cash flow
_k("cash_from_sales", "CF", D, "amount", "销售商品、提供劳务收到的现金", "Cash received from customers", [])
_k("cash_paid_suppliers", "CF", D, "outflow", "购买商品、接受劳务支付的现金", "Cash paid to suppliers", [])
_k("cash_paid_employees", "CF", D, "outflow", "支付给职工以及为职工支付的现金", "Cash paid to employees", [])
_k("taxes_paid", "CF", D, "outflow", "支付的各项税费", "Taxes paid", [])
_k("cfo", "CF", D, "signed", "经营活动现金流量净额", "Net cash from operating activities",
   ["经营活动产生的现金流量净额", "Cash generated from operations (net)"])
_k("capex", "CF", D, "outflow", "购建长期资产支付的现金", "Capital expenditure",
   ["购建固定资产、无形资产和其他长期资产支付的现金", "Purchases of property and equipment",
    "Payments for property, plant and equipment"])
_k("cfi", "CF", D, "signed", "投资活动现金流量净额", "Net cash from investing activities", [])
_k("debt_issued", "CF", D, "amount", "取得借款收到的现金", "Proceeds from borrowings", [])
_k("debt_repaid", "CF", D, "outflow", "偿还债务支付的现金", "Repayment of borrowings", [])
_k("dividends_interest_paid", "CF", D, "outflow", "分配股利、利润或偿付利息支付的现金", "Dividends & interest paid",
   ["Dividends paid"])
_k("buybacks", "CF", D, "outflow", "回购股份支付的现金", "Share repurchases", [])
_k("cff", "CF", D, "signed", "筹资活动现金流量净额", "Net cash from financing activities", [])
_k("fx_effect", "CF", D, "signed", "汇率变动对现金的影响", "Effect of FX on cash", [])
_k("net_change_cash", "CF", D, "signed", "现金及现金等价物净增加额", "Net change in cash", [])
_k("cash_begin", "CF", D, "amount", "期初现金及现金等价物余额", "Cash at beginning of period", [])
_k("cash_end", "CF", D, "amount", "期末现金及现金等价物余额", "Cash at end of period", [])

STATEMENT_ORDER = {"IS": 0, "BS": 1, "CF": 2, "NOTE": 3}

# CAS operating-profit chain; IFRS/US GAAP filings normally present a shorter
# chain - checks.py only tests the members that are present and reports any
# residual instead of plugging it.
OPERATING_CHAIN = [
    ("revenue", +1), ("cogs", -1), ("taxes_surcharges", -1), ("selling_expense", -1),
    ("admin_expense", -1), ("sga_expense", -1), ("rnd_expense", -1), ("other_opex", -1),
    ("finance_cost", -1), ("other_income", +1), ("investment_income", +1),
    ("fair_value_gain", +1), ("credit_impairment", +1), ("asset_impairment", +1),
    ("asset_disposal_gain", +1), ("other_operating_gain", +1),
]

DEBT_KEYS = ["short_term_debt", "current_portion_ltd", "long_term_debt", "bonds_payable", "lease_liabilities"]
RECEIVABLE_KEYS = ["accounts_receivable", "notes_receivable", "receivables_financing", "contract_assets"]
PAYABLE_KEYS = ["accounts_payable", "notes_payable"]


def label(key: str, lang: str = "zh") -> str:
    if key in T:
        return T[key]["zh" if lang == "zh" else "en"]
    return key


def kind(key: str) -> str:
    return T.get(key, {}).get("kind", "duration")


def synonyms_index() -> dict[str, str]:
    """lower-cased label/synonym -> canonical key (for extractors)."""
    out = {}
    for k, v in T.items():
        for s in [v["zh"], v["en"], *v["syn"]]:
            out.setdefault(s.lower(), k)
    return out
