#!/usr/bin/env python3
"""Company-agnostic extraction of the three consolidated statements of any A-share periodic report.

Why this exists: per-company fact specs (page / row / column typed by hand) do not generalize.
Chinese Accounting Standards fix the statement formats (财政部格式：一般企业 / 商业银行 / 保险公司 /
证券公司), so line items have standard names. This module

  1. finds the consolidated balance sheet, income statement and cash-flow statement pages
     (any prefix: "1、", "2026年6月30日", "截至…期间", "年初到报告期末", "（续）");
  2. rebuilds wrapped labels, strips enumerations and "（损失以“－”号填列）" notes;
  3. locates the current / prior amount columns per page by x geometry (note-reference columns and
     parenthesised negatives handled), reads the unit (元 / 千元 / 万元 / 百万元);
  4. detects the statement format from line items and maps every row to a canonical key with
     context rules (e.g. 利息收入 under 财务费用 vs. a bank's interest income);
  5. runs format-aware accounting identities. A residual is never absorbed: it is reported with
     the unmapped rows of that section, so a new or unusual line item surfaces instead of being
     silently dropped. New items are handled by adding a synonym to CANON (with a regression test),
     never by company-specific code.

Every extracted fact keeps the physical page, the printed cell text and its bbox, so the shared
publication validator re-reads it from the archived PDF.
"""
from __future__ import annotations

import re
from decimal import Decimal as D

# prefix: enumeration, a date / period phrase, "年半年度" (digits split away), "未经审计"; never a sentence (的/中/在/，)
TITLE = re.compile(r'^(?:[0-9一二三四五六七八九十]+[、.．]|[（(][0-9一二三四五六七八九十]+[)）]|[^的中在：:，,。]{0,24}?)?'
                   r'(合并及公司|合并及母公司|合并及银行|合并|母公司|公司)(?:年初到报告期末|本报告期)?(资产负债表|利润表|现金流量表|所有者权益变动表|股东权益变动表)(?:（续）|\(续\)|[-－—]续)?$')
PARENT_UNAUDITED_TITLE = re.compile(r'^未经审计(资产负债表|利润表|现金流量表)(?:[（(]续[）)])?$')
STATEMENTS = {'资产负债表': 'bs', '利润表': 'is', '现金流量表': 'cf', '所有者权益变动表': 'eq', '股东权益变动表': 'eq'}
UNITS = [('百万元', D(1000000)), ('千元', D(1000)), ('万元', D(10000)), ('元', D(1))]
PREFIX = re.compile(r'^(?:[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十0-9]+[)）]|[0-9]+[.、．]|其中[:：]|加[:：]|减[:：]|：)+')
NOTE = re.compile(r'[（(](?:[^（）()]*(?:号填列|以“|以"|损失以|亏损|净亏损|号$)[^（）()]*(?:[）)]|$)|(?:损失|亏损|净亏损|收益|亏损总额)以.*?填列[）)])')
NOTE_REF = re.compile(r'(?:附注)?(?:(?:[一二三四五六七八九十]+[、.．])?[0-9]+(?:[（(][0-9一二三四五六七八九十]+[)）])?|[一二三四五六七八九十]+[、.．][（(][0-9一二三四五六七八九十]+[)）])$')  # 五、（四十七）: Chinese-numbered note column
AMOUNT = re.compile(r'^[(（]?-?[0-9][0-9,]*(?:\.[0-9]+)?[)）]?$')


def norm(label: str) -> str:
    s = re.sub(r'\s+', '', label)
    s = re.sub(r'[–—\-－]+$', '', s)
    if NOTE_REF.fullmatch(s):
        return ''
    if re.search(r'[一-龥]', s):
        # Numbered subnotes on opening/closing cash must not hide the balance check.
        s = re.sub(r'(期[初末]现金及现金等价物余额)\d{1,3}[（(]\d{1,2}[）)]$', r'\1', s)
        # Arabic note column glued to a cash caption: 收到其他与经营活动有关的现金59（1）
        s = re.sub(r'(其他与(?:经营|投资|筹资)活动有关的现金)\d{1,3}[（(]\d{1,2}[）)]$', r'\1', s)
        # Bare Chinese note reference after a caption or inside a wrapped loss hint.
        s = re.sub(r'(?<=[一-龥）)])[（(][一二三四五六七八九十百]+[）)](?=$|列[）)])', '', s)
        # note column glued to the label: 营业收入七、48 / 营业收入四(46),十七(3) / 投资收益附注五、12
        # 营业收入五、（四十七）: the note number itself written in Chinese numerals inside brackets
        ref = r'(?:附注)?(?:[一二三四五六七八九十]+(?:[、.．][0-9]+|[、.．][（(][一二三四五六七八九十0-9]+[)）]|[（(][0-9]+[)）])|[（(][一二三四五六七八九十]+[)）][0-9]+)(?:[（(][0-9a-z]+[)）])*'
        s = re.sub(r'(?<=[一-龥）)])' + ref + r'(?:[,，、]' + ref + r')*$', '', s)
        # loss hints on subtotals: 营业利润(亏损) / 利润总额(亏损总额) / 净利润(净亏损)
        s = re.sub(r'[（(](?:净)?亏损(?:总额)?[)）]', '', s)
        s = re.sub(r'[（(](?:转回|损失|收益)以负号列示[)）]', '', s)
        # trailing loss hint on a gain line: 投资收益(损失) / 信用减值利得(损失) mean the line prints gains
        # positive and losses negative, exactly like the CAS general format; the hint is not part of the name
        s = re.sub(r'(收益|利得|损益)[（(](损失|亏损)[)）]$', r'\1', s)
        s = re.sub(r'^公允价值变动净[（(]损失[)）]/收益$', '公允价值变动损益', s)
        # sign hints: 财务(费用)/收入, 公允价值变动收益/(损失), 资产处置(损失)/收益
        s = re.sub(r'[（(](费用|损失|收益|亏损|收入)[)）]', r'\1', s)
        s = re.sub(r'/(费用|损失|收益|亏损|收入)$', '', s)
    s = NOTE.sub('', s)
    s = re.sub(r'[（(]续[)）]', '', s)
    prev = None
    while prev != s:
        prev, s = s, PREFIX.sub('', s)
    s = NOTE.sub('', s)
    s = re.sub(r'[（(][^（）()]*(以|填)[^（）()]*$', '', s)  # a fill-in note cut off by a line wrap: 固定资产报废损失（收益以
    return s.strip('：:')


def value(printed: str) -> D:
    t = printed.strip().replace(',', '').replace('，', '')
    neg = t.startswith(('(', '（')) and t.endswith((')', '）'))
    t = t.strip('()（）')
    v = D(t)
    return -v if neg else v


# ---------------------------------------------------------------- canonical line items
# (key, statement, pattern on the normalised label, condition on the previous mapped key or None)
# Order matters inside a statement: the first matching unused rule wins.
FIN_COST = ('finance', 'interest_expense')
CANON = [
    # income statement — 一般企业
    ('total_rev', 'is', r'^营业总收入$', None),
    ('rev', 'is', r'^营业收入(?:合计|总计|总额)?$', None),
    ('total_cost', 'is', r'^营业总成本$', None),
    ('cogs', 'is', r'^营业成本$', None),
    ('tax_surcharge', 'is', r'^税金及附加$', None),
    ('selling', 'is', r'^销售费用$', None),
    ('admin', 'is', r'^管理费用$', None),
    ('rd_expense', 'is', r'^研发费用$', None),
    ('finance', 'is', r'^财务费用$', None),
    ('interest_expense', 'is', r'^利息费用$', ('finance',)),
    ('interest_income', 'is', r'^利息收入$', FIN_COST),
    ('other_income', 'is', r'^其他收益$', None),
    ('investment_income', 'is', r'^投资收益$', None),
    ('associate_income', 'is', r'^对联营企业和合营企业的投资收益$', None),
    ('fx_gain', 'is', r'^汇兑(净)?(收益|损益|损失)$', None),
    ('hedge_gain', 'is', r'^净敞口套期(收益|损益)$', None),
    ('fair_value', 'is', r'^公允价值变动(收益|损益|损失收益|收益损失)$', None),
    ('credit_impairment', 'is', r'^信用减值(损失(?:/转回)?|利得)$', None),  # 信用减值利得(损失): same sign convention
    ('asset_impairment', 'is', r'^(资产减值(损失|利得)|其他资产减值损失(?:/转回)?)$', None),
    ('asset_disposal', 'is', r'^资产处置(收益|损益|损失)$', None),
    ('operating_profit', 'is', r'^营业利润$', None),
    ('nonop_income', 'is', r'^营业外收入$', None),
    ('nonop_expense', 'is', r'^营业外支出$', None),
    ('pretax', 'is', r'^利润总额$', None),
    ('income_tax', 'is', r'^所得税(费用)?$', None),
    ('net_profit', 'is', r'^净利润$', None),
    ('continuing_profit', 'is', r'^持续经营净利润$', None),
    ('parent_net', 'is', r'^(归属于)?(母公司|本行|本公司)(股东|所有者)(的)?净利润(?:不适用不适用)?$', None),
    ('nci', 'is', r'^(?:归属于)?(少数股东损益|少数股东的净利润)(?:不适用不适用)?$', None),
    ('oci_net', 'is', r'^其他综合收益的税后净额$', None),
    ('comprehensive', 'is', r'^综合收益总额$', None),
    # 金融企业格式（银行 / 证券 / 保险）
    ('fin_interest_income', 'is', r'^利息收入$', None),
    ('fin_interest_expense', 'is', r'^利息支出$', None),
    ('nii', 'is', r'^(利息净收入|净利息收入|利息收入净额)$', None),
    ('fee_income', 'is', r'^手续费及佣金收入$', None),
    ('fee_expense', 'is', r'^手续费及佣金支出$', None),
    ('fee_net', 'is', r'^(手续费及佣金净收入|净手续费及佣金收入|手续费及佣金收入净额)$', None),
    ('brokerage_fee', 'is', r'^经纪业务手续费净收入$', None),
    ('underwriting_fee', 'is', r'^投资银行业务手续费净收入$', None),
    ('asset_management_fee', 'is', r'^资产管理业务手续费净收入$', None),
    ('other_business_rev', 'is', r'^其他业务收入$', None),
    ('surrender', 'is', r'^退保金$', None),
    ('claims_net', 'is', r'^赔付支出净额$', None),
    ('reserve_net', 'is', r'^提取保险(责任)?(合同)?准备金净额$', None),
    ('policy_dividend', 'is', r'^保单红利支出$', None),
    ('reinsurance_cost', 'is', r'^分保费用$', None),
    ('other_business_cost', 'is', r'^其他业务(成本|支出)$', None),
    ('opex_total', 'is', r'^营业(?:总支出|支出(?:合计|总计|总额)?)$', None),
    ('admin_fin', 'is', r'^业务及管理费$', None),
    ('earned_premium', 'is', r'^已赚保费$', None),
    ('insurance_revenue', 'is', r'^保险服务收入$', None),
    ('insurance_expense', 'is', r'^保险服务费用$', None),
    ('reinsurance_allocation', 'is', r'^分出保费的分摊$', None),
    ('reinsurance_recovery', 'is', r'^摊回保险服务费用$', None),
    ('insurance_finance', 'is', r'^承保财务损益$', None),
    ('reinsurance_finance', 'is', r'^分出再保险财务损益$', None),
    # balance sheet
    ('money_funds', 'bs', r'^(货币资金|现金及存放中央银行款项)$', None),
    ('trading_assets', 'bs', r'^交易性金融资产$', None),
    ('notes_receivable', 'bs', r'^应收票据$', None),
    ('ar', 'bs', r'^应收账款$', None),
    ('receivable_financing', 'bs', r'^应收款项融资$', None),
    ('prepayments', 'bs', r'^预付款项$', None),
    ('other_receivables', 'bs', r'^其他应收款$', None),
    ('inventory', 'bs', r'^存货$', None),
    ('contract_assets', 'bs', r'^合同资产$', None),
    ('current_assets', 'bs', r'^流动资产合计$', None),
    ('loans', 'bs', r'^(发放)?贷款(和|及)垫款$', None),
    ('reverse_repo', 'bs', r'^买入返售金融资产$', None),
    ('term_deposits', 'bs', r'^定期存款$', None),
    ('debt_investments', 'bs', r'^债权投资$', None),
    ('other_debt_investments', 'bs', r'^其他债权投资$', None),
    ('other_equity_investments', 'bs', r'^其他权益工具投资$', None),
    ('other_noncurrent_fin_assets', 'bs', r'^其他非流动金融资产$', None),
    ('long_equity_investment', 'bs', r'^长期股权投资$', None),
    ('investment_property', 'bs', r'^投资性房地产$', None),
    ('fixed_assets', 'bs', r'^固定资产$', None),
    ('construction', 'bs', r'^在建工程$', None),
    ('rou_assets', 'bs', r'^使用权资产$', None),
    ('intangible', 'bs', r'^无形资产$', None),
    ('development', 'bs', r'^开发支出$', None),
    ('goodwill', 'bs', r'^商誉$', None),
    ('dta', 'bs', r'^递延所得税资产$', None),
    ('noncurrent_assets', 'bs', r'^非流动资产合计$', None),
    ('assets', 'bs', r'^资产(总计|合计)$', None),
    ('short_debt', 'bs', r'^短期借款$', None),
    ('notes_payable', 'bs', r'^应付票据$', None),
    ('ap', 'bs', r'^应付账款$', None),
    ('advances', 'bs', r'^预收款项$', None),
    ('contract_liabilities', 'bs', r'^合同负债$', None),
    ('deposits', 'bs', r'^(吸收存款|客户存款)$', None),
    ('brokerage_payable', 'bs', r'^代理买卖证券款$', None),
    ('repo', 'bs', r'^卖出回购金融资产款$', None),
    ('trading_liabilities', 'bs', r'^交易性金融负债$', None),
    ('insurance_liabilities', 'bs', r'^保险合同负债$', None),
    ('payroll', 'bs', r'^应付职工薪酬$', None),
    ('taxes_payable', 'bs', r'^应交税费$', None),
    ('other_payables', 'bs', r'^其他应付款$', None),
    ('current_debt', 'bs', r'^一年内到期的非流动负债$', None),
    ('current_liabilities', 'bs', r'^流动负债合计$', None),
    ('long_debt', 'bs', r'^长期借款$', None),
    ('bonds', 'bs', r'^应付债券$', None),
    ('lease', 'bs', r'^租赁负债$', None),
    ('dtl', 'bs', r'^递延所得税负债$', None),
    ('deferred_income', 'bs', r'^递延收益$', None),
    ('provision_liabilities', 'bs', r'^预计负债$', None),  # not 'provisions': that key is the CFO-reconciliation 资产减值准备 row
    ('noncurrent_liabilities', 'bs', r'^非流动负债合计$', None),
    ('liabilities', 'bs', r'^负债合计$', None),
    ('share_capital', 'bs', r'^(实收资本|股本)(（或股本）)?$', None),
    ('capital_reserve', 'bs', r'^资本公积$', None),
    ('treasury_stock', 'bs', r'^库存股$', None),
    ('oci_reserve', 'bs', r'^其他综合收益$', None),
    ('surplus_reserve', 'bs', r'^盈余公积$', None),
    ('general_risk_reserve', 'bs', r'^一般风险准备$', None),
    ('retained', 'bs', r'^未分配利润$', None),
    ('parent_equity', 'bs', r'^归属于(?:母公司|本行)(所有者|股东)(的)?(权益|股东权益|所有者权益)(（或股东权益）)?合计$', None),
    ('nci_equity', 'bs', r'^少数股东权益$', None),
    ('equity', 'bs', r'^(所有者权益|股东权益)(（或股东权益）)?合计$', None),
    ('liabilities_equity', 'bs', r'^负债(和|及)(所有者权益|股东权益)(（或股东权益）)?(总计|合计)$', None),
    # cash flow
    ('sales_cash', 'cf', r'^销售商品、?提供劳务收到的现金$', None),
    ('tax_refund', 'cf', r'^收到的税费返还$', None),
    ('other_op_in', 'cf', r'^收到其他与经营活动有关的现金$', None),
    ('op_inflow', 'cf', r'^经营活动现金流入小计$', None),
    ('purchase_cash', 'cf', r'^购买商品、?接受劳务支付的现金$', None),
    ('employee_cash', 'cf', r'^支付给职工(以及|及)为职工支付的现金$', None),
    ('tax_paid', 'cf', r'^支付的各项税费$', None),
    ('other_op_out', 'cf', r'^支付其他与经营活动有关的现金$', None),
    ('op_outflow', 'cf', r'^经营活动现金流出小计$', None),
    ('cfo', 'cf', r'^经营活动(?:产生|使用|(?:\(使用\)|（使用）)/产生)的现金流量净额$', None),
    ('invest_recover', 'cf', r'^收回投资(收到|所收到)的现金$', None),
    ('invest_income_cash', 'cf', r'^取得投资收益(收到|所收到)的现金$', None),
    ('invest_inflow', 'cf', r'^投资活动现金流入小计$', None),
    ('cash_capex', 'cf', r'^购建固定资产、?无形资产和其他长期资产(支付|所支付)的现金$', None),
    ('invest_pay', 'cf', r'^投资(支付|所支付)的现金$', None),
    ('invest_outflow', 'cf', r'^投资活动现金流出小计$', None),
    ('cfi', 'cf', r'^投资活动(产生|使用)的现金流量净额$', None),
    ('equity_raise_cash', 'cf', r'^吸收投资收到的现金$', None),
    ('borrow_cash', 'cf', r'^取得借款收到的现金$', None),
    ('other_fin_pay', 'cf', r'^支付其他与筹资活动有关的现金$', None),
    ('disposal_cash', 'cf', r'^处置固定资产、?无形资产和其他长期资产收回的现金净额$', None),
    ('subsidiary_disposal_cash', 'cf', r'^处置子公司及其他营业单位收到的现金净额$', None),
    ('subsidiary_acquire_cash', 'cf', r'^取得子公司及其他营业单位支付的现金净额$', None),
    ('premium_cash', 'cf', r'^收到(签发保险合同保费取得|原保险合同保费取得)的现金$', None),
    ('claims_cash', 'cf', r'^支付(签发保险合同赔款|原保险合同赔付款项)的现金$', None),
    ('fee_paid_cash', 'cf', r'^支付手续费及佣金的现金$', None),
    # 金融业务经营现金行（工业集团内的财务公司 / 保险子公司也按此格式列示）
    ('fincf_deposits_in', 'cf', r'^(客户存款和同业存放款项|吸收存款和同业存放款项|吸收存款)净增加额$', None),
    ('fincf_central_bank_borrow_in', 'cf', r'^向中央银行借款净增加额$', None),
    ('fincf_other_fi_borrow_in', 'cf', r'^向其他金融机构拆入资金净增加额$', None),
    ('fincf_loans_decrease_in', 'cf', r'^(客户|发放)贷款(及|和)垫款净减少额$', None),
    ('fincf_placements_decrease_in', 'cf', r'^存放(中央银行)?(和|及)?(同业)?款项净减少额$', None),
    ('fincf_reinsurance_in', 'cf', r'^收到再保(险)?业务现金净额$', None),
    ('fincf_policyholder_in', 'cf', r'^保户储金及投资款净增加额$', None),
    ('fincf_interest_fee_in', 'cf', r'^收取利息、?手续费及佣金的现金$', None),
    ('fincf_margin_financing_in', 'cf', r'^融出资金净减少额$', None),
    ('fincf_margin_financing_out', 'cf', r'^融出资金净增加额$', None),
    ('fincf_trading_out', 'cf', r'^为交易目的而持有的金融资产净增加额$', None),
    ('fincf_trading_in', 'cf', r'^处置交易性金融资产净增加额$', None),
    ('fincf_borrowed_funds_out', 'cf', r'^拆入资金净减少额$', None),
    ('fincf_reverse_repo_out', 'cf', r'^返售业务资金净增加额$', None),
    ('fincf_repo_out', 'cf', r'^回购业务资金净减少额$', None),
    ('fincf_brokerage_out', 'cf', r'^代理买卖证券支付的现金净额$', None),
    ('fincf_borrowed_funds_in', 'cf', r'^拆入资金净增加额$', None),
    ('fincf_repo_in', 'cf', r'^回购业务资金净增加额$', None),
    ('fincf_brokerage_in', 'cf', r'^代理买卖证券收到的现金净额$', None),
    ('fincf_loans_out', 'cf', r'^(客户|发放)贷款(及|和)垫款净增加额$', None),
    ('fincf_deposits_out', 'cf', r'^(客户存款和同业存放款项|吸收存款和同业存放款项|吸收存款)净减少额$', None),
    ('fincf_placements_out', 'cf', r'^存放(中央银行)?(和|及)?(同业)?款项净增加额$', None),
    ('fincf_other_fi_borrow_out', 'cf', r'^向其他金融机构拆入资金净减少额$', None),
    ('fincf_lent_funds_out', 'cf', r'^拆出资金净增加额$', None),
    ('fincf_interest_fee_out', 'cf', r'^支付利息、?手续费及佣金的现金$', None),
    ('fincf_policy_dividend_out', 'cf', r'^支付保单红利的现金$', None),
    ('fin_inflow', 'cf', r'^筹资活动现金流入小计$', None),
    ('debt_repay', 'cf', r'^偿还债务支付的现金$', None),
    ('dividend_interest', 'cf', r'^分配股利、?利润或偿付利息支付的现金$', None),
    ('fin_outflow', 'cf', r'^筹资活动现金流出小计$', None),
    ('cff', 'cf', r'^筹资活动(?:产生|使用|(?:\(使用\)|（使用）)/产生)的现金流量净额$', None),
    ('cash_fx', 'cf', r'^汇率变动对现金及现金等价物的影响(额)?$', None),
    ('net_cash_change', 'cf', r'^现金及现金等价物净(增加|减少|变动|[（(]减少[）)]/增加)(/?（减少）|/?\(减少\))?(额)?$', None),  # 净增加(减少)额
    ('cash_open', 'cf', r'^(加：)?期初现金及现金等价物余额$', None),
    ('cash_close', 'cf', r'^期末现金及现金等价物余额$', None),
]
CANON_RE = [(k, s, re.compile(p), c) for k, s, p, c in CANON]
FORMAT_MARKERS = {  # checked in this order; a 营业成本 line overrides all (general format with a finance subsidiary)
    'insurance': ('insurance_revenue', 'earned_premium', 'insurance_expense'),
    'securities': ('brokerage_payable', 'brokerage_fee'),
    'bank': ('deposits', 'loans', 'nii'),
}


def contents_entry(row):
    """A table-of-contents line: a statement title followed only by page references (“8 - 9”)."""
    nums = [n['printed'].strip() for n in row['numbers']]
    return bool(nums) and all(re.fullmatch(r'\d{1,3}|[-－—~～]', t) for t in nums) and any(t.isdigit() for t in nums)


def segments(doc, rows_on_page, squash):
    """Rows of every consolidated statement, in reading order, split by page.

    A statement can start mid-page under the end of the previous one (e.g. the parent-company
    balance sheet), so the context switches at the title ROW, not at the page."""
    from statement_pages import printed_page
    titles = []
    cache = {}
    for i, page in enumerate(doc):
        page = printed_page(page)
        if not re.search(r'(资产负债表|利润表|现金流量表|权益变动表)', squash(page.get_text())):
            continue  # cheap text filter: row geometry only for pages that can hold a statement title
        rows = rows_on_page(page)
        for r in rows:
            m = TITLE.match(squash(r['label'])) if not contents_entry(r) else None
            if m:
                titles.append((i + 1, r['y'], m.group(1), STATEMENTS[m.group(2)]))
                cache[i + 1] = rows
    titles = [(p, y, '合并' if sc.startswith('合并') else sc, st) for p, y, sc, st in titles]  # 合并及公司: consolidated columns come first
    first = [t for t in titles if t[2] == '合并' and t[3] != 'eq']
    if not first:
        return {}
    start = first[0][0]
    stop = max(t[0] for t in titles if t[0] >= start and t[3] != 'eq')
    out, ctx, done, units, printed = {}, None, set(), {}, {}
    header_open = False
    headers = {}
    for p in range(start, min(len(doc), stop + 3) + 1):
        rows = cache.get(p) or rows_on_page(printed_page(doc[p - 1]))
        for idx, r in enumerate(rows):
            m = TITLE.match(squash(r['label'])) if not contents_entry(r) else None
            parent = PARENT_UNAUDITED_TITLE.fullmatch(squash(r['label']))
            if parent and ctx and ctx[0] == '合并' and STATEMENTS[parent.group(1)] == ctx[1]:
                done.add(ctx)
                ctx = ('公司', ctx[1])
                continue
            if m:
                scope, st = ('合并' if m.group(1).startswith('合并') else m.group(1)), STATEMENTS[m.group(2)]
                # a title only closes a statement that actually collected numeric rows: an audit opinion
                # listing "合并及母公司资产负债表、利润表…" in prose is not a statement
                if ctx and ctx != (scope, st) and ctx[0] == '合并' and any(x['numbers'] for rows_ in out.get(ctx[1], {}).values() for x in rows_):
                    done.add(ctx)
                ctx = (scope, st)
                units.setdefault(st, None)
                header_open = True
                if scope == '合并':
                    prev = squash(rows[idx-1]['label']) if idx else ''
                    owner = prev if re.fullmatch(r'.+有限公司', prev) else ''
                    header = dict(page=p, title=squash(r['label']), entity=owner, period=[], units=[])
                    headers.setdefault(st, {})[p] = header
                    printed.setdefault(st, re.sub(r'^(?:[0-9一二三四五六七八九十]+[、.．]|[（(][0-9一二三四五六七八九十]+[)）])', '',
                                                  re.sub(r'(?:（续）|\(续\)|[-－—]续)$', '', squash(r['label']))))
                continue
            if ctx and ctx[0] == '合并' and ctx[1] != 'eq' and ctx not in done:
                out.setdefault(ctx[1], {}).setdefault(p, []).append(r)
                # The unit is read from the header band between the title and the first amount row.
                # A header row may also carry a year ("2026年6月30日 人民币千元").
                if header_open and any(is_amount_cell(n['printed']) for n in r['numbers']):
                    header_open = False
                if header_open:
                    label = squash(r['label'])
                    if re.search(r'20\d\d年|本期|上期|上年同期', label):
                        header['period'].append(label)
                    scale = header_unit(label)
                    if scale is not None:
                        if units.get(ctx[1]) not in (None, scale):
                            raise ValueError('STATEMENT_HEADER_UNIT_CONFLICT ' + ctx[1])
                        units[ctx[1]] = scale
                        header['units'].append(dict(text=label, y=r['y'], scale=str(scale)))
    out['_headers'] = headers
    out['_units'] = {k: v for k, v in units.items() if v is not None}
    out['_titles'] = printed
    return out


def unit_of(text: str, strict=True):
    """Unit of a statement: 单位：千元 / 金额单位为人民币百万元 / a bare 人民币元 header line."""
    m = re.search(r'(?:单位|金额单位|货币单位)[^。]{0,8}?(?:人民币)?(百万元|千元|万元|元)', text)
    if not m and not strict:
        m = re.fullmatch(r'[（(]?(?:人民币)?(百万元|千元|万元|元)[)）]?', text.strip())
    if not m:
        return D(1) if strict else None
    return dict(UNITS)[m.group(1)]


def is_amount_cell(printed):
    t = printed.strip()
    return bool(AMOUNT.match(t)) and (',' in t or '.' in t or t.startswith(('(', '（')))


def header_unit(text):
    """Unit printed in a statement header row, or None.

    Accepts the labelled forms (单位：千元 / 金额单位：人民币百万元), a bare unit cell (（人民币元）)
    and a header row that ends with the currency unit (“截至2026年6月30日止六个月期间 人民币千元”).
    """
    if re.search(r'每股|母公司|本行单体|其他表格', text):
        return None
    narrative = re.fullmatch(
        r'[（(]?(?:除另有(?:标明|说明|注明|指明)外[，,]?)?(?:所有|各项|以下)?金额(?:均)?以(?:人民币|RMB)'
        r'(百万元|千元|万元|元)(?:为单位)?(?:列示|表示|呈列|披露)[。]?[)）]?', re.sub(r'\s+', '', text))
    if narrative:
        return dict(UNITS)[narrative[1]]
    found = unit_of(text, strict=False)
    if found is not None:
        return found
    m = re.search(r'(?:人民币|RMB)(百万元|千元|万元|元)[)）]?$', text.strip())
    return dict(UNITS)[m.group(1)] if m else None


def explicit_unit(text):
    """A labelled unit (单位：…) on a page, or None; never a default."""
    m = re.search(r'(?:单位|金额单位|货币单位)[^。]{0,8}?(?:人民币)?(百万元|千元|万元|元)', text)
    return dict(UNITS)[m.group(1)] if m else None


def group_lanes(rows, header, page=None):
    """Use repeated year labels on joint flow statements, never serial-number density."""
    if not header or '合并' not in header['title']:
        return
    labels = [re.sub(r'\s+', '', r['label']) for r in rows]
    group = r'本?集团'
    solo = r'(?:本?银行|本行|母公司|本公司)'
    order = next((x for x in labels if re.fullmatch(
        rf'(?:{group}{solo}|{solo}{group}){{1,2}}', x)), None)
    if not order:
        return
    for row in rows:
        years = [n for n in row['numbers'] if re.fullmatch('20[0-9]{2}', n['printed'])]
        if row['label'].count('年') != 4:
            continue
        if len(years) != 4 and page is not None:
            # Printed year labels can be PDF text, not numeric cells. Bind all
            # four to word geometry on the exact header baseline, and require
            # their ordered years to agree with the independently parsed label.
            words = page.get_text('words')
            physical = []
            if isinstance(words, (list, tuple)):
                for w in words:
                    if not isinstance(w, (list, tuple)) or len(w) < 5:
                        continue
                    if w[1] <= row['y'] <= w[3]:
                        match = re.fullmatch(r'(?:截至)?(20[0-9]{2})(?:年)?', w[4])
                        if match:
                            physical.append(dict(printed=match[1], bbox=w[:4]))
            physical.sort(key=lambda n: n['bbox'][2])
            printed = re.findall(r'(20[0-9]{2})年', row['label'])
            if len(physical) == 4 and [n['printed'] for n in physical] == printed:
                years = physical
        if len(years) != 4:
            raise ValueError('JOINT_PERIOD_COLUMNS')
        names = re.findall(group+'|'+solo, order)
        names = [x for k in names for x in (k,k)] if len(names)==2 else names
        current = max(int(y['printed']) for y in years)
        expected = [str(current), str(current-1)]
        if not header.get('period') or any(str(current)+'年' not in p for p in header['period']):
            raise ValueError('JOINT_PERIOD_HEADER')
        xs = [n['bbox'][2] for n in years]
        choice = [i for i,x in enumerate(names) if '集团' in x]
        for indexes in (choice,[i for i in range(4) if i not in choice]):
            if [years[i]['printed'] for i in indexes] != expected:
                raise ValueError('JOINT_PERIOD_COLUMNS')
        # Each right edge belongs to its nearest printed year. Require four
        # header lanes and both selected amounts on a common baseline.
        gap = min(b-a for a,b in zip(xs,xs[1:]))
        if gap <= 0:
            raise ValueError('JOINT_COLUMN_ORDER')
        samples = [[] for _ in xs]
        for line in rows:
            if line['y'] <= row['y']:
                continue
            aligned = [[n['bbox'][2] for n in line['numbers']
                        if AMOUNT.fullmatch(n['printed']) and abs(n['bbox'][2]-x)<gap/2]
                       for x in xs]
            if all(len(aligned[i])==1 for i in choice):
                for bucket, hit in zip(samples, aligned):
                    bucket.extend(hit)
        if not all(samples[i] for i in choice):
            raise ValueError('JOINT_AMOUNT_LANES')
        return [(min(samples[i])-4,max(samples[i])+4) for i in choice]


def amount_columns(rows, column_indices=(0, 1)):
    """Two value columns of a statement page: current (left) and prior (right).

    Right edges of clear amounts (comma, decimals or parentheses) are clustered; parenthesised
    negatives sit a few points right of positives, so clusters within 8pt merge."""
    edges = []
    for r in rows:
        for n in r['numbers']:
            t = n['printed'].strip()
            if AMOUNT.match(t) and (',' in t or '.' in t or t.startswith(('(', '（'))):
                edges.append(n['bbox'][2])
    edges.sort()
    clusters = []
    for x in edges:
        if clusters and x - clusters[-1][-1] <= 8:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    if not clusters:
        return None
    top = max(len(c) for c in clusters)
    big = sorted((c for c in clusters if len(c) >= max(3, top * 0.25)), key=min)
    if len(big) <= max(column_indices):
        return None
    return [(min(big[index]) - 4, max(big[index]) + 4) for index in column_indices]


def align_statement_cells(rows, cols, statement, continuation):
    """Rejoin a vertically offset note/amount line only at disjoint amount columns."""
    def positions(row):
        return {j for j, (lo, hi) in enumerate(cols) for cell in row['numbers']
                if lo <= cell['bbox'][2] <= hi and AMOUNT.fullmatch(cell['printed'].strip())}

    result = []
    for i, r in enumerate(rows):
        # One amount may be centred across two lines while its peer sits on
        # the first line. Both columns and an exact accounting label must agree.
        if result and positions(result[-1]) == {0} and positions(r) == {1}:
            prev = result[-1]
            gap = r['y'] - prev['y']
            label = prev['label'] + r['label']
            suffix = rows[i+1] if i + 1 < len(rows) else None
            if (not r['label'] and suffix and not suffix['numbers']
                    and 0 < suffix['y'] - r['y'] <= 9):
                label += suffix['label']
            if (0 < gap <= (9 if not r['label'] else 17)
                    and (not r['label'] or norm(prev['label']) == '归属于母公司股东的')
                    and any(st == statement and rx.fullmatch(norm(label)) for _, st, rx, _ in CANON_RE)):
                result[-1] = dict(prev, label=label, numbers=prev['numbers'] + r['numbers'])
                continue
        if result and not r['label'].strip() and positions(r) and 0 < r['y'] - result[-1]['y'] <= 9:
            prev = result[-1]
            note_only = (prev['numbers'] and all(NOTE_REF.fullmatch(n['printed'].strip())
                         and n['bbox'][2] < cols[0][0] for n in prev['numbers']))
            fx = statement == 'cf' and norm(prev['label']).startswith('汇率变动对现金及现金等价物的')
            if (note_only or fx) and not positions(prev).intersection(positions(r)):
                result[-1] = dict(prev, numbers=prev['numbers'] + r['numbers'])
                continue
        result.append(r)
    if statement == 'cf':
        for i, row in enumerate(result):
            prefix = norm(row['label'])
            if prefix not in ('汇率变动对现金及现金等价物的', '汇率变动对现金及现金等价物的影'):
                continue
            # The two characters may be separated by the page break and its running header.
            tail = '汇率变动对现金及现金等价物的影响'[len(prefix):]
            following = result[i+1:] + continuation[:4]
            for nxt in following:
                if nxt['label'].strip() == tail and not nxt['numbers']:
                    result[i] = dict(row, label=row['label'] + tail)
                    break
                if positions(nxt) or norm(nxt['label']) in ('现金及现金等价物净增加额', '现金净增加额'):
                    break
    return result


def merge_split_cells(rows, canonical):
    """Re-join one wrapped line item whose cells landed on two visual rows.

    In narrow quarterly statements a two-line label (“经营活动产生的现金流量净 / 额”) can put the
    current cell on the first label line and the comparative cell half a line lower on a row with no
    label.  The two rows are one item only when the first label is not a line item by itself, the
    lower row has no label, they are within 10pt, and their cells sit in different columns.  The
    merged row takes the lower baseline, so the label tail below it is recovered by labelled_rows.
    """
    out = []
    for row in rows:
        prev = out[-1] if out else None
        if (prev is not None and row['numbers'] and prev['numbers'] and not norm(row['label'])
                and norm(prev['label']) and not canonical(norm(prev['label']))
                and 0 < row['y'] - prev['y'] <= 10
                and not any(a['bbox'][0] < b['bbox'][2] and b['bbox'][0] < a['bbox'][2]
                            for a in prev['numbers'] for b in row['numbers'])):
            out[-1] = dict(prev, y=row['y'], numbers=sorted(prev['numbers'] + row['numbers'], key=lambda n: n['bbox'][0]))
            continue
        out.append(row)
    return out


def labelled_rows(rows, statement=None):
    """For ambiguous amount rows, recover nearby wrapped canonical labels."""
    patterns = [rx for _, st, rx, _ in CANON_RE if statement in (None, st)]

    def canonical(label):
        label = re.sub(r'[（(](转下页|承上页)[）)]$', '', label)
        return any(rx.fullmatch(label) for rx in patterns)

    rows = merge_split_cells(rows, canonical)
    out = []
    for i, row in enumerate(rows):
        if not row['numbers']:
            continue
        label = row['label']
        normalized = norm(label)
        # A wrapped ownership prefix changes the meaning even when the
        # amount line alone matches the consolidated net profit subtotal.
        if statement == 'is' and normalized == '净利润' and i:
            prev = rows[i - 1]
            if (not prev['numbers'] and 0 < row['y'] - prev['y'] <= 22
                    and re.fullmatch(r'归属于(?:母公司|本行|本公司)(?:股东|所有者)的?', norm(prev['label']))
                    and canonical(norm(prev['label'] + label))):
                label = prev['label'] + label
                normalized = norm(label)
        # A centered note reference can sit on the amount baseline between
        # two halves of a cash subtotal. Never consume a neighbouring value.
        if (statement == 'cf' and 0 < i < len(rows) - 1
                and re.fullmatch(r'(?:附注)?[一二三四五六七八九十]+[（(]\d+[）)](?:[（(]\d+[）)])?', re.sub(r'\s+', '', label))):
            top, bottom = rows[i - 1], rows[i + 1]
            joined = top['label'] + bottom['label']
            if (not top['numbers'] and not bottom['numbers']
                    and 0 < row['y'] - top['y'] <= 10 and 0 < bottom['y'] - row['y'] <= 10
                    and top['label'].strip() and bottom['label'].strip()
                    and norm(joined).endswith('现金流量净额') and canonical(norm(joined))
                    and canonical(norm(joined + label))):
                label = joined + label
                normalized = norm(label)
        short = len(normalized) < 2
        if short or not canonical(normalized):
            own = '' if NOTE_REF.fullmatch(re.sub(r'\s+', '', label)) else label
            above = []
            y = row['y']
            for preceding in reversed(rows[max(0, i - 3):i]):
                if preceding['numbers'] or y - preceding['y'] > 22:
                    break
                above.insert(0, preceding['label'])
                y = preceding['y']
            following = rows[i + 1] if i + 1 < len(rows) else None
            below = (following['label'] if following and not following['numbers']
                     and following['y'] - row['y'] <= 10 else '')
            reconstructed = next(
                (candidate for n in range(len(above) + 1)
                 for tail in ((own + below, own) if short else (own, own + below))
                 if (candidate := ''.join(above[len(above) - n:]) + tail)
                 and canonical(norm(candidate))), None)
            if reconstructed is not None:
                label = reconstructed
            elif short:
                near = above[-1] if above and row['y'] - rows[i - 1]['y'] <= 10 else ''
                label = near + own + below
        out.append(dict(row, label=label))
    return out


# Lines that are expenses by nature. Canonical ledger convention: an expense is POSITIVE (CAS general format).
# Reports that print expenses negative (IFRS style, 美的 / 招行 / 中国人寿) are normalised at intake; the cell
# keeps the printed text and a `sign_flipped` flag, and the validator re-reads it with the flip.
COST_PARTS = ('cogs', 'tax_surcharge', 'selling', 'admin', 'rd_expense', 'finance', 'fin_interest_expense', 'fee_expense',
              'surrender', 'claims_net', 'reserve_net', 'policy_dividend', 'reinsurance_cost')


def revenue_parts(keys):
    """Lines that make up 营业总收入 in the general format: 营业收入 plus any financial-business lines.

    A group with a finance company prints gross 利息收入 / 手续费及佣金收入 / 已赚保费; a mixed platform
    (e.g. a broker inside a general-format group) prints the net lines 利息净收入 / 手续费及佣金净收入.
    A net line replaces its gross counterpart, whose expense side is then not a 营业总成本 line.
    """
    out = ['rev']
    out.append('nii' if 'nii' in keys else 'fin_interest_income')
    out.append('fee_net' if 'fee_net' in keys else 'fee_income')
    out.append('earned_premium')
    return [k for k in out if k in keys]


def cost_parts(keys):
    """营业总成本 lines in the general format, excluding expense legs already netted in a revenue line."""
    netted = {'fin_interest_expense'} if 'nii' in keys else set()
    netted |= {'fee_expense'} if 'fee_net' in keys else set()
    return [k for k in COST_PARTS if k in keys and k not in netted]


# Canonical keys added by FIN-6 (financial-business operating cash rows).  A ledger written before
# them (no current fact schema) never carried these rows; replays skip them for that ledger only,
# and every other replayed cell must still match exactly.
ADDED_CANON_FIN6 = frozenset(k for k, *_ in CANON if k.startswith('fincf_'))


def predates_key(ledger, key):
    base = key[:-6] if key.endswith('_prior') else key
    issuer = ledger.get('issuer', {})
    archived = (issuer.get('offline_candidate') and issuer.get('source_coverage_version') == 1
                and issuer.get('note_binding_version') != 1)
    return (base in ADDED_CANON_FIN6 and key not in ledger.get('facts', {})
            and (issuer.get('fact_schema') != 'EIGHT_FIELD_FACTS_V1' or archived))



ANNOTATION_FIELDS = ('table', 'table_title_basis', 'printed_row')  # printed_row: FIN-6 repair 1 (扣非 row as printed)


def replay_matches(ledger, fact, observed):
    """Every field re-read from the PDF equals the ledger fact (extra ledger fields are allowed).

    The FIN-6 table annotations are absent from ledgers written before the current fact schema;
    only for those ledgers an absent annotation is not drift.
    """
    if not isinstance(observed, dict):
        return False
    legacy = ledger.get('issuer', {}).get('fact_schema') != 'EIGHT_FIELD_FACTS_V1'
    return all(observed.get(f) == v for f, v in fact.items()
               if not (legacy and f in ANNOTATION_FIELDS and f not in observed))


EXPENSE_KEYS = ('cogs', 'tax_surcharge', 'selling', 'admin', 'rd_expense', 'finance', 'interest_expense', 'nonop_expense', 'income_tax',
                'opex_total', 'total_cost', 'fin_interest_expense', 'fee_expense', 'admin_fin', 'other_business_cost', 'surrender', 'claims_net',
                'reserve_net', 'policy_dividend', 'reinsurance_cost', 'insurance_expense', 'reinsurance_allocation', 'insurance_finance')


FUTURES_REVENUE = ('fee_net','nii','investment_income','other_income','fair_value','fx_gain','other_business_rev','asset_disposal')
FUTURES_COST = ('futures_reserve','tax_surcharge','admin_fin','credit_impairment','asset_impairment','other_business_cost')


def futures_columns(doc, pages, squash):
    """Require business scope, customer margin and a consolidated futures expense line."""
    texts = {p:squash(doc[p-1].get_text()) for p in pages.get('is',())}
    if not any('期货风险准备支出' in s and '手续费及佣金净收入' in s and '营业总支出' in s for s in texts.values()):
        return {}
    if not any('应付货币保证金' in squash(doc[p-1].get_text()) for p in pages.get('bs',())):
        return {}
    if not any(re.search('业务主要包括[：:]期货经纪业务[^。]*风险管理业务',squash(p.get_text())) for p in doc):
        return {}
    refs = {}
    years = []
    for p in texts:
        for header in (p,p-1):
            if header not in texts or not re.search(r'合并利润表.*项目附注20\d\d年半年度20\d\d年半年度',texts[header]):
                continue
            years = re.findall(r'20\d\d(?=年半年度)',texts[header].rsplit('项目附注',1)[1])
            if len(years)!=2 or int(years[0])!=int(years[1])+1:
                return {}
            boxes = [w for w in doc[header-1].get_text('words') if w[4]=='附注']
            if not boxes:
                continue
            left,right = boxes[-1][0],boxes[-1][2]
            refs[p]=[w for w in doc[p-1].get_text('words')
                     if re.fullmatch('[一二三四五六七八九十]+[0-9]+',w[4]) and w[0]<right and w[2]>left]
            break
    if refs:
        for p in pages.get('cf',()):
            text=squash(doc[p-1].get_text())
            if '合并现金流量表' in text:
                boxes=[w for w in doc[p-1].get_text('words') if w[4]=='附注']
                if not boxes or '项目附注'+years[0]+'年半年度'+years[1]+'年半年度' not in text:
                    break
                left,right=boxes[-1][0],boxes[-1][2]
                for page in pages['cf']:
                    if page>=p:
                        refs[page]=[w for w in doc[page-1].get_text('words') if
                            re.fullmatch('[一二三四五六七八九十]+[0-9]+',w[4]) and w[0]<right and w[2]>left]
                break
    return refs


def separate_references(page, rows, cols, number, previous=None):
    """Separate a labelled note lane from account wording and the two amount lanes."""
    words = page.get_text('words')
    if not isinstance(words, (list, tuple)) or not all(
            isinstance(w, (list, tuple)) and len(w) >= 5 for w in words):
        return rows, None
    headers = [w for w in words if w[4] == '附注' and w[2] < cols[0][0]
               and any('附注' in row['label'] and w[1] <= row['y'] <= w[3]
                       and ('项目' in row['label'] or '本期' in row['label'] or '年' in row['label'])
                       for row in rows)]
    edges = [(a+b)/2 for a,b in cols]
    if len(headers) == 1:
        h = headers[0]
        lane = dict(header_page=number, header_box=list(h[:4]), edges=edges)
    elif (not headers and previous and previous['page']==number-1
          and all(abs(a-b)<=8 for a,b in zip(previous['edges'],edges))
          and not any(re.search('母公司(?:利润表|现金流量表|资产负债表)|单位[:：]|项目附注',x['label']) for x in rows)):
        lane = dict(previous)
    else:
        return rows, None
    lane['page'] = number
    h = lane['header_box']
    center = (h[0]+h[2])/2
    radius = (edges[0]-center)/3
    out = []
    for i,row in enumerate(rows):
        if number == lane['header_page'] and row['y'] <= h[3]:
            out.append(row)
            continue
        candidates = [w for w in words if w[1]<=row['y']<=w[3]
                      and abs((w[0]+w[2])/2-center)<radius
                      and re.fullmatch(r'(?:附注)?[一二三四五六七八九十百]+[-－—–.、．]\d+(?:[（(]\d+[）)])?',w[4])]
        if len(candidates)!=1 or not row['label'].endswith(candidates[0][4]):
            out.append(row)
            continue
        note = candidates[0]
        # A number embedded in the name is not a separate reference.
        left = [w for w in words if w[1]<=row['y']<=w[3] and w[2]<=note[0]]
        if left and note[0]-max(w[2] for w in left)<(h[3]-h[1])/2:
            out.append(row)
            continue
        proof=dict(lane, text=note[4], bbox=list(note[:4]))
        out.append(dict(row,label=row['label'][:-len(note[4])],note_column=proof))
    for i,row in enumerate(out[:-1]):
        nxt = out[i+1]
        if (row.get('note_column') and not row['numbers'] and nxt['numbers']
                and not nxt['label'] and 0<nxt['y']-row['y']<=10):
            out[i+1]=dict(nxt,note_column=row['note_column'])
    return out,lane


def validate_carry(before, after):
    """Both physical rows must prove the same pair before consuming the second."""
    from table_evidence import aligned

    if not before or after['page'] != before['page'] + 1 or any(
            before[k] != after[k] for k in ('table', 'label', 'scale')):
        raise ValueError('STATEMENT_CARRY_SCOPE')
    a, b = before['header'], after['header']
    if (not a or not b or not a['period'] or a['period'] != b['period']
            or not a['entity'] or a['entity'] != b['entity']
            or len(before['cells']) != 2 or len(after['cells']) != 2):
        raise ValueError('STATEMENT_CARRY_HEADER')
    if not aligned(after['cells'], [c['bbox'] for c in before['cells']]) or any(
            value(x['printed']) != value(y['printed']) for x, y in zip(before['cells'], after['cells'])):
        raise ValueError('STATEMENT_CARRY_CONFLICT ' + before['label'])


def closed_financing_extras(facts, directions):
    """Admit original row labels only when their entire financing section ties in both columns.

    No guessed semantic synonyms, no zero for missing cells, no mixing child and
    parent totals. Unknown rows remain unmapped if no complete partition exists.
    """
    import hashlib
    extras = {}
    for direction, subtotal in (('in', 'fin_inflow'), ('out', 'fin_outflow')):
        items = directions[direction]
        target = facts.get(subtotal)
        if not items or not target:
            continue
        rows = [row for _, row in items]
        if (any(not row[side] for row in rows + [target] for side in ('current', 'prior'))
                or len(set((row['label'], row['page']) for row in rows)) != len(rows)
                or len({row['scale'] for row in rows + [target]}) != 1):
            continue
        if any(sum(value(row[side]['printed']) * row['scale'] for row in rows)
               != value(target[side]['printed']) * target['scale'] for side in ('current', 'prior')):
            continue
        unknown = [row for key, row in items if key is None]
        if len({row['label'] for row in unknown}) != len(unknown):
            continue
        for row in unknown:
            key = 'fin_extra_' + direction + '_' + hashlib.sha256(row['label'].encode()).hexdigest()[:16]
            extras[key] = row
    return extras


def extract(doc, rows_on_page, squash, *, legacy_shared_page=False, legacy_bank_labels=False, income_rows=None, open_financing_rows=False, strict_joint_lanes=True):
    from statement_pages import printed_page
    segs = segments(doc, rows_on_page, squash)
    segs.pop('_units', None)
    titles = segs.pop('_titles', {})
    headers = segs.pop('_headers', {})
    facts, unmapped, notes, aliases = {}, [], [], []
    financial_totals = {}
    directions = {'in': [], 'out': []}
    zone = None
    unit_missing, unit_source = [], {}
    pages = {st: sorted(ps) for st, ps in segs.items()}
    refs = futures_columns(doc,pages,squash)
    for st in ('is', 'bs', 'cf'):
        if st not in segs:
            notes.append('STATEMENT_NOT_FOUND ' + st)
            continue
        used, last = set(), None
        lane = None
        pending = None
        unit_header = None
        column_indices = (0, 1)
        for p in sorted(segs[st]):
            rows = segs[st][p]
            # the unit is read once per statement (header line under the title) and carried to its
            # continuation pages; a page-level text search would pick up a neighbouring note's unit.
            # Nothing found is never silently 元: the statement is flagged and must be proven by the
            # summary table's declared unit (summary_unit_check) before any fact is written.
            page_header = headers.get(st, {}).get(p)
            if page_header:
                if unit_header and unit_header['entity'] and page_header['entity'] and (
                        unit_header['entity'] != page_header['entity']):
                    raise ValueError('STATEMENT_HEADER_ENTITY ' + st)
                if page_header['units']:
                    unit_header = page_header
                elif unit_header and not re.search('续',page_header['title']):
                    unit_header = None
            scale = D(unit_header['units'][0]['scale']) if unit_header else None
            if scale is None:
                scale = D(1)
                if st not in unit_missing:
                    unit_missing.append(st)
                    notes.append('STATEMENT_UNIT_NOT_PRINTED ' + st)
            unit_source.setdefault(st, 'header' if unit_header else 'not_found')
            # Combined statements can be ordered by entity (group 2 periods,
            # company 2 periods) or by period (group and company within each).
            for row in rows:
                header = squash(row['label'])
                if re.search(r'(本集团|合并)(本行|公司|母公司)(本集团|合并)(本行|公司|母公司)', header):
                    column_indices = (0, 2)
                    break
            joint = group_lanes(rows, page_header, printed_page(doc[p-1])) if st=='is' and strict_joint_lanes else None
            cols = joint or amount_columns(rows, column_indices)
            if cols is None and not legacy_shared_page:
                # Short statement fragment below a different table. Prefer the
                # adjacent page of THIS statement if both columns are witnessed.
                for neighbor in (p + 1, p - 1):
                    candidate = amount_columns(segs[st].get(neighbor, []), column_indices)
                    if candidate and any(all(any(lo <= n['bbox'][2] <= hi and AMOUNT.match(n['printed'].strip())
                                                 for n in row['numbers']) for lo, hi in candidate)
                                         for row in rows):
                        cols = candidate
                        break
            if cols is None:
                cols = amount_columns(rows_on_page(doc[p - 1]), column_indices)
            if cols is None:
                continue
            rows,lane=separate_references(printed_page(doc[p-1]),rows,cols,p,lane)
            rows = align_statement_cells(rows, cols, st, segs[st].get(p + 1, []))
            for r in labelled_rows(rows, st):
                cells = [None, None]
                for n in r['numbers']:
                    t = n['printed'].strip()
                    if not AMOUNT.match(t):
                        continue
                    for j, (lo, hi) in enumerate(cols):
                        if lo <= n['bbox'][2] <= hi and cells[j] is None:
                            cells[j] = n
                if cells == [None, None]:
                    continue
                raw = r['label']
                if st in ('is','cf') and p in refs:
                    matches = [w for w in refs[p] if w[1]<=r['y']<=w[3] and squash(raw).endswith(w[4])]
                    if len(matches)==1:
                        raw = squash(raw).removesuffix(matches[0][4])
                marker = re.search(r'[（(](转下页|承上页)[）)]$', squash(raw))
                lab = norm(squash(raw)[:marker.start()] if marker else raw)
                if marker:
                    if not page_header and pending and marker[1]=='承上页':
                        # Untitled continuation must start with the matching carry.
                        # A new currency, period or entity cancels inheritance.
                        prefix = ''.join(squash(x['label']) for x in rows if x['y'] < r['y'])
                        prefix = prefix.replace(pending['header']['entity'], '').replace(squash(raw), '')
                        if re.search(r'公司|集团|母行|单位|人民币|20\d\d年|上期|本期|报表|利润表', prefix):
                            raise ValueError('STATEMENT_CARRY_HEADER')
                        page_header = dict(pending['header'], page=p, inherited=pending['page'])
                    if not all(cells) or not unit_header or not page_header:
                        raise ValueError('STATEMENT_CARRY_INCOMPLETE ' + lab)
                    source = dict(page=p, label=lab, raw=raw, cells=cells, header=page_header,
                                  scale=str(scale), table=titles.get(st))
                    if marker[1] == '承上页':
                        validate_carry(pending, source)
                        if last in facts and facts[last].get('carry_out') == pending:
                            facts[last]['carry_in'] = source
                        pending = None
                        continue
                    if pending or any(f['label']==lab and f['statement']==st for f in facts.values()):
                        raise ValueError('STATEMENT_CARRY_DUPLICATE ' + lab)
                    pending = source
                elif pending and any(c and is_amount_cell(c['printed']) for c in cells):
                    raise ValueError('STATEMENT_CARRY_INTERRUPTED ' + lab)
                if re.search(r'(年度|季度)报告', lab):  # running footer with the page number
                    continue
                if legacy_bank_labels and lab in ('其他业务支出', '归属于本行股东权益合计', '现金及现金等价物净（减少）/增加额'):
                    continue
                key = None
                if st=='is' and p in refs and any(k in used and kind=='is' and rx.match(lab)
                        for k,kind,rx,_ in CANON_RE if k in FUTURES_REVENUE+FUTURES_COST):
                    raise ValueError('FUTURES_DUPLICATE_COMPONENT '+lab)
                if st=='is' and p in refs and lab=='期货风险准备支出':
                    if 'futures_reserve' in used:
                        raise ValueError('FUTURES_DUPLICATE_RESERVE')
                    key='futures_reserve'
                for k, s_, rx, cond in CANON_RE:
                    if s_ == st and k not in used and rx.match(lab) and (cond is None or last in cond):
                        key = k
                        break
                if st == 'is' and lab in ('收入合计','收入总计','支出合计','支出总计'):
                    # These names can also belong to other models. Resolve only after routing.
                    target = 'rev' if lab.startswith('收入') else 'opex_total'
                    financial_totals.setdefault(target, []).append(dict(statement=st, page=p, label=lab,
                        raw_label=r['label'], scale=scale, current=cells[0], prior=cells[1], table=titles.get(st)))
                # A canonical predecessor is not a parent. Keep the physical lanes also
                # for unknown rows, without changing their immutable review anchors.
                if st == 'is' and income_rows is not None:
                    income_rows.append(dict(key=key, page=p, y=r['y'], label=lab,
                                            cells=cells, header=unit_header, columns=cols))
                if joint and key is None and raw.endswith(('(续)', '（续）')):
                    matched = [f for f in facts.values() if f['statement']==st and f['label']==lab]
                    if matched:
                        if len(matched) != 1:
                            raise ValueError('JOINT_CARRY_AMBIGUOUS '+lab)
                        old, = matched
                        if (old['scale']!=scale or not all(cells) or
                                any(not old[k] or value(old[k]['printed'])!=value(c['printed'])
                                    for c,k in zip(cells,('current','prior')))):
                            raise ValueError('JOINT_CARRY_CONFLICT '+lab)
                        continue
                if open_financing_rows and st == 'cf':
                    if key == 'cfi':
                        zone = 'in'
                    elif key == 'fin_inflow':
                        zone = 'out'
                    elif key in ('fin_outflow', 'cff'):
                        zone = None
                    elif zone and not squash(raw).startswith(('其中', '加：其中', '减：其中')) and unit_header:
                        directions[zone].append((key, dict(statement=st,page=p,label=lab,
                            raw_label=r['label'],scale=scale,current=cells[0],prior=cells[1],table=titles.get(st))))
                if key is None:
                    unmapped.append({'statement': st, 'page': p, 'label': lab, 'y': r['y'], 'after': last,
                                     'current': cells[0]['printed'] if cells[0] else None,
                                     'prior': cells[1]['printed'] if cells[1] else None})
                    continue
                used.add(key)
                last = key
                facts[key] = {'statement': st, 'page': p, 'label': lab, 'raw_label': r['label'], 'scale': scale,
                              'current': cells[0], 'prior': cells[1], 'table': titles.get(st)}
                if marker:
                    facts[key]['carry_out'] = pending
                if unit_header and any('金额' in u['text'] and '以人民币' in u['text'] for u in unit_header['units']):
                    facts[key]['unit_header'] = unit_header
                if r.get('note_column'):
                    facts[key]['note_column']=r['note_column']
                    facts[key]['raw_label'] += r['note_column']['text']
        if pending:
            raise ValueError('STATEMENT_CARRY_UNPAIRED ' + pending['label'])
    # A 营业成本 line means the general format, even when a finance subsidiary adds 利息收入 / 吸收存款 lines.
    fmt = 'general'
    if 'cogs' not in facts:
        for f, markers in FORMAT_MARKERS.items():
            if any(m in facts for m in markers):
                fmt = f
                break
    # Sign convention: CAS general format prints expenses as positive numbers; some (IFRS-style)
    # financial statements print them negative. Decided from the large cost lines, never per item.
    if refs and 'futures_reserve' in facts and not {'cogs','loans','deposits','insurance_revenue','rev'} & facts.keys():
        fmt='futures'
    if fmt == 'bank' and 'nii' in facts and not legacy_bank_labels:
        for key, candidates in financial_totals.items():
            if key not in facts and len(candidates)==1 and not (key=='rev' and 'total_rev' in facts):
                candidate = candidates[0]
                if candidate['current'] and candidate['prior']:
                    facts[key] = candidate
                    unmapped = [r for r in unmapped if not (r['statement']=='is' and r['page']==candidate['page']
                                                           and r['label']==candidate['label'])]
    if open_financing_rows:
        extras = closed_financing_extras(facts, directions)
        facts.update(extras)
        accepted = {(row['page'], row['label']) for row in extras.values()}
        unmapped = [row for row in unmapped if row['statement'] != 'cf' or
                    (row['page'], row['label']) not in accepted]
    aliases.extend(alias_total_revenue(fmt, facts, unmapped))
    probe = [value(facts[k]['current']['printed']) for k in ('cogs', 'opex_total', 'total_cost', 'admin_fin', 'income_tax') if k in facts and facts[k]['current']]
    # A tax benefit is a reversal, not evidence that operating expenses changed convention.
    if fmt == 'bank' and all(k in facts and facts[k]['current'] for k in ('opex_total','admin_fin')):
        probe = [value(facts[k]['current']['printed']) for k in ('opex_total','admin_fin')]
    convention = 'expenses_negative' if probe and all(v < 0 for v in probe) else 'expenses_positive'
    return {'format': fmt, 'convention': convention, 'pages': pages, 'facts': facts, 'unmapped': unmapped, 'notes': notes,
            'aliases': aliases, 'unit_missing': unit_missing, 'unit_source': unit_source}


def alias_total_revenue(fmt, facts, unmapped):
    """营业总收入 printed without any 其中 line is the statement's operating revenue.

    Hikvision-style statements have no 财务公司 interest, fees or premiums under 营业总收入, so no
    "其中：营业收入" row is printed. The same printed cell then serves as ``rev``; no new number is
    created. Refused when an unmapped income-statement row sits directly under the total (an
    unrecognised 其中 line) or when any financial-format income line exists.
    """
    if (fmt == 'bank' and 'nii' in facts and 'opex_total' in facts and 'rev' not in facts
            and all(facts.get('total_rev', {}).get(side) for side in ('current', 'prior'))
            and not any(u['statement']=='is' and u['after']=='total_rev' for u in unmapped)):
        facts['rev'] = dict(facts['total_rev'], alias_of='total_rev')
        return ['rev=total_rev 银行合并营业总收入']
    if (fmt != 'general' or 'rev' in facts or 'total_rev' not in facts
            or any(k in facts for k in ('fin_interest_income', 'fee_income', 'earned_premium'))
            or any(u['statement'] == 'is' and u['after'] == 'total_rev' for u in unmapped)):
        return []
    facts['rev'] = dict(facts['total_rev'], label='营业收入', alias_of='total_rev')
    return ['rev=total_rev 营业总收入未列其中项']


def flipped(result, key):
    return result.get('convention') == 'expenses_negative' and key in EXPENSE_KEYS


def amounts(result, side):
    """Canonical amounts in yuan: expenses positive whatever the report's printing convention."""
    out = {}
    for k, f in result['facts'].items():
        c = f[side]
        if c is not None:
            out[k] = value(c['printed']) * f['scale'] * (-1 if flipped(result, k) else 1)
    return out


def identities(result):
    """Format-aware closure checks on both columns. Returns (passed, failed) lists of messages."""
    ok, bad = [], []
    result['source_anomalies'] = []
    for side in ('current', 'prior'):
        subtotals = []
        v = amounts(result, side)
        ded = lambda k: v[k]  # canonical: expenses already positive
        g = lambda *ks: all(k in v for k in ks)
        tests = []
        if g('assets', 'liabilities', 'equity'):
            tests.append(('资产=负债+权益', v['assets'], v['liabilities'] + v['equity']))
        if g('equity', 'parent_equity', 'nci_equity'):
            tests.append(('权益=归母+少数', v['equity'], v['parent_equity'] + v['nci_equity']))
        if g('pretax', 'operating_profit', 'nonop_income', 'nonop_expense'):
            tests.append(('利润总额=营业利润+营业外收支', v['pretax'], v['operating_profit'] + v['nonop_income'] - ded('nonop_expense')))
        if g('net_profit', 'pretax', 'income_tax'):
            tests.append(('净利润=利润总额-所得税', v['net_profit'], v['pretax'] - ded('income_tax')))
        if g('net_profit', 'parent_net', 'nci'):
            tests.append(('净利润=归母+少数', v['net_profit'], v['parent_net'] + v['nci']))
        if g('net_cash_change', 'cfo', 'cfi', 'cff'):
            tests.append(('现金净增加=经营+投资+筹资+汇率', v['net_cash_change'], v['cfo'] + v['cfi'] + v['cff'] + v.get('cash_fx', D(0))))
        if g('cash_close', 'cash_open', 'net_cash_change'):
            tests.append(('期末现金=期初+净增加', v['cash_close'], v['cash_open'] + v['net_cash_change']))
        if g('cfo', 'op_inflow', 'op_outflow'):
            tests.append(('经营现金=流入-流出', v['cfo'], v['op_inflow'] - (-v['op_outflow'] if v['op_outflow'] < 0 else v['op_outflow'])))
        if result['format']=='futures':
            for name,target,keys,sign in (
                ('净利息','nii',('fin_interest_income','fin_interest_expense'),-1),
                ('期货收入','total_rev',FUTURES_REVENUE,1),
                ('期货支出','opex_total',FUTURES_COST,1),
                ('期货营业利润','operating_profit',('total_rev','opex_total'),-1)):
                if not g(target,*keys):
                    bad.append(f'{side}:{name}缺少双期组成项 '+str(sorted(set((target,*keys))-v.keys())))
                else:
                    tests.append((name,v[target],v[keys[0]]+sign*sum(v[k] for k in keys[1:])))
        if result['format'] == 'general' and g('operating_profit', 'rev'):
            # line items are the evidence; printed subtotals (营业总收入 / 营业总成本) are checked separately
            top = sum((v[k] for k in revenue_parts(v)), D(0))
            cost = sum((v[k] for k in cost_parts(v)), D(0))
            adds = sum((v[k] for k in ('other_income', 'investment_income', 'fx_gain', 'hedge_gain', 'fair_value',
                                         'credit_impairment', 'asset_impairment', 'asset_disposal') if k in v), D(0))
            tests.append(('营业利润=收入类明细-成本费用明细+其他损益项', v['operating_profit'], top - cost + adds))
            if g('total_rev'):
                subtotals.append(('营业总收入=营业收入+金融类收入', v['total_rev'], top))
            if g('total_cost'):
                subtotals.append(('营业总成本=各成本费用项', v['total_cost'], cost))
        elif result['format'] == 'general' and g('operating_profit'):
            # never let the core operating-profit identity pass by silence
            bad.append(f'{side}:营业利润恒等式无法执行 缺营业收入行')
        if result['format'] != 'general' and g('operating_profit', 'rev', 'opex_total'):
            tests.append(('营业利润=营业收入-营业支出', v['operating_profit'], v['rev'] - ded('opex_total')))
        scale = max((f['scale'] for f in result['facts'].values()), default=D(1))
        for name, left, right in subtotals:
            if abs(left - right) > 2 * scale:
                # the report's own printed subtotal disagrees with its line items: a SOURCE finding to disclose,
                # not an extraction error to patch (e.g. 万科 2026H1 prints 营业总成本 equal to 营业成本)
                result['source_anomalies'].append(f'{side}:{name} 原件小计与明细差额 {left - right}')
            else:
                ok.append(f'{side}:{name}')
        for name, left, right in tests:
            if left == right:
                ok.append(f'{side}:{name}')
            elif scale > 1 and abs(left - right) <= 2 * scale:
                # statements printed in 千元/百万元 round each line; a tail within two printed units is the
                # report's own rounding, recorded as such (never absorbed into a line item)
                ok.append(f'{side}:{name} 尾差 {left - right}（四舍五入）')
            else:
                bad.append(f'{side}:{name} 差额 {left - right}')
    return ok, bad


SUMMARY_ROWS = {'is': (('rev', r'^营业收入(?:[（(](?:人民币)?(?:百万元|千元|万元|元)[)）])?$'),
                      ('parent_net', r'^归属于(?:上市公司|母公司|本行|本公司)(?:股东|普通股股东|所有者)的净利润(?:[（(](?:人民币)?(?:百万元|千元|万元|元)[)）])?$')),
                'bs': (('assets', r'^(?:总资产|资产总额|资产总计)(?:[（(](?:人民币)?(?:百万元|千元|万元|元)[)）])?$'),),
                'cf': (('cfo', r'^经营活动产生的现金流量净额(?:[（(](?:人民币)?(?:百万元|千元|万元|元)[)）])?$'),)}


def summary_unit_check(doc, result, rows_on_page, squash, pages=40):
    """Cross-check each statement's unit against the summary table (主要会计数据) of the same PDF.

    A summary row is compared with the statement row of the same metric:
    * printed × summary unit equals printed × statement unit (within the summary's rounding) → confirmed;
    * the same amount appears only under a different power-of-ten unit → conflict (one unit is misread).
    Returns {'confirmed': [...], 'conflicts': [...], 'unproven': [statements]}; a statement whose unit
    was not printed is unproven unless a summary row confirms it.
    """
    facts = result['facts']
    confirmed, conflicts = [], []
    for i in range(min(pages, len(doc))):
        text = squash(doc[i].get_text())
        if not re.search(r'主要(?:会计数据|财务数据|财务指标)', text):
            continue
        declared = {dict(UNITS)[u] for u in re.findall(r'(?:单位|金额单位|货币单位)[：:]?(?:人民币)?(百万元|千元|万元|元)', text)}
        rows = rows_on_page(doc[i])
        for st, specs in SUMMARY_ROWS.items():
            for key, pattern in specs:
                f = facts.get(key)
                if not f or not f.get('current') or f['statement'] != st:
                    continue
                vt, sc = abs(value(f['current']['printed'])), f['scale']
                for r in rows:
                    label = norm(r['label'])
                    if not re.fullmatch(pattern, label):
                        continue
                    cells = [n for n in r['numbers'] if AMOUNT.match(n['printed'].strip())]
                    if not cells:
                        continue
                    vs = abs(value(cells[0]['printed']))
                    inline = re.search(r'(百万元|千元|万元|元)[)）]$', label)
                    units = {dict(UNITS)[inline.group(1)]} if inline else declared
                    if len(units) != 1:
                        continue
                    ss = next(iter(units))
                    record = dict(statement=st, key=key, summary_page=i + 1, statement_page=f['page'],
                                  summary_printed=cells[0]['printed'], summary_unit=str(ss),
                                  statement_printed=f['current']['printed'], statement_unit=str(sc))
                    if abs(vs * ss - vt * sc) <= max(ss, sc) / 2:
                        confirmed.append(record)
                    elif any(abs(vs * ss - vt * sc * k) <= max(ss, sc * k) / 2
                             for k in (D(10) ** e for e in range(-6, 7) if e)):
                        conflicts.append(record)
    proven = {c['statement'] for c in confirmed}
    unproven = [st for st in result.get('unit_missing', []) if st not in proven]
    # a metric confirmed by one summary table is not overturned by a differently rounded second table
    ok = {(c['statement'], c['key']) for c in confirmed}
    conflicts = [c for c in conflicts if (c['statement'], c['key']) not in ok]
    return {'confirmed': confirmed, 'conflicts': conflicts, 'unproven': unproven}


def to_ledger_facts(result, issuer):
    """Ledger facts (fin_intake / source_publication schema) for every mapped key, both columns."""
    out = {}
    fy, cp = issuer['fiscal_period'], issuer['comparative_period']
    end = stock_dates(fy)
    for k, f in result['facts'].items():
        for side, suffix in (('current', ''), ('prior', '_prior')):
            c = f[side]
            if c is None:
                continue
            flow = f['statement'] != 'bs'
            fact = {'yuan': str(value(c['printed']) * f['scale'] * (-1 if flipped(result, k) else 1)), 'label': f['label'] + ('（比较期）' if suffix else ''), 'page': f['page'],
                    'type': 'flow' if flow else 'stock', 'period': (fy if side == 'current' else cp) if flow else end[side],
                    'scope': 'consolidated', 'classification': 'DISCLOSED', 'unit': '元', 'currency': 'CNY',
                    'source_cells': [{'bbox': c['bbox'], 'printed': c['printed'], 'wrapped_number': bool(c.get('wrapped'))}],
                    'source_row_label': f['raw_label'], 'source_column': '本期/期末' if side == 'current' else '上期/期初',
                    'extraction': 'STATEMENT_EXTRACT_CANON_V1'}
            if 'unit_header' in f and f['unit_header']['entity'] and issuer.get('name') and (
                    re.sub(r'\s+', '', issuer['name']) != f['unit_header']['entity']):
                raise ValueError('STATEMENT_HEADER_ENTITY ' + k)
            for field in ('carry_out', 'carry_in', 'unit_header'):
                if field in f:
                    fact[field] = f[field]
            if f.get('note_column'):
                fact['note_column'] = f['note_column']
            if f.get('table'):
                fact.update(table=f['table'], table_title_basis='PRINTED_TITLE')
            if f['scale'] != 1 or flipped(result, k):
                fact['source_cells'][0]['unit_scale'] = str(f['scale'])
            if flipped(result, k):
                fact['source_cells'][0]['sign_flipped'] = True  # printed as a negative expense; canonical expense is positive
            if issuer.get('research_contract'):
                fact.update(reporting_basis='A_SHARE_CONSOLIDATED_STATEMENTS',
                            measure_basis=f['statement'] + ':' + k,
                            source_sha256=issuer['filing_sha256'])
            out[k + suffix] = fact
    return out


def stock_dates(fiscal_period: str):
    y = int(fiscal_period[:4])
    tail = fiscal_period[4:]
    day = {'Q1': '03-31', '3M': '03-31', 'H1': '06-30', '9M': '09-30', 'Q3': '09-30', 'FY': '12-31', 'A': '12-31'}.get(tail, '12-31')
    return {'current': f'{y}-{day}', 'prior': f'{y - 1}-12-31'}
