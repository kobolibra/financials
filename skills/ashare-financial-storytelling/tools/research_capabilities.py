#!/usr/bin/env python3
"""Evidence-first sector, period and visualization capability planner.

This does NOT pronounce a report researched, charts attractive, or a PDF reverified.
It makes the missing adapter/evidence visible before applying the editorial V2 draft.
Each visual is only a CANDIDATE: the source and independent geometry audits still decide.
No issuer-code tables, guessed financial ratios, or artificial chart-family quotas.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal as D, InvalidOperation

from comparison_basis import period_label, require_pair


STOCK_KEYS = frozenset({
    'ar', 'inventory', 'ap', 'contract_assets', 'contract_liabilities',
    'loans', 'deposits', 'insurance_liabilities', 'insurance_contract_liabilities',
    'assets', 'liabilities', 'equity', 'cash', 'cash_equivalents',
})
WORKING_CAPITAL = ('ar', 'inventory', 'ap', 'contract_assets', 'contract_liabilities')
PROFIT_CHAIN = ('rev', 'cogs', 'operating_profit', 'pretax', 'net_profit', 'parent_net')
AUTHORING_ROUTES = {'securities':'FINANCIAL_SCOPE_CANDIDATE', 'trust':'FINANCIAL_SCOPE_CANDIDATE', 'financial_group':'FINANCIAL_SCOPE_CANDIDATE',
                    'futures':'FUTURES_FORMAL_CANDIDATE', 'industrial': 'INDUSTRIAL_V2_AUTHORING_CANDIDATE',
                    'bank': 'BANK_V2_AUTHORING_CANDIDATE'}
SECTOR_TOPICS = {
    'trust': (('PROPRIETARY_AND_ENTRUSTED',('nii','fee_net','fair_value'),'合并损益不等于受托资产收益'),),
    'financial_group': (('CONSOLIDATED_LINES',('rev','total_rev','cfo'),'先核金融收入与合并资金范围'),),
    'futures': (
        ('TRADING_SPREAD', ('other_business_rev','other_business_cost'), '货物收入减成本不能重复叠加其他业务差额'),
        ('PORTFOLIO', ('investment_income','fair_value'), '两项合看仍需逐笔区分基差贸易和其他头寸'),
        ('MARGIN_CASH', ('cfo',), '核客户及交易所保证金和定期存款，禁止推定自由现金'),
    ),
    'industrial': (
        ('BUSINESS_ECONOMICS', ('rev', 'cogs'), 'Product/channel economics: require a proven mutually exclusive partition'),
        ('PROFIT_QUALITY', ('parent_net', 'adjusted_parent'), 'Reconcile exceptional gains, tax and minority interest'),
        ('CASH_CONVERSION', ('net_profit', 'cfo'), 'Use full CFO reconciliation if disclosed; never infer causality from stocks'),
        ('CAPITAL_INTENSITY', ('assets', 'liabilities'), 'Investigate working capital, capex and restricted cash'),
    ),
    'bank': (
        ('NET_INTEREST_ECONOMICS', ('nii',), 'NII is not interest income; NIM needs average earning assets'),
        ('ASSET_QUALITY', ('loans',), 'Nonperforming ratio, provisioning and writeoffs require own disclosures'),
        ('FUNDING_AND_CAPITAL', ('deposits',), 'Deposit structure, LCR and regulatory capital require separate disclosure'),
    ),
    'insurance': (
        ('CAS25_SERVICE_ECONOMICS', ('service_revenue', 'insurance_revenue'), 'Insurance service revenue is NOT management gross premiums'),
        ('CONTRACT_VALUE', ('nbv',), 'NBV/CSM movements require actuarial definitions and reconciliation'),
        ('SOLVENCY', ('insurance_liabilities', 'insurance_contract_liabilities'), 'Regulatory capital must not be inferred from balance-sheet equity'),
    ),
    'securities': (
        ('BUSINESS_MIX', ('fee_net', 'investment_income'), 'Separate brokerage, investment banking, asset management and proprietary activities'),
        ('CAPITAL_RISK', ('trading_assets',), 'Net capital, margin finance and leverage require regulatory disclosures'),
    ),
    'real_estate': (
        ('CONTRACT_DELIVERY', ('contract_liabilities',), 'Contract liabilities are not interchangeable with cash presales'),
        ('DEBT_LIQUIDITY', ('liabilities',), 'Maturity wall, encumbered cash and going concern need note evidence'),
    ),
    'unknown': (
        ('ACCOUNTING_ROUTE', (), 'Identify the actual economic and accounting model before selecting figures'),
    ),
}


STATEMENT_FORMAT_SECTOR = {'futures':'futures', 'bank': 'bank', 'insurance': 'insurance', 'securities': 'securities'}
FINANCIAL_SUBSIDIARY_FACTS = frozenset({
    'nii', 'deposits', 'fin_interest_income', 'fin_interest_expense',
    'insurance_revenue', 'service_revenue', 'earned_premium',
    'brokerage_fee', 'brokerage_payable',
})
# Operating cash rows of a general-format statement: the trading business and the financial-business
# rows that a finance company / insurance subsidiary adds to the same 经营活动 section.
OPERATING_CASH_IN = ('sales_cash', 'tax_refund', 'other_op_in')
OPERATING_CASH_OUT = ('purchase_cash', 'employee_cash', 'tax_paid', 'other_op_out')
FINANCIAL_CASH_IN = (
    'fincf_deposits_in', 'fincf_central_bank_borrow_in', 'fincf_other_fi_borrow_in', 'fincf_loans_decrease_in',
    'fincf_placements_decrease_in', 'premium_cash', 'fincf_reinsurance_in', 'fincf_policyholder_in',
    'fincf_interest_fee_in', 'fincf_borrowed_funds_in', 'fincf_repo_in', 'fincf_brokerage_in')
FINANCIAL_CASH_OUT = (
    'fincf_loans_out', 'fincf_deposits_out', 'fincf_placements_out', 'fincf_other_fi_borrow_out', 'claims_cash',
    'fincf_lent_funds_out', 'fincf_interest_fee_out', 'fee_paid_cash', 'fincf_policy_dividend_out')
ADJUSTED_CFO = 'cfo_ex_fin'


def _scale(fact):
    cells = fact.get('source_cells') or [{}]
    return D(str(cells[0].get('unit_scale', '1')))


def financial_subsidiary_cash(ledger):
    """Separate the finance-company rows printed inside consolidated operating cash flow.

    Every inflow and outflow row of the operating section must be recognised: the printed
    subtotals 经营活动现金流入/流出小计 must equal the sum of the recognised rows, and CFO must equal
    inflow less outflow, in each period used.  Only then is ``CFO - financial inflows + financial
    outflows`` a statement-bound trading-business CFO.  Anything else returns NOT_SEPARABLE.
    """
    facts = ledger.get('facts', {})
    result = {'status': 'NOT_SEPARABLE', 'removed_rows': [], 'periods': {}}
    sides = [''] + (['_prior'] if 'cfo_prior' in facts else [])
    for side in sides:
        try:
            cfo, total_in, total_out = (facts[k + side] for k in ('cfo', 'op_inflow', 'op_outflow'))
            if any(f.get('type') != 'flow' or f.get('scope') != 'consolidated' or f.get('unit') != '元'
                   or f.get('classification') != 'DISCLOSED' or f.get('period') != cfo.get('period')
                   for f in (cfo, total_in, total_out)):
                result['reason'] = 'OPERATING_CASH_SUBTOTALS_NOT_ON_SAME_BASIS' + side
                return result
            rows = {k: facts[k + side] for k in OPERATING_CASH_IN + OPERATING_CASH_OUT + FINANCIAL_CASH_IN
                    + FINANCIAL_CASH_OUT if k + side in facts}
            # The operating section may start on the page before its printed subtotals.
            section = range(min(total_in['page'], total_out['page'], cfo['page']) - 1,
                            max(total_in['page'], total_out['page'], cfo['page']) + 1)
            if any(f.get('type') != 'flow' or f.get('period') != cfo['period'] or f.get('scope') != 'consolidated'
                   or f.get('unit') != '元' or f.get('classification') != 'DISCLOSED' or f.get('page') not in section
                   for f in rows.values()):
                result['reason'] = 'FINANCIAL_CASH_ROW_OUTSIDE_OPERATING_SECTION' + side
                return result
            source=ledger.get('source',{}).get('original_bytes_sha256')
            if not source or any(f.get('source_sha256')!=source or f.get('currency')!='CNY'
                                 for f in (cfo,total_in,total_out,*rows.values())):
                result['reason']='CASH_SOURCE_CONFLICT'
                return result
            amount = {k: D(str(f['yuan'])) for k, f in rows.items()}
            out_sign = -1 if D(str(total_out['yuan'])) < 0 else 1  # some statements print outflows in brackets
            for k in OPERATING_CASH_OUT + FINANCIAL_CASH_OUT:
                if k in amount:
                    amount[k] *= out_sign
            scale = max([_scale(f) for f in (cfo, total_in, total_out, *rows.values())])
            tolerance = 0 if scale == 1 else 2 * scale  # 千元/百万元 statements round each printed row
            inflow = sum((amount[k] for k in OPERATING_CASH_IN + FINANCIAL_CASH_IN if k in amount), D(0))
            outflow = sum((amount[k] for k in OPERATING_CASH_OUT + FINANCIAL_CASH_OUT if k in amount), D(0))
            printed_out = out_sign * D(str(total_out['yuan']))
            closes = [abs(D(str(total_in['yuan'])) - inflow), abs(printed_out - outflow),
                      abs(D(str(cfo['yuan'])) - (D(str(total_in['yuan'])) - printed_out))]
        except (KeyError, InvalidOperation, TypeError):
            result['reason'] = 'OPERATING_CASH_ROWS_MISSING' + side
            return result
        if any(gap > tolerance for gap in closes):
            result['reason'] = 'OPERATING_CASH_ROWS_DO_NOT_CLOSE' + side
            return result
        fin_in = sum((amount[k] for k in FINANCIAL_CASH_IN if k in amount), D(0))
        fin_out = sum((amount[k] for k in FINANCIAL_CASH_OUT if k in amount), D(0))
        removed = [[k, -1] for k in FINANCIAL_CASH_IN if k in amount] + [[k, out_sign] for k in FINANCIAL_CASH_OUT if k in amount]
        result['periods'][cfo['period']] = {
            'cfo_yuan': str(cfo['yuan']), 'financial_inflow_yuan': str(fin_in), 'financial_outflow_yuan': str(fin_out),
            'adjustment_yuan': str(fin_out - fin_in), 'adjusted_cfo_yuan': str(D(str(cfo['yuan'])) - fin_in + fin_out),
            'terms': [['cfo' + side, 1]] + [[k + side, sign] for k, sign in removed],
            'pages': sorted({f['page'] for f in (cfo, total_in, total_out, *rows.values())}),
            'closure_tolerance_yuan': str(tolerance)}
        result['removed_rows'] = sorted(set(result['removed_rows']) | {k for k, _ in removed})
    result['status'] = 'SEPARATED'
    result.pop('reason', None)
    return result


def adopt_financial_subsidiary_cash(ledger):
    """Write the separated trading-business CFO as DERIVED facts with their row derivation."""
    facts = ledger.get('facts', {})
    for key in (ADJUSTED_CFO, ADJUSTED_CFO + '_prior'):
        facts.pop(key, None)
    ledger.pop('financial_subsidiary_cash', None)
    if not (sector_of(ledger) == 'industrial' and financial_subsidiary_present(ledger)):
        return None
    plan = financial_subsidiary_cash(ledger)
    ledger['financial_subsidiary_cash'] = plan
    if plan['status'] != 'SEPARATED':
        return plan
    for side in ('', '_prior'):
        cfo = facts.get('cfo' + side)
        record = cfo and plan['periods'].get(cfo['period'])
        if not record:
            continue
        derived = {k: cfo[k] for k in ('type', 'period', 'scope', 'currency', 'unit', 'reporting_basis',
                                       'source_sha256', 'disclosure_version') if k in cfo}
        if 'measure_basis' in cfo:
            derived['measure_basis'] = 'cf:' + ADJUSTED_CFO
        derived.update(yuan=record['adjusted_cfo_yuan'], page=cfo['page'], classification='DERIVED',
                       label='经营活动现金流量净额（剔除存贷款等金融业务行）' + ('（比较期）' if side else ''),
                       derivation={'operation': 'signed_sum', 'terms': record['terms']},
                       extraction='FINANCIAL_SUBSIDIARY_CASH_SEPARATION_V1')
        facts[ADJUSTED_CFO + side] = derived
    rule = (ledger.get('comparison_basis') or {}).get('cfo')
    if rule and ADJUSTED_CFO + '_prior' in facts:
        if rule.get('status') == 'unchanged':
            ledger['comparison_basis'][ADJUSTED_CFO] = {
                'status': 'unchanged', 'evidence_pages': rule['evidence_pages'], 'derived_from': 'cfo',
                'reason': '由经营活动现金流量净额（比较基础已核验）逐行减去同表同列的金融业务行得出。'}
        else:
            facts.pop(ADJUSTED_CFO + '_prior')  # a restated CFO total does not prove restated component rows
    return plan


def financial_business_sector(ledger):
    """In a general-format statement, the financial sector whose lines make up most of 营业总收入, or None.

    营业总收入 = 营业收入 + 利息(净)收入 + 手续费及佣金(净)收入 + 已赚保费.  When the financial lines
    exceed half of the total, the consolidated business is financial; brokerage client funds point to
    securities, customer deposits to a bank, earned premiums to insurance.
    """
    import statement_extract as se
    facts = ledger.get('facts', {})
    period = ledger.get('issuer', {}).get('fiscal_period')
    keys = [k for k in se.revenue_parts(facts.keys()) if facts[k].get('period') == period]
    if 'rev' not in keys:
        return None
    total = sum((D(str(facts[k]['yuan'])) for k in keys), D(0))
    financial = total - D(str(facts['rev']['yuan']))
    if total <= 0 or financial * 2 <= total:
        return None
    if {'brokerage_payable', 'fincf_brokerage_in'} & facts.keys():
        return 'securities'
    if 'earned_premium' in keys:
        return 'insurance'
    if 'deposits' in facts:
        return 'bank'
    return 'unknown'


def consolidated_finance_evidence(ledger):
    """Research-only. Proof of additive revenue never implies industrial cash coverage."""
    import statement_extract as se
    from fact_fields import source_unit
    facts=ledger['facts']
    source=ledger.get('source',{}).get('original_bytes_sha256')
    def proved(key):
        return bool(source and pair_ok(ledger,key) and all(
            facts[key+s].get('classification')=='DISCLOSED' and facts[key+s].get('source_sha256')==source
            and facts[key+s].get('page') and facts[key+s].get('source_unit') and facts[key+s]['source_unit']==source_unit(facts[key+s])
            for s in ('','_prior')))
    def pair(k):
        return [D(facts[k+s]['yuan']) for s in ('','_prior')]
    def evidence(k):
        now,old=pair(k)
        return dict(key=k,current=str(now),prior=str(old),change=str(now-old),
                    pages=[facts[k+s]['page'] for s in ('','_prior')])
    result=dict(status='UNPROVEN',publication_authorized=False,
                boundary='存贷款是金融业务资金，不能把合并经营净额视为工业回款或可分配现金。')
    parts=se.revenue_parts(facts)
    previous=se.revenue_parts({k[:-6] for k in facts if k.endswith('_prior')})
    if ('rev' in parts and len(parts)>1 and parts==previous and all(proved(k) for k in ['total_rev',*parts])
            and all(sum(pair(k)[i] for k in parts)==total for i,total in enumerate(pair('total_rev')))):
        rev,old=pair('rev')
        total,prior=pair('total_rev')
        result.update(status='CONSOLIDATED_REVENUE_ONLY',components=[evidence(k) for k in parts],
                      total=evidence('total_rev'),opposing_directions=(rev-old)*(total-prior)<0,
                      financial_lines_change=str(total-prior-rev+old),
                      finding=('营业收入与营业总收入方向相反，须区分营业收入单行和已列金融项目。'
                               if (rev-old)*(total-prior)<0 else '按合并列示项目核对营业总收入，不从单行推断整体增速。'))
    lines=('fincf_deposits_in','fincf_deposits_out','fincf_loans_out','fincf_loans_decrease_in')
    result['cash_lines']=[evidence(k) for k in lines if proved(k)]
    result['cash_unpaired']=[k for k in lines if (k in facts or k+'_prior' in facts) and not proved(k)]
    return result


def financial_subsidiary_present(ledger):
    return bool(FINANCIAL_SUBSIDIARY_FACTS & ledger.get('facts', {}).keys())


def financial_subsidiary_separated(ledger):
    """True only when stored adjusted-CFO facts equal an independent recomputation from the rows."""
    plan = financial_subsidiary_cash(ledger)
    facts = ledger.get('facts', {})
    if plan['status'] != 'SEPARATED' or ADJUSTED_CFO not in facts:
        return False
    for side in ('', '_prior'):
        derived = facts.get(ADJUSTED_CFO + side)
        original = facts.get('cfo'+side)
        if not derived or not original or any(derived.get(k)!=original.get(k)
                for k in ('type','period','scope','currency','unit','source_sha256','disclosure_version')):
            return False
        record = plan['periods'].get(derived.get('period'))
        if (not record or derived.get('classification') != 'DERIVED' or derived.get('yuan') != record['adjusted_cfo_yuan']
                or (derived.get('derivation') or {}).get('terms') != record['terms']):
            return False
    return True


def declared_business_model(issuer):
    """Issuer economics exclude statement format; a subsidiary line cannot reclassify a group."""
    hint = ' '.join(str(issuer.get(k) or '').lower()
                    for k in ('industry', 'sector_adapter', 'accounting_route'))
    if any(x in hint for x in ('insurance', 'insur', '寿险', '财险', '保险')):
        return 'insurance'
    if any(x in hint for x in ('real_estate', 'property_developer', '房地产', '地产')):
        return 'real_estate'
    if any(x in hint for x in ('securities', 'security_broker', 'broker_dealer', '证券', '券商')):
        return 'securities'
    if any(x in hint for x in ('commercial_bank', 'banking', 'bank', '银行')):
        return 'bank'
    if issuer.get('accounting_route') == 'industrial_own_cost_income' or any(
            x in hint for x in ('manufacturing', 'industrial', 'appliance', 'hydropower', 'semiconductor')):
        return 'industrial'
    return None


DEVELOPER_INVENTORY = ('开发成本', '开发产品')
DEVELOPER_SALES = re.compile(r'(房地产开发|商品房|签约销售|预售)')


def text_sector_signals(page_texts):
    """Disclosure cues that a general-format issuer may be a property developer.

    ``page_texts`` maps physical page numbers to squashed page text. A developer's
    inventory note lists 开发成本 and 开发产品, and its operating review discusses
    sales of commercial housing on many pages. One property subsidiary in an industrial
    group (an inventory note without a sales narrative) does not trigger it.
    """
    inventory = sorted(n for n, t in page_texts.items()
                       if all(w in t for w in DEVELOPER_INVENTORY)
                       or ('在建开发产品' in t and ('已完工开发产品' in t or '拟开发产品' in t)))
    sales = sorted(n for n, t in page_texts.items() if DEVELOPER_SALES.search(t))
    return {'real_estate': {'inventory_note_pages': inventory[:8], 'sales_pages': sales[:8],
                            'sales_page_count': len(sales)}} if inventory and len(sales) >= 5 else {}


def real_estate_signals(ledger):
    """Return the evidence that a general-format ledger needs a property-developer adapter."""
    issuer, facts = ledger.get('issuer', {}), ledger.get('facts', {})
    found = dict((issuer.get('sector_text_signals') or {}).get('real_estate') or {})

    def amount(key):
        try:
            return D(facts[key]['yuan']) if key in facts else D(0)
        except (InvalidOperation, KeyError, TypeError):
            return D(0)
    assets = amount('assets')
    if assets > 0:
        inventory = amount('inventory') / assets
        presales = (amount('contract_liabilities') + amount('advances')) / assets
        if inventory >= D('0.4') and presales >= D('0.1'):
            found['balance_sheet'] = {'inventory_to_assets': str(inventory.quantize(D('0.001'))),
                                      'presales_to_assets': str(presales.quantize(D('0.001')))}
    return found


SOFTWARE_TEXT = re.compile(r'(软件|SaaS|订阅|云服务|云计算|数字化平台)')
# An operating-data row: a commodity or power volume printed with a physical unit, not a passing word.
RESOURCE_TEXT = re.compile(r'(原煤|商品煤|煤炭|发电量|售电量|上网电量|矿产金|矿产铜|矿产锌|铜精矿|锌精矿|铁矿石|锂精矿|阴极铜)'
                           r'[^。；]{0,24}?\d[\d,.]*(?:万吨|亿吨|吨|亿千瓦时|万千瓦时|千瓦时|盎司|千克|公斤)')


def business_text_signals(page_texts):
    """Business-model cues inside a general-format filing that change the lead question.

    Software/platform: software or subscription language on many pages.  Resources/utilities: at
    least two pages printing a commodity or power volume with its physical unit (万吨, 亿千瓦时 ...).  The cue
    only re-routes questions; it never licenses a volume x price attribution by itself.
    """
    software = sorted(n for n, t in page_texts.items() if len(SOFTWARE_TEXT.findall(t)) >= 3)
    resources = sorted(n for n, t in page_texts.items() if RESOURCE_TEXT.search(t))
    out = {}
    if len(software) >= 5:
        out['software'] = {'pages': software[:8], 'page_count': len(software)}
    if len(resources) >= 2:
        out['resources'] = {'operating_data_pages': resources[:8], 'page_count': len(resources)}
    return out


def business_signals(ledger):
    """Return {'software'|'resources': evidence} for an industrial ledger; empty when no cue holds."""
    issuer, facts = ledger.get('issuer', {}), ledger.get('facts', {})
    text = issuer.get('business_text_signals') or {}
    out = {}

    def amount(key):
        try:
            return D(str(facts[key]['yuan'])) if key in facts else None
        except (InvalidOperation, KeyError, TypeError):
            return None
    rev, rd, cl = amount('rev'), amount('rd_expense'), amount('contract_liabilities')
    if 'software' in text and rev and rev > 0 and rd is not None and rd / rev >= D('0.10'):
        out['software'] = dict(text['software'], rd_to_revenue=str((rd / rev).quantize(D('0.001'))),
                               contract_liabilities_to_revenue=str((cl / rev).quantize(D('0.001'))) if cl is not None else None)
    if 'resources' in text:
        out['resources'] = dict(text['resources'])
    return out


RESEARCH_ROUTES = {'securities': 'SECURITIES_RESEARCH_WORKBOOK_ONLY',
                   'insurance': 'INSURANCE_RESEARCH_WORKBOOK_ONLY',
                   'real_estate': 'REAL_ESTATE_RESEARCH_WORKBOOK_ONLY'}
NOT_DISCLOSED = '未披露（本底稿未取得原件证据，回原件附注核实，不推算）'
# Research framework §B.  ('sum', terms) is an exact signed sum of same-period facts; ('ratio', num, den)
# divides one exact sum by another; ('note', text) names a disclosure the extractor does not read.
RESEARCH_CHECKS = {
    'securities': (
        ('fee_net', '手续费及佣金净收入（合并表合计）', ('sum', (('fee_net', 1),))),
        ('fee_mix', '手续费按经纪、投行、资管分类', ('note', '手续费及佣金净收入附注')),
        ('credit_interest', '利息净收入（含两融利息）', ('sum', (('fin_interest_income', 1), ('fin_interest_expense', -1)))),
        ('proprietary', '投资收益与公允价值变动合计（含联营收益，不等于自营利润）',
         ('sum', (('investment_income', 1), ('fair_value', 1)))),
        ('leverage', '经营杠杆 =（总资产 − 代理买卖证券款）/ 净资产',
         ('ratio', (('assets', 1), ('brokerage_payable', -1)), (('equity', 1),))),
        ('cfo_ex_brokerage', '经营现金剔除代理买卖证券款净流入', ('sum', (('cfo', 1), ('fincf_brokerage_in', -1)))),
        ('net_capital', '净资本与风险覆盖率', ('note', '风险控制指标监管报表')),
    ),
    'insurance': (
        ('service_result', '保险服务收入 − 保险服务费用（未计分出再保险）',
         ('sum', (('insurance_revenue', 1), ('insurance_expense', -1)))),
        ('reinsurance', '分出再保险：分出保费的分摊与摊回保险服务费用', ('sum', (('reinsurance_recovery', 1), ('reinsurance_allocation', -1)))),
        ('investment', '投资收益与公允价值变动合计（未扣承保财务损失）', ('sum', (('investment_income', 1), ('fair_value', 1)))),
        ('csm', '合同服务边际期初→新业务→释放→期末', ('note', '保险合同负债（CSM 变动）附注')),
        ('solvency', '综合/核心偿付能力充足率', ('note', '偿付能力报告摘要')),
        ('premium_guard', '保费收入不等于保险服务收入；NBV/EV 不与报表利润相加', ('note', '管理层口径与报表口径分开标注')),
    ),
    'real_estate': (
        ('gross', '结转收入 − 结转成本（合并，含非开发业务）', ('sum', (('rev', 1), ('cogs', -1)))),
        ('backlog_cover', '合同负债期末 / 本期营业收入（待结转覆盖，非预售现金）',
         ('ratio', (('contract_liabilities', 1),), (('rev', 1),))),
        ('minority_share', '少数股东损益 / 净利润', ('ratio', (('nci', 1),), (('net_profit', 1),))),
        ('debt_vs_cash', '短期借款 + 一年内到期非流动负债 + 长期借款 + 应付债券 − 货币资金',
         ('sum', (('short_debt', 1), ('current_debt', 1), ('long_debt', 1), ('bonds', 1), ('money_funds', -1)))),
        ('inventory_split', '存货：开发成本 / 开发产品 / 跌价准备', ('note', '存货附注')),
        ('debt_maturity', '有息负债到期结构', ('note', '借款与应付债券附注')),
        ('restricted_cash', '受限资金', ('note', '所有权或使用权受限资产附注')),
        ('project_delivery', '按项目结转收入与毛利', ('note', '经营情况讨论与分析')),
    ),
}


def research_route(ledger, sector):
    """Workbook-only research checks and an undisclosed list for a sector without a publication route.

    Every computed check uses consolidated, current-period ``元`` facts with their physical pages;
    a check with a missing input is listed as undisclosed instead of being estimated.
    """
    if sector not in RESEARCH_ROUTES:
        return None
    facts, p = ledger.get('facts', {}), periods(ledger.get('issuer', {}))
    checks, undisclosed = [], []

    def read(key):
        f = facts.get(key)
        if not p or not isinstance(f, dict):
            return None
        kind = f.get('type')
        if (kind not in ('flow', 'stock') or not fact_ok(facts, key, kind, p[kind + '_current'])
                or type(f.get('page')) is not int or f['page'] < 1):
            return None
        return D(str(f['yuan'])), f['page']

    def total(terms):
        cells = [(k, s, read(k)) for k, s in terms]
        if any(c is None for _, _, c in cells):
            return None, [k for k, _, c in cells if c is None]
        return sum((s * c[0] for _, s, c in cells), D(0)), [[k, s, c[1]] for k, s, c in cells]

    for ident, question, rule in RESEARCH_CHECKS[sector]:
        row = {'id': ident, 'question': question}
        if rule[0] == 'note':
            row.update(status='NOT_EXTRACTED', evidence_needed=rule[1], disclosure=NOT_DISCLOSED)
        else:
            num, num_terms = total(rule[1])
            if ident == 'credit_interest' and 'nii' in facts:
                disclosed, evidence = total((('nii', 1),))
                if disclosed is not None and facts['nii'].get('classification') == 'DISCLOSED':
                    if num is not None and num != disclosed:
                        row.update(status='IDENTITY_MISMATCH', disclosure='净利息与收付息未闭合，须回读合并利润表。')
                        checks.append(row)
                        undisclosed.append(question)
                        continue
                    num, num_terms = disclosed, evidence
                    row['question'] = '合并利息净收入（两融利息占比须查附注）'
            den, den_terms = total(rule[2]) if rule[0] == 'ratio' else (D(1), [])
            if num is None or den is None or rule[0] == 'ratio' and den <= 0:
                missing = (num_terms if num is None else []) + (den_terms if den is None else [])
                row.update(status='INPUT_MISSING', missing_fact_keys=missing or ['non_positive_denominator'],
                           disclosure=NOT_DISCLOSED)
            elif rule[0] == 'ratio':
                row.update(status='COMPUTED', value=str((num / den).quantize(D('0.0001'))),
                           numerator_terms=num_terms, denominator_terms=den_terms)
            else:
                row.update(status='COMPUTED', yuan=str(num), terms=num_terms)
        if row['status'] != 'COMPUTED':
            undisclosed.append(question)
        checks.append(row)
    return {'route': RESEARCH_ROUTES[sector], 'publication': 'BLOCKED_RESEARCH_WORKBOOK_ONLY',
            'checks': checks, 'undisclosed': undisclosed,
            'note': '只出研究底稿与未披露清单；不放行正式出版。'}


def sector_of(ledger):
    issuer, facts = ledger.get('issuer', {}), ledger.get('facts', {})
    profile = ledger.get('financial_scope',{}).get('model')
    if profile in ('trust','financial_group','securities'):
        return profile
    # Consolidated three-statement format is stronger evidence than the *presence*
    # of a line from a regulated subsidiary inside an industrial conglomerate.
    actual_format = str(issuer.get('accounting_format') or issuer.get('statement_format') or '').lower()
    if actual_format in STATEMENT_FORMAT_SECTOR:
        return STATEMENT_FORMAT_SECTOR[actual_format]
    business = declared_business_model(issuer)
    if business:
        return business
    if 'rev' in facts and 'cogs' in facts:
        return 'industrial'
    if actual_format == 'general':
        return 'unknown'  # financial-sector notes do not override a general statement
    if {'insurance_revenue', 'service_revenue'} & facts.keys():
        return 'insurance'
    if 'nii' in facts and {'deposits', 'fin_interest_income'} & facts.keys():
        return 'bank'
    if 'brokerage_fee' in facts and 'brokerage_payable' in facts:
        return 'securities'
    return 'unknown'


def periods(issuer):
    current = str(issuer.get('fiscal_period') or '')
    if not re.fullmatch(r'20\d{2}(?:Q1|H1|9M|FY)', current):
        return None
    year, suffix = int(current[:4]), current[4:]
    reported_prior = str(issuer.get('comparative_period') or '')
    flow_prior = f'{year-1}{suffix}'
    if reported_prior and reported_prior != flow_prior:
        return None  # A restatement must retain the correct comparative period identity.
    end = {'Q1': '03-31', 'H1': '06-30', '9M': '09-30', 'FY': '12-31'}[suffix]
    return {'flow_current': current, 'flow_prior': flow_prior,
            'stock_current': f'{year}-{end}', 'stock_prior': f'{year-1}-12-31',
            'flow_comparison': 'SAME_CUMULATIVE_PERIOD_YOY',
            'stock_comparison': 'REPORT_END_VS_PREVIOUS_YEAR_END_NOT_YOY'}


def fact_ok(facts, key, kind, period):
    f = facts.get(key)
    if not isinstance(f, dict):
        return False
    if f.get('type') != kind or f.get('period') != period:
        return False
    if f.get('scope') != 'consolidated' or f.get('currency') != 'CNY' or f.get('unit') != '元':
        return False
    if f.get('classification') not in ('DISCLOSED', 'DERIVED'):
        return False
    if 'yuan' not in f or not f.get('source_cells') and f.get('classification') != 'DERIVED':
        return False
    try:
        return D(str(f['yuan'])).is_finite()
    except (ValueError, ArithmeticError):
        return False


def pair_ok(ledger, key, kind='flow'):
    p = periods(ledger.get('issuer', {}))
    if not p:
        return False
    f = ledger.get('facts', {})
    if not (fact_ok(f, key, kind, p[kind + '_current'])
            and fact_ok(f, key + '_prior', kind, p[kind + '_prior'])):
        return False
    try:
        require_pair(ledger, key, key + '_prior')
    except ValueError:
        return False
    return True


def available(ledger, keys, kind='flow'):
    return [k for k in keys if pair_ok(ledger, k, kind)]


def _candidate(family, question, evidence, reason, eligible):
    return {'family': family, 'question': question, 'evidence': evidence,
            'status': 'ELIGIBLE_PENDING_SOURCE_AND_VISUAL_AUDIT' if eligible else 'OMIT_SOURCE_OR_ADAPTER_LIMITED',
            'rationale': reason}


def partition_evidence(ledger):
    """Eligibility is only a *necessary* condition; actual partition closure is independently audited."""
    sec = sector_of(ledger)
    if sec != 'industrial':
        return False, 'An industrial income Sankey is not a financial-sector or real-estate chart'
    par = ledger.get('income_partition') or {}
    issuer = ledger.get('issuer', {})
    if (par.get('completeness') != 'SOURCE_EXHAUSTIVE_MUTUALLY_EXCLUSIVE'
            or par.get('scope') != 'consolidated' or par.get('period') != issuer.get('fiscal_period')):
        return False, 'No declared exhaustive, same-period consolidated revenue/cost partition'
    segs = ledger.get('segments') or []
    facts = ledger.get('facts', {})
    if len(segs) < 2 or not pair_ok(ledger, 'rev') or not pair_ok(ledger, 'cogs'):
        return False, 'Missing separate segment rows or paired parent statement amounts'
    try:
        sum_rev = D(0)
        sum_cost = D(0)
        for s in segs:
            if s.get('dimension') != par.get('axis'):
                return False, 'Segment dimensions overlap or do not match declared axis'
            r, c = s.get('rev'), s.get('cost')
            if not r or not c or not fact_ok(facts, r, 'flow', issuer['fiscal_period']) or not fact_ok(facts, c, 'flow', issuer['fiscal_period']):
                return False, 'One or more segment revenue/cost source cells are unproven'
            value_r, value_c = D(facts[r]['yuan']), D(facts[c]['yuan'])
            if value_r < 0 or value_c < 0 or value_c > value_r:
                return False, 'A negative amount or segment gross loss needs signed treatment'
            sum_rev += value_r
            sum_cost += value_c
        if sum_rev != D(facts['rev']['yuan']) or sum_cost != D(facts['cogs']['yuan']):
            return False, 'Segment rows do not close to original statement revenue and cost'
    except (KeyError, ValueError, ArithmeticError):
        return False, 'Segment source values could not be reproduced'
    return True, 'Source-declared partition numerically closes; still requires the independent SVG audit'


def assess(ledger):
    """Compile cross-sector research questions, lawful exhibit candidates, and hard publication limits.

    Machine evidence merely licenses an editor to investigate. It does not generate a thesis or
    certify independent analysis, aesthetics, deployment or complete disclosures.
    """
    issuer, facts = ledger.get('issuer', {}), ledger.get('facts', {})
    sector, p = sector_of(ledger), periods(issuer)
    source = ledger.get('source', {})
    source_sha = source.get('original_bytes_sha256') or ''
    source_metadata = bool(re.fullmatch('[0-9a-f]{64}', str(source_sha)))
    needs = []
    if not p:
        needs.append('MISSING_OR_INCOHERENT_FISCAL_AND_COMPARATIVE_PERIOD')
    if not source_metadata:
        needs.append('SOURCE_PDF_SHA256_NOT_RECORDED')
    if sector not in AUTHORING_ROUTES or sector in ('bank','securities') and not issuer.get('offline_candidate'):
        needs.append('SECTOR_SPECIFIC_EDITORIAL_ADAPTER_NOT_PROVEN')
    fmt = str(issuer.get('accounting_format') or issuer.get('statement_format') or '').lower()
    business_model = declared_business_model(issuer)
    if fmt and fmt not in ('general', *STATEMENT_FORMAT_SECTOR):
        needs.append('UNRECOGNIZED_SOURCE_STATEMENT_FORMAT')
    if (fmt in STATEMENT_FORMAT_SECTOR and business_model
            and business_model != STATEMENT_FORMAT_SECTOR[fmt]):
        needs.append('ISSUER_MODEL_CONFLICTS_WITH_ORIGINAL_STATEMENT_FORMAT')
    if fmt == 'general' and business_model in ('bank', 'insurance', 'securities'):
        needs.append('FINANCIAL_ISSUER_WITH_GENERAL_STATEMENT_FORMAT_NEEDS_REVIEW')
    if sector == 'industrial' and business_model is None and real_estate_signals(ledger):
        # Never author a developer as a manufacturer because its income statement has 营业成本.
        needs.append('REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION')
    financial_core = (sector == 'industrial' or (fmt == 'general' and sector == 'unknown')) and financial_business_sector(ledger)
    if financial_core:
        # 营业总收入 mostly from 利息/手续费/保费 lines: the financial business is the issuer, not a subsidiary
        needs.append('FINANCIAL_BUSINESS_DOMINATES_GENERAL_FORMAT')
    mixed_subsidiary = sector == 'industrial' and financial_subsidiary_present(ledger)
    # A finance company is acceptable once its operating-cash rows are proven separable and removed.
    if mixed_subsidiary and not financial_subsidiary_separated(ledger):
        needs.append('INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED')
    required = [k for k in PROFIT_CHAIN if pair_ok(ledger, k)]
    chain = sector == 'industrial' and len(required) == len(PROFIT_CHAIN)
    if sector == 'industrial' and not chain and not issuer.get('offline_candidate'):
        needs.append('INDUSTRIAL_PROFIT_CHAIN_NOT_VERIFIED')
    if sector == 'industrial' and not all(pair_ok(ledger, k) for k in ('rev', 'parent_net', 'cfo')):
        needs.append('MINIMUM_CONSOLIDATED_FLOW_PAIRS_NOT_VERIFIED')
    if sector in ('trust','financial_group','securities'):
        from financial_scope import components
        if sector=='securities' and (fmt!='securities' or ledger.get('financial_scope',{}).get('model')!='securities'):
            needs.append('SECURITIES_CONSOLIDATED_REPLAY_REQUIRED')
        elif not issuer.get('offline_candidate') or issuer.get('research_contract')!='SOURCE_BOUND_V1':
            needs.append('FINANCIAL_SCOPE_REQUIRES_REPLAY')
        if not needs:
            try:
                components(ledger)
            except ValueError as error:
                needs.append(str(error))
    if sector=='futures':
        from futures_candidate import QUESTIONS
        from statement_extract import FUTURES_REVENUE,FUTURES_COST
        futures_keys=set(FUTURES_REVENUE+FUTURES_COST)|{k for _,keys in QUESTIONS for k in keys}
        if (not issuer.get('offline_candidate') or fmt!='futures' or issuer.get('research_contract')!='SOURCE_BOUND_V1'
                or not all(pair_ok(ledger,k) for k in futures_keys)):
            needs.append('FUTURES_CORE_PAIRS_UNPROVEN')
    bank = sector == 'bank'
    bank_pairs = available(ledger, ('nii', 'rev', 'parent_net', 'fee_net',
                                   'credit_impairment', 'admin_fin', 'fin_interest_income', 'fin_interest_expense'))
    bank_stocks = available(ledger, ('loans', 'deposits', 'assets', 'equity'), 'stock') if bank else []
    if bank and (fmt != 'bank' or not {'nii', 'rev', 'parent_net'} <= set(bank_pairs)):
        needs.append('BANK_CONSOLIDATED_FORMAT_OR_CORE_PAIRS_NOT_VERIFIED')
    bus, bus_reason = partition_evidence(ledger)
    growth_keys = available(ledger, ('rev', 'cogs', 'operating_profit', 'parent_net'))
    money = all(pair_ok(ledger, k) for k in ('rev', 'parent_net'))
    margin = all(pair_ok(ledger, k) for k in ('rev', 'cogs')) and (
        D(facts['rev']['yuan']) > 0 and D(facts['rev_prior']['yuan']) > 0
        and D(facts['rev']['yuan']) >= D(facts['cogs']['yuan'])
        and D(facts['rev_prior']['yuan']) >= D(facts['cogs_prior']['yuan']))
    wc = available(ledger, WORKING_CAPITAL, 'stock') if sector == 'industrial' else []
    quarter_keys = [key for key in ('q1_rev', 'q2_rev', 'q3_rev', 'q4_rev') if (
        fact_ok(facts, key, 'flow', f"{str(issuer.get('fiscal_period', ''))[:4]}Q{key[1]}")
        and fact_ok(facts, key + '_prior', 'flow',
                    f"{int(str(issuer.get('fiscal_period', '2000'))[:4]) - 1}Q{key[1]}"))] if p else []
    # Single Q3 data plus 9M cumulative income is NOT a three-quarter trend.
    visuals = [
        _candidate('kpi_board', '这一期可比较的核心指标是什么？',
                   [k for k in ('rev', 'parent_net') if pair_ok(ledger, k)],
                   'Both flow years and balance dates must be explicit', sector == 'industrial' and money),
        _candidate('income_flow_v3', '法定收入如何逐层形成归母利润？', required,
                   'All six consolidated source lines required; V3 can still refuse negative layouts', chain),
        _candidate('income', '哪些互斥业务真实留下毛利？',
                   [s.get('rev') for s in ledger.get('segments', []) if s.get('rev')] if bus else [],
                   bus_reason, bus),
        _candidate('growth_bars', '在同一累计期间，哪些损益项目增速分化？', growth_keys,
                   'Require comparable positive reference-year flow values; this does not imply a quarterly trend',
                   sector == 'industrial' and len(growth_keys) >= 2
                   and sum(D(facts[k + '_prior']['yuan']) > 0 for k in growth_keys) >= 2),
        _candidate('ratio_dumbbell', '利润率和费用率如何变化？', ['rev', 'cogs'] if margin else [],
                   'Negative ratios must fall back to signed bridges, not positive-only dumbbells',
                   sector == 'industrial' and margin),
        _candidate('stock_delta', '资产和负债余额相对年初怎样变化？', wc,
                   'Balance changes are snapshots, not CFO components or Y/Y flow growth',
                   sector == 'industrial' and len(wc) >= 2),
        _candidate('period_columns', '单季走势是在加速还是放缓？', quarter_keys,
                   'At least three distinct, independently sourced single quarters are needed',
                   sector == 'industrial' and len(quarter_keys) >= 3),
    ]
    if sector in ('trust','financial_group','securities'):
        visuals=[_candidate('signed_bridge','哪些合并项目方向相反？',sorted(required),'只核对双期可比的合并项目',not needs)]
    if sector=='securities' and not needs:
        visuals=[_candidate('comparison','哪类服务带动净手续费变化？',
                 ['fee_net','brokerage_fee','underwriting_fee','asset_management_fee'],
                 '合并利润表手续费子项仅用于下钻',True),
                 _candidate('signed_bridge','估值和收费怎样影响收入？',
                 ['total_rev','fee_net','investment_income','fair_value'],'总额逐期按原表闭合',True)]
    if sector=='futures':
        visuals=[_candidate('comparison','总收入与总支出如何改变营业利润？',sorted(futures_keys),
                            '同一合并范围按两期原列比较',not needs),
                 _candidate('signed_bridge','各项净贡献怎样形成营业利润变化？',sorted(futures_keys),
                            '费用按印刷符号扣减，两期分别闭合',not needs)]
    if bank and issuer.get('offline_candidate'):
        visuals = [
            _candidate('comparison', '净利息、非息及信用成本如何分化？', bank_pairs + bank_stocks,
                       'Comparable income periods and separately dated balance snapshots', bool(bank_pairs)),
            _candidate('signed_bridge', '利息收入和支出如何形成净利息收入？', bank_pairs,
                       'Source-closed signed bridge with no duplicate interest expense',
                       {'nii', 'fin_interest_income', 'fin_interest_expense'} <= set(bank_pairs)),
        ]
    source_conflict = any(n in needs for n in (
        'INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED',
        'REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION',
        'ISSUER_MODEL_CONFLICTS_WITH_ORIGINAL_STATEMENT_FORMAT',
        'FINANCIAL_ISSUER_WITH_GENERAL_STATEMENT_FORMAT_NEEDS_REVIEW',
        'UNRECOGNIZED_SOURCE_STATEMENT_FORMAT'))
    if source_conflict:
        for visual in visuals:
            if visual['status'] == 'ELIGIBLE_PENDING_SOURCE_AND_VISUAL_AUDIT':
                visual['status'] = 'OMIT_SOURCE_OR_ADAPTER_LIMITED'
                visual['rationale'] += '; consolidated financial business-model scope unresolved'
    questions = []
    for name, alternatives, warning in SECTOR_TOPICS[sector]:
        matched = [key for key in alternatives if key in facts]
        # Topic facts are cues for human review, not affirmative proof of the narrative.
        questions.append({'id': name, 'status': 'REQUIRES_ANALYST_REVIEW',
                          'available_fact_keys': matched, 'unavailable_fact_keys': [key for key in alternatives if key not in facts],
                          'source_caveat': warning})
    plan = {'schema': 'financials.research_capabilities.v1',
            'issuer': issuer.get('code'), 'fiscal_period': issuer.get('fiscal_period'),
            'fiscal_period_label': period_label(issuer.get('fiscal_period') or ''),
            'sector_route': sector, 'period_basis': p,
            'source_pdf_sha256': source_sha or None,
            'source_gate': 'HASH_RECORDED_BYTES_NOT_REVERIFIED' if source_metadata else 'MISSING_SHA',
            'publication_route': AUTHORING_ROUTES[sector] if sector in AUTHORING_ROUTES and not needs
                                 else 'SECTOR_ADAPTER_OR_EVIDENCE_REQUIRED',
            'blockers': needs, 'visual_candidates': visuals,
            'research_questions': questions,
            'independent_financial_and_visual_review': 'NOT_CHECKED',
            'complete_footnote_materiality_review': 'NOT_CHECKED',
            'production_source_byte_and_browser_acceptance': 'NOT_CHECKED'}
    plan['automatic_delivery'] = automatic_delivery(plan, issuer)
    if bank and fmt == 'bank' and not needs and issuer.get('research_contract') == 'SOURCE_BOUND_V1':
        plan['automatic_delivery'] = dict(status='FORMAL_ONLY', formal_candidate='BANK_SOURCE_REPLAY_REQUIRED',
                                          reason='BANK_REQUIRES_FORMAL_SOURCE_AND_BROWSER_AUDIT')
    if sector in ('trust','financial_group','securities') and not needs:
        plan['automatic_delivery']=dict(status='FORMAL_ONLY',formal_candidate='FINANCIAL_SCOPE_REPLAY_REQUIRED')
    if sector=='futures' and not needs:
        plan['automatic_delivery']=dict(status='FORMAL_ONLY',formal_candidate='FUTURES_SOURCE_REPLAY_REQUIRED')
    if mixed_subsidiary:
        plan['financial_subsidiary_adjustment'] = financial_subsidiary_cash(ledger)
    research_sector = ('real_estate' if 'REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION' in needs
                       else financial_core or sector)
    route = research_route(ledger, research_sector)
    if route and sector=='securities' and not needs:
        route.update(route='SECURITIES_SOURCE_BOUND', publication='PENDING_REVIEW',
                     note='合并手续费按原表列示，监管数据按母公司口径另核。')
        for check in route['checks']:
            if check['id'] in ('net_capital','fee_mix'):
                check['disclosure']=('母公司净资本与风险指标，物理页 '+str(ledger['financial_scope']['risk']['header']['page'])
                                     if check['id']=='net_capital' else
                                     '合并经纪、投行及资管手续费分项，物理页 '+str(facts['fee_net']['page']))
                check.update(status='SOURCE_BOUND', evidence_needed=None,
                             evidence='financial_scope' if check['id']=='net_capital' else 'consolidated_fee_rows')
        route['undisclosed']=[c['question'] for c in route['checks'] if c['status'] not in ('SOURCE_BOUND','COMPUTED')]
    if route:
        plan['research_route'] = route
    signals = business_signals(ledger) if sector == 'industrial' else {}
    if signals:
        plan['business_signals'] = signals
    return plan


# The single-PDF delivery (tools/delivery.py) builds its article only from the general-format
# industrial chain.  A bank's V2 route is a manually authored candidate (v2_builder + shared
# publisher); the automatic path does not claim it.
AUTOMATIC_DELIVERY_SECTORS = ('industrial',)


def automatic_delivery(plan, issuer):
    fmt = str(issuer.get('statement_format') or '').lower()
    if plan['sector_route'] not in AUTOMATIC_DELIVERY_SECTORS or fmt != 'general':
        return {'status': 'NOT_SUPPORTED', 'reason': 'AUTOMATIC_DELIVERY_SECTOR_NOT_SUPPORTED',
                'sector_route': plan['sector_route'], 'statement_format': fmt or None,
                'note': '本行业只支持人工撰稿候选或研究底稿；单 PDF 自动出版不覆盖。'}
    if plan['publication_route'] not in AUTHORING_ROUTES.values():
        return {'status': 'BLOCKED', 'reason': 'PUBLICATION_ROUTE_BLOCKED', 'blockers': plan['blockers']}
    return {'status': 'SUPPORTED'}


def require_editorial_v2(ledger):
    """Fail closed before writing EDITORIAL_V2 for an unsupported sector or invalid source basis."""
    import fact_fields
    try:
        fact_fields.require(ledger)
    except ValueError as error:
        raise SystemExit('V2_LEDGER_FACT_FIELDS_INCOMPLETE ' + str(error)) from error
    plan = assess(ledger)
    if plan['publication_route'] not in AUTHORING_ROUTES.values():
        raise SystemExit('V2_SECTOR_OR_SOURCE_CAPABILITY_NOT_READY ' + json.dumps(
            {'route': plan['sector_route'], 'blockers': plan['blockers']}, ensure_ascii=False))
    return plan
