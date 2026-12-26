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

from comparison_basis import require_pair


STOCK_KEYS = frozenset({
    'ar', 'inventory', 'ap', 'contract_assets', 'contract_liabilities',
    'loans', 'deposits', 'insurance_liabilities', 'insurance_contract_liabilities',
    'assets', 'liabilities', 'equity', 'cash', 'cash_equivalents',
})
WORKING_CAPITAL = ('ar', 'inventory', 'ap', 'contract_assets', 'contract_liabilities')
PROFIT_CHAIN = ('rev', 'cogs', 'operating_profit', 'pretax', 'net_profit', 'parent_net')
AUTHORING_ROUTES = {'industrial': 'INDUSTRIAL_V2_AUTHORING_CANDIDATE',
                    'bank': 'BANK_V2_AUTHORING_CANDIDATE'}
SECTOR_TOPICS = {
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


STATEMENT_FORMAT_SECTOR = {'bank': 'bank', 'insurance': 'insurance', 'securities': 'securities'}
FINANCIAL_SUBSIDIARY_FACTS = frozenset({
    'nii', 'deposits', 'fin_interest_income', 'fin_interest_expense',
    'insurance_revenue', 'service_revenue', 'earned_premium',
    'brokerage_fee', 'brokerage_payable',
})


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


def sector_of(ledger):
    issuer, facts = ledger.get('issuer', {}), ledger.get('facts', {})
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
    if sector not in AUTHORING_ROUTES or sector == 'bank' and not issuer.get('offline_candidate'):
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
    mixed_subsidiary = sector == 'industrial' and bool(
        FINANCIAL_SUBSIDIARY_FACTS & facts.keys())
    if mixed_subsidiary:
        needs.append('INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED')
    required = [k for k in PROFIT_CHAIN if pair_ok(ledger, k)]
    chain = sector == 'industrial' and len(required) == len(PROFIT_CHAIN)
    if sector == 'industrial' and not chain and not issuer.get('offline_candidate'):
        needs.append('INDUSTRIAL_PROFIT_CHAIN_NOT_VERIFIED')
    if sector == 'industrial' and not all(pair_ok(ledger, k) for k in ('rev', 'parent_net', 'cfo')):
        needs.append('MINIMUM_CONSOLIDATED_FLOW_PAIRS_NOT_VERIFIED')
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
    return {'schema': 'financials.research_capabilities.v1',
            'issuer': issuer.get('code'), 'fiscal_period': issuer.get('fiscal_period'),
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


def require_editorial_v2(ledger):
    """Fail closed before writing EDITORIAL_V2 for an unsupported sector or invalid source basis."""
    plan = assess(ledger)
    if plan['publication_route'] not in AUTHORING_ROUTES.values():
        raise SystemExit('V2_SECTOR_OR_SOURCE_CAPABILITY_NOT_READY ' + json.dumps(
            {'route': plan['sector_route'], 'blockers': plan['blockers']}, ensure_ascii=False))
    return plan
