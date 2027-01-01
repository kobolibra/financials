#!/usr/bin/env python3
"""Exact, issuer-independent analysis workbook for a new A-share filing.

Why this exists: the intake pipeline proves *numbers* and lawful *figure shapes*, but until
now every quantitative judgement that decides a story (which line moved parent profit most,
whether margin or scale drove gross profit, whether cash kept up with profit, which balance
absorbed money) was recomputed by hand by each author. Depth therefore varied from report to
report. The workbook computes those analyses once, from the current source ledger, with exact
Decimal arithmetic, and ranks the tensions that most deserve a research question.

It never writes a conclusion. Every tension is a lead (``REQUIRES_ANALYST_REVIEW``) with its
materiality, the competing explanations an analyst must separate, the evidence to read and a
research-evidence ``calculations`` block that ``research_evidence.py`` re-verifies. Accounting
attributions are not price/volume/mix causation, and stock changes are never called Y/Y.

Usage (single-PDF dossier):
    FINANCIALS_DOSSIER_ROOT=work/dossiers python analysis_workbook.py --code C --period P [--write]
"""
from __future__ import annotations

import argparse
import json
from decimal import Decimal as D, InvalidOperation
from pathlib import Path

import research_capabilities as rc

SCHEMA = 'financials.analysis_workbook.v1'
VERSION = 2
ZERO = D(0)
YI = D(100000000)

# (key, label, sign in parent profit) — expenses reduce profit; gains/losses are printed signed.
PROFIT_LINES = (
    ('rev', '营业收入', 1), ('fin_interest_income', '金融类利息收入', 1), ('fee_income', '手续费及佣金收入', 1),
    ('cogs', '营业成本', -1), ('tax_surcharge', '税金及附加', -1), ('selling', '销售费用', -1),
    ('admin', '管理费用', -1), ('rd_expense', '研发费用', -1), ('finance', '财务费用', -1),
    ('fin_interest_expense', '金融类利息支出', -1), ('fee_expense', '手续费及佣金支出', -1),
    ('other_income', '其他收益', 1), ('investment_income', '投资收益', 1), ('fx_gain', '汇兑收益', 1),
    ('hedge_gain', '净敞口套期收益', 1), ('fair_value', '公允价值变动收益', 1),
    ('credit_impairment', '信用减值损失', 1), ('asset_impairment', '资产减值损失', 1),
    ('asset_disposal', '资产处置收益', 1), ('nonop_income', '营业外收入', 1), ('nonop_expense', '营业外支出', -1),
    ('income_tax', '所得税费用', -1), ('nci', '少数股东损益', -1),
)
# Bank statements differ in how they sign 信用减值损失 inside 营业支出; the printed 营业支出合计 is the
# closed subtotal, so the bridge uses it and lists components only as a breakdown.
BANK_LINES = (
    ('rev', '营业收入', 1), ('opex_total', '营业支出合计', -1), ('nonop_income', '营业外收入', 1),
    ('nonop_expense', '营业外支出', -1), ('income_tax', '所得税费用', -1), ('nci', '少数股东损益', -1),
)
EXPENSE_RATIOS = (('selling', '销售费用率'), ('admin', '管理费用率'), ('rd_expense', '研发费用率'), ('finance', '财务费用率'))
OPERATING_ASSETS = (('ar', '应收账款'), ('notes_receivable', '应收票据'), ('receivable_financing', '应收款项融资'),
                    ('inventory', '存货'), ('contract_assets', '合同资产'), ('prepayments', '预付款项'))
OPERATING_LIABILITIES = (('ap', '应付账款'), ('notes_payable', '应付票据'), ('contract_liabilities', '合同负债'),
                         ('advances', '预收款项'))
DEBT = (('short_debt', '短期借款'), ('current_debt', '一年内到期的非流动负债'), ('long_debt', '长期借款'),
        ('bonds', '应付债券'), ('lease', '租赁负债'))
# Topic -> editorial-opportunities signal names, so each lead points at original pages to read.
TOPIC_SIGNALS = {
    'profit': ('business_economics', 'earnings_quality'), 'margin': ('business_economics',),
    'cash': ('cash_conversion',), 'capital': ('capital_constraints', 'cash_conversion'),
    'quality': ('earnings_quality',), 'balance': ('capital_constraints',), 'segment': ('business_economics',),
    'basis': ('comparison_basis',), 'bank': ('bank_economics',),
}


def bank_loss_sign(facts, key):
    """Multiplier for the effect on profit, based on expense presentation."""
    total = facts.get('opex_total_prior' if key.endswith('_prior') else 'opex_total', {})
    if not total or total.get('source_cells',[{}])[0].get('sign_flipped'):
        return 1
    return 1 if '利得' in facts.get(key,{}).get('source_row_label','') else -1


class Book:
    """Typed, exact access to the consolidated two-period ledger facts."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.facts = ledger.get('facts', {})
        self.basis = rc.periods(ledger.get('issuer', {}))

    def _ok(self, key, kind, period):
        f = self.facts.get(key)
        if not isinstance(f, dict) or f.get('type') != kind or f.get('period') != period:
            return None
        if f.get('scope') != 'consolidated' or f.get('unit') != '元' or f.get('currency') != 'CNY':
            return None
        if f.get('classification') not in ('DISCLOSED', 'DERIVED'):
            return None
        try:
            v = D(str(f['yuan']))
        except (InvalidOperation, KeyError):
            return None
        return v if v.is_finite() else None

    def flow(self, key, prior=False):
        if not self.basis:
            return None
        if prior and not rc.pair_ok(self.ledger, key, 'flow'):
            return None
        return self._ok(key + ('_prior' if prior else ''), 'flow',
                        self.basis['flow_prior' if prior else 'flow_current'])

    def stock(self, key, prior=False):
        if not self.basis:
            return None
        if prior and not rc.pair_ok(self.ledger, key, 'stock'):
            return None
        return self._ok(key + ('_prior' if prior else ''), 'stock',
                        self.basis['stock_prior' if prior else 'stock_current'])

    def pair(self, key, kind='flow'):
        get = self.flow if kind == 'flow' else self.stock
        cur, pri = get(key), get(key, True)
        return (cur, pri) if cur is not None and pri is not None else None

    def page(self, key):
        f = self.facts.get(key)
        return f.get('page') if isinstance(f, dict) else None

    def label(self, key, fallback):
        f = self.facts.get(key)
        text = str(f.get('label') or '') if isinstance(f, dict) else ''
        return text.replace('（比较期）', '') or fallback


def yi(v):
    return None if v is None else str((v / YI).quantize(D('0.01')))


def pct(num, den):
    if num is None or den is None or den == 0:
        return None
    return str((num / den * 100).quantize(D('0.01')))


def growth(cur, pri):
    """Conventional growth only for a positive base and a non-negative current value.

    Zero or negative bases are not rates (FIN rule); a positive base turning negative is
    described as a sign change (``sign_change``), never as a −290% "growth rate".
    """
    if cur is None or pri is None or pri <= 0 or cur < 0:
        return None
    return str(((cur - pri) / pri * 100).quantize(D('0.01')))


def sign_change(cur, pri):
    if cur is None or pri is None:
        return None
    if pri > 0 > cur:
        return '由正转负'
    if pri < 0 < cur:
        return '由负转正'
    if pri < 0 and cur < 0:
        return '持续为负'
    if pri == 0 or cur == 0:
        return '基数或本期为零'
    return None


def yoy_calc(ident, keys_coeffs, book):
    """A research_evidence FLOW_YOY_DELTA block: same accounting fact, opposite signs per period."""
    terms, total = [], ZERO
    for key, coeff in keys_coeffs:
        pair = book.pair(key)
        if pair is None:
            return None
        c = D(coeff)
        terms += [[key, str(c)], [key + '_prior', str(-c)]]
        total += c * (pair[0] - pair[1])
    return {'id': ident, 'type': 'FLOW_YOY_DELTA', 'terms': terms, 'expected_yuan': str(total)}


def bank_credit_calc(book, include_interest=False):
    terms = []
    for suffix, direction in (('', 1), ('_prior', -1)):
        key = 'credit_impairment' + suffix
        terms.append([key, direction * bank_loss_sign(book.facts, key)])
        if include_interest:
            terms.append(['nii'+suffix, direction])
    total = sum(D(book.facts[k]['yuan'])*sign for k,sign in terms)
    return dict(id='after_credit' if include_interest else 'credit-impairment-yoy',
                type='FLOW_YOY_DELTA', terms=terms, expected_yuan=str(total))


def stock_calc(ident, keys_coeffs, book):
    terms, total = [], ZERO
    for key, coeff in keys_coeffs:
        pair = book.pair(key, 'stock')
        if pair is None:
            return None
        c = D(coeff)
        terms += [[key, str(c)], [key + '_prior', str(-c)]]
        total += c * (pair[0] - pair[1])
    return {'id': ident, 'type': 'STOCK_SINCE_YEAR_START', 'terms': terms, 'expected_yuan': str(total)}


def level_calc(ident, keys_coeffs, book, stock=False):
    get = book.stock if stock else book.flow
    terms, total = [], ZERO
    for key, coeff in keys_coeffs:
        v = get(key)
        if v is None:
            return None
        terms.append([key, str(D(coeff))])
        total += D(coeff) * v
    return {'id': ident, 'type': 'CURRENT_STOCK_LEVEL' if stock else 'CURRENT_FLOW_LEVEL',
            'terms': terms, 'expected_yuan': str(total)}


def calc_keys(calcs):
    return sorted({t[0] for c in calcs if c for t in c['terms']})


# ------------------------------------------------------------------ analyses
def headline(book, sector):
    keys = (('rev', '营业收入'), ('operating_profit', '营业利润'), ('net_profit', '净利润'),
            ('parent_net', '归母净利润'), ('adjusted_parent', '扣非归母净利润'), ('cfo', '经营活动现金流量净额'),
            ('cash_capex', '购建长期资产支付的现金'))
    if sector == 'bank':
        keys = (('rev', '营业收入'), ('nii', '净利息收入'), ('fee_net', '手续费及佣金净收入'),
                ('operating_profit', '营业利润'), ('parent_net', '归母净利润'), ('credit_impairment', '信用减值损失'))
    if sector not in ('industrial', 'bank'):
        keys = {
            'insurance': (('insurance_revenue', '保险服务收入'), ('insurance_expense', '保险服务费用'),
                          ('reinsurance_recovery', '摊回保险服务费用'), ('parent_net', '归母净利润')),
            'securities': (('fee_net', '手续费及佣金净收入'), ('investment_income', '投资收益'),
                           ('fair_value', '公允价值变动损益'), ('parent_net', '归母净利润')),
            'real_estate': (('rev', '营业收入'), ('cogs', '营业成本'), ('parent_net', '归母净利润')),
        }.get(sector, ())
    rows = []
    for key, label in keys:
        cur, pri = book.flow(key), book.flow(key, True)
        if cur is None:
            continue
        if sector=='bank' and key=='credit_impairment':
            label = '信用减值损益'
            cur *= bank_loss_sign(book.facts, key)
            if pri is not None:
                pri *= bank_loss_sign(book.facts, key+'_prior')
        rows.append({'key': key, 'label': label, 'current_yi': yi(cur), 'prior_yi': yi(pri),
                     'delta_yi': yi(cur - pri) if pri is not None else None, 'growth_pct': growth(cur, pri),
                     'sign_change': sign_change(cur, pri), 'page': book.page(key)})
    gp = gross_profit(book) if sector == 'industrial' else None
    if gp:
        rows.insert(1, {'key': 'gross_profit', 'label': '毛利（营业收入−营业成本）', 'current_yi': gp['current_yi'],
                        'prior_yi': gp['prior_yi'], 'delta_yi': gp['delta_yi'], 'growth_pct': gp['growth_pct'],
                        'margin_pct': gp['margin_pct'], 'margin_change_pp': gp['margin_change_pp']})
    return rows


def profit_checks(book, sector):
    """Restart each link at its disclosed subtotal so errors cannot cancel."""
    lines = BANK_LINES if sector == 'bank' else PROFIT_LINES
    checks = {}
    for endpoint, terms in (
            ('operating_profit', [(k, sign) for k, _, sign in lines
                                  if k not in ('nonop_income', 'nonop_expense', 'income_tax', 'nci')]),
            ('pretax', [('operating_profit', 1), ('nonop_income', 1), ('nonop_expense', -1)]),
            ('net_profit', [('pretax', 1), ('income_tax', -1)]),
            ('parent_net', [('net_profit', 1), ('nci', -1)])):
        for prior in (False, True):
            suffix = '_prior' if prior else ''
            target = book.flow(endpoint, prior)
            required = [(k, sign) for k, sign in terms
                        if k in book.facts or k + '_prior' in book.facts]
            if (target is None or terms[0] not in required or
                    any(book.flow(k, prior) is None for k, _ in required)):
                checks[endpoint + suffix] = None
                continue
            total = sum((book.flow(k, prior) * sign for k, sign in required), ZERO)
            checks[endpoint + suffix] = str(target - total)
    return checks


def profit_bridge(book, sector):
    """Δ parent profit as the signed sum of every disclosed line's Y/Y change (exact)."""
    lines = BANK_LINES if sector == 'bank' else PROFIT_LINES
    target = book.pair('parent_net')
    if not target:
        return None
    items, total = [], ZERO
    for key, label, sign in lines:
        pair = book.pair(key)
        if not pair:
            if key in book.facts or key + '_prior' in book.facts:
                return None
            continue
        delta = D(sign) * (pair[0] - pair[1])
        if delta == 0:
            continue
        total += delta
        items.append({'key': key, 'label': book.label(key, label), 'sign': sign, 'impact_yuan': str(delta),
                      'impact_yi': yi(delta), 'page': book.page(key)})
    change = target[0] - target[1]
    levels = [sum((book.flow(k, prior) * sign for k, _, sign in lines if k in book.facts), ZERO)
              for prior in (False, True)]
    checks = profit_checks(book, sector)
    exact = tuple(levels) == target and all(v is not None and D(v) == 0 for v in checks.values())
    residual = change - total
    denom = abs(change) if change else None
    for it in items:
        it['share_of_parent_change_pct'] = pct(abs(D(it['impact_yuan'])), denom)
    items.sort(key=lambda r: abs(D(r['impact_yuan'])), reverse=True)
    return {'parent_change_yuan': str(change), 'parent_change_yi': yi(change),
            'parent_growth_pct': growth(*target), 'items': items,
            'unexplained_yuan': str(residual),
            'stage_gaps_yuan': checks,
            'closure': 'EXACT' if exact else 'RESIDUAL_LINES_NOT_IN_BRIDGE',
            'note': ('会计归因：各行同比变动对归母利润的有符号贡献，不是价格、销量或结构因果。'
                     + ('' if exact else '有分段未闭合或缺少可比数据，回查原件。不得据此制图或归因。'))}


def gross_profit(book):
    r, c = book.pair('rev'), book.pair('cogs')
    if not r or not c or r[0] <= 0 or r[1] <= 0:
        return None
    gp_t, gp_p = r[0] - c[0], r[1] - c[1]
    m_t, m_p = gp_t / r[0], gp_p / r[1]
    scale = (r[0] - r[1]) * m_p           # revenue change at last year's margin
    margin = r[0] * (m_t - m_p)           # this year's revenue at the margin change
    return {'current_yi': yi(gp_t), 'prior_yi': yi(gp_p), 'delta_yi': yi(gp_t - gp_p),
            'growth_pct': growth(gp_t, gp_p),
            'margin_pct': str((m_t * 100).quantize(D('0.01'))), 'prior_margin_pct': str((m_p * 100).quantize(D('0.01'))),
            'margin_change_pp': str(((m_t - m_p) * 100).quantize(D('0.01'))),
            'scale_effect_yi': yi(scale), 'margin_effect_yi': yi(margin),
            'delta_yuan': str(gp_t - gp_p),
            'note': 'Δ毛利 = Δ收入×上期毛利率（规模）+ 本期收入×毛利率变化（利润率），两项逐元闭合；属会计拆解，非量价因果。'}


def expense_ratios(book):
    r = book.pair('rev')
    if not r or r[0] <= 0 or r[1] <= 0:
        return []
    out = []
    for key, label in EXPENSE_RATIOS:
        pair = book.pair(key)
        if not pair:
            continue
        cur, pri = pair[0] / r[0] * 100, pair[1] / r[1] * 100
        out.append({'key': key, 'label': label, 'current_pct': str(cur.quantize(D('0.01'))),
                    'prior_pct': str(pri.quantize(D('0.01'))), 'change_pp': str((cur - pri).quantize(D('0.01'))),
                    'expense_growth_pct': growth(*pair)})
    return out


def segments(book):
    ledger = book.ledger
    partition = ledger.get('income_partition') or {}
    source_rows = ledger.get('segments') or []
    if not source_rows and ledger.get('revenue_partition'):
        partition = ledger['revenue_partition']
        source_rows = partition.get('rows', [])
        if (partition.get('scope') != 'consolidated' or partition.get('period') != book.basis['flow_current']
                or len({s['rev'] for s in source_rows}) != len(source_rows)
                or any(book.flow(s['rev']) is None or book.flow(s['rev']) <= 0 for s in source_rows)
                or sum(book.flow(s['rev']) for s in source_rows) != book.flow('rev')):
            return None
    rows = []
    rev_total = book.flow('rev')
    gp_total = None
    for seg in source_rows:
        r, c = book.flow(seg.get('rev', '')), book.flow(seg.get('cost', '')) if seg.get('cost') else None
        if r is None:
            continue
        row = {'label': seg.get('label'), 'rev_key': seg.get('rev'), 'cost_key': seg.get('cost'),
               'rev_yi': yi(r), 'rev_share_pct': pct(r, rev_total), 'rev_growth_pct': growth(r, book.flow(seg['rev'], True))}
        if c is not None:
            gp = r - c
            gp_total = (gp_total or ZERO) + gp
            row.update(gp_yi=yi(gp), gp_yuan=str(gp), margin_pct=pct(gp, r))
            prior_r = book.flow(seg['rev'], True)
            prior_c = book.flow(seg['cost'], True)
            if (prior_r is not None and prior_c is not None and prior_r > 0 and r > 0
                    and rc.pair_ok(ledger, seg['rev']) and rc.pair_ok(ledger, seg['cost'])):
                row['gp_delta_yuan'] = str(gp - (prior_r - prior_c))
                row['gp_delta_yi'] = yi(gp - (prior_r - prior_c))
                row['margin_change_pp'] = str((((gp / r) - (prior_r - prior_c) / prior_r) * 100).quantize(D('0.01')))
        rows.append(row)
    group_cost = book.flow('cogs')
    dimensions = {s.get('dimension') for s in source_rows if s.get('dimension')}
    distinct = (len(dimensions) <= 1 and len({r['rev_key'] for r in rows}) == len(rows)
                and len({r['cost_key'] for r in rows}) == len(rows)
                and not {r['cost_key'] for r in rows}.intersection(r['rev_key'] for r in rows)
                and partition.get('scope', 'consolidated') == 'consolidated'
                and partition.get('period', book.basis['flow_current']) == book.basis['flow_current'])
    closed = (distinct and len(rows) == len(source_rows) and all('gp_yuan' in r for r in rows)
              and rev_total is not None and group_cost is not None and gp_total == rev_total - group_cost
              and sum(book.flow(r['rev_key']) for r in rows) == rev_total)
    paired = (closed and all('gp_delta_yuan' in r for r in rows)
              and sum(book.flow(r['rev_key'], True) for r in rows) == book.flow('rev', True)
              and sum(book.flow(r['cost_key'], True) for r in rows) == book.flow('cogs', True))
    for row in rows:
        if not paired:
            for key in ('gp_delta_yuan', 'gp_delta_yi', 'margin_change_pp'):
                row.pop(key, None)
        if closed and gp_total > 0:
            row['gp_share_pct'] = pct(D(row['gp_yuan']), gp_total)
    flags = []
    with_gp = [r for r in rows if 'gp_share_pct' in r]
    moved = [r for r in with_gp if r.get('gp_delta_yi') is not None and r.get('rev_growth_pct') is not None]
    if len(moved) == len(rows) and len(moved) >= 2:
        fastest = max(moved, key=lambda r: book.flow(r['rev_key']) / book.flow(r['rev_key'], True))
        biggest = max(moved, key=lambda r: D(r['gp_delta_yuan']))
        if (fastest['label'] != biggest['label'] and D(fastest['rev_growth_pct']) > 0
                and D(biggest['gp_delta_yi']) > 0
                and D(fastest['rev_growth_pct']) > D(biggest['rev_growth_pct'])
                and D(biggest['gp_delta_yi']) > D(fastest['gp_delta_yi'])):
            flags.append(f"收入增长最快的「{fastest['label']}」（{fastest['rev_growth_pct']}%）不是毛利增量最大的"
                         f"「{biggest['label']}」（毛利 {'+' if D(biggest['gp_delta_yi']) > 0 else ''}{biggest['gp_delta_yi']} 亿元，"
                         f"收入同比 {biggest['rev_growth_pct']}%）")
    if len(with_gp) >= 2:
        top_rev = max(with_gp, key=lambda r: book.flow(r['rev_key']))
        top_gp = max(with_gp, key=lambda r: D(r['gp_yuan']))
        if (book.flow(top_rev['rev_key']) > book.flow(top_gp['rev_key'])
                and D(top_gp['gp_yuan']) > D(top_rev['gp_yuan'])):
            flags.append(f"收入最大的「{top_rev['label']}」不是毛利最大的「{top_gp['label']}」")
        priced = [r for r in with_gp if r.get('margin_pct') is not None]
        if priced:
            hi = max(priced, key=lambda r: D(r['margin_pct']))
            lo = min(priced, key=lambda r: D(r['margin_pct']))
            if D(hi['margin_pct']) - D(lo['margin_pct']) >= 15:
                flags.append(f"毛利率最高的「{hi['label']}」{hi['margin_pct']}% 与最低的「{lo['label']}」{lo['margin_pct']}% "
                             f"相差 {(D(hi['margin_pct']) - D(lo['margin_pct'])).quantize(D('0.01'))} 个百分点")
    return {'axis': partition.get('axis') or (rows and ledger.get('segments', [{}])[0].get('dimension')),
            'completeness': partition.get('completeness'), 'period': partition.get('period'),
            'rows': rows, 'flags': flags,
            'current_reconciled': closed, 'prior_period_by_segment': 'AVAILABLE' if paired else 'NOT_EXTRACTED',
            'note': ('同一维度、互斥且闭合到合并营业收入/成本的业务才可比较毛利贡献；地区与产品不叠加。'
                     if closed else '只能核实收入分区，不分摊集团成本或推算分部毛利。')} if rows else None


def earnings_quality(book):
    out = {}
    parent, adjusted = book.pair('parent_net'), book.pair('adjusted_parent')
    if parent and adjusted:
        gap, gap_p = parent[0] - adjusted[0], parent[1] - adjusted[1]
        out['nonrecurring'] = {'current_yi': yi(gap), 'prior_yi': yi(gap_p),
                               'share_of_parent_pct': pct(gap, abs(parent[0]) if parent[0] else None),
                               'adjusted_growth_pct': growth(*adjusted), 'parent_growth_pct': growth(*parent)}
    pretax = book.flow('pretax')
    gains = [(k, book.flow(k)) for k in ('investment_income', 'fair_value', 'other_income', 'asset_disposal')]
    gains = [(k, v) for k, v in gains if v is not None]
    if pretax and pretax > 0 and gains:
        total = sum((v for _, v in gains), ZERO)
        out['non_operating_gains'] = {'keys': [k for k, _ in gains], 'current_yi': yi(total),
                                      'share_of_pretax_pct': pct(total, pretax)}
    imp = [(k, book.pair(k)) for k in ('credit_impairment', 'asset_impairment')]
    imp = [(k, p) for k, p in imp if p]
    if book.ledger['issuer'].get('statement_format')=='bank':
        imp = [(k, (p[0]*bank_loss_sign(book.facts,k), p[1]*bank_loss_sign(book.facts,k+'_prior'))) for k,p in imp]
    rev = book.flow('rev')
    if imp and rev:
        cur = sum((p[0] for _, p in imp), ZERO)
        pri = sum((p[1] for _, p in imp), ZERO)
        out['impairment'] = {'keys': [k for k, _ in imp], 'current_yi': yi(cur), 'prior_yi': yi(pri),
                             'change_yi': yi(cur - pri), 'current_share_of_revenue_pct': pct(-cur, rev),
                             'note': '减值按利润表原符号：负数为损失。'}
    nci, net = book.pair('nci'), book.pair('net_profit')
    if nci and net and net[0] > 0:
        out['minority'] = {'share_pct': pct(nci[0], net[0]),
                           'prior_share_pct': pct(nci[1], net[1]) if net[1] > 0 else None}
    tax, pre = book.pair('income_tax'), book.pair('pretax')
    if tax and pre and pre[0] > 0 and pre[1] > 0:
        out['effective_tax'] = {'current_pct': pct(tax[0], pre[0]), 'prior_pct': pct(tax[1], pre[1])}
    return out


def cash_key(book):
    """Operating cash used for conversion tests: the trading-business CFO once a finance company is separated."""
    if rc.financial_subsidiary_present(book.ledger) and rc.financial_subsidiary_separated(book.ledger):
        return rc.ADJUSTED_CFO
    return 'cfo'


def cash(book):
    out = {}
    key = cash_key(book)
    cfo, np_ = book.pair(key), book.pair('net_profit')
    if key != 'cfo':
        out['financial_subsidiary_adjustment'] = {
            'cfo_key': key, 'removed_rows': book.ledger['financial_subsidiary_cash']['removed_rows'],
            'periods': book.ledger['financial_subsidiary_cash']['periods'],
            'note': '经营现金已剔除存贷款、拆借、利息手续费等金融业务行；剔除额逐行取自同一现金流量表。'}
    if cfo and np_:
        out['conversion'] = {'cfo_yi': yi(cfo[0]), 'cfo_prior_yi': yi(cfo[1]),
                             'cfo_to_net_profit_pct': pct(cfo[0], np_[0]) if np_[0] > 0 else None,
                             'prior_cfo_to_net_profit_pct': pct(cfo[1], np_[1]) if np_[1] > 0 else None,
                             'note': '净利润≤0 时不定义现金含量。'}
    capex = book.pair('cash_capex')
    if cfo and capex and min(capex) >= 0:
        out['reinvestment'] = {'capex_yi': yi(capex[0]), 'capex_prior_yi': yi(capex[1]),
                               'cfo_minus_capex_yi': yi(cfo[0] - capex[0]),
                               'prior_cfo_minus_capex_yi': yi(cfo[1] - capex[1]),
                               'capex_to_cfo_pct': pct(capex[0], cfo[0]) if cfo[0] > 0 else None,
                               'note': '简单自由现金流为分析师定义：经营现金净额−购建长期资产现金；不是公司披露口径。'}
    sales, rev = book.pair('sales_cash'), book.pair('rev')
    if sales and rev and rev[0] > 0 and rev[1] > 0:
        out['collection'] = {'sales_cash_to_revenue_pct': pct(sales[0], rev[0]),
                             'prior_sales_cash_to_revenue_pct': pct(sales[1], rev[1]),
                             'note': '收现含增值税且含以前期间应收回款，只作方向性对照。'}
    keys = book.ledger.get('cash_reconciliation_keys') or []
    rows = []
    for key in keys:
        v = book.flow(key)
        if v is not None and v != 0:
            rows.append({'key': key, 'label': book.label(key, key), 'yi': yi(v), 'yuan': str(v)})
    if rows:
        rows.sort(key=lambda r: abs(D(r['yuan'])), reverse=True)
        out['reconciliation_top'] = rows[:6]
    return out


def competing_drivers(book, sector):
    """Reconcile both levels before ranking offsets. No missing leg is zero."""
    if sector == 'bank':
        target = 'nii'
        terms = [('fin_interest_income', 1), ('fin_interest_expense', -1)]
        boundary = '比较收息与付息。另列信用减值对税前利润的影响，不将其计入净息差。'
    else:
        target = 'cfo'
        terms = [('sales_cash', 1), ('tax_refund', 1), ('other_op_in', 1),
                 ('purchase_cash', -1), ('employee_cash', -1), ('tax_paid', -1), ('other_op_out', -1)]
        boundary = '销售收现含税，收付时点与收入成本确认可能不同。余额变动不能替代现金流。'
    terms = [(k, s) for k, s in terms if k in book.facts or k + '_prior' in book.facts]
    pairs = {k: book.pair(k) for k, _ in terms}
    result = dict(target=target, boundary=boundary, status='NOT_CHECKED')
    core = {'fin_interest_income', 'fin_interest_expense'} if sector == 'bank' else {
        'sales_cash', 'purchase_cash', 'employee_cash', 'tax_paid'}
    if (not core <= pairs.keys() or not book.pair(target) or not all(pairs.values()) or
            any(sum(pairs[k][i] * s for k, s in terms) != book.pair(target)[i] for i in (0, 1))):
        return result
    rows = []
    for k, sign in terms:
        calc = yoy_calc(k + '_effect', [(k, sign)], book)
        rows.append(dict(key=k, label=book.label(k, k), impact_yuan=calc['expected_yuan'],
                         pages=sorted(p for p in {book.page(k), book.page(k + '_prior')} if p), calculation=calc))
    rows.sort(key=lambda r: -abs(D(r['impact_yuan'])))
    result.update(status='EXACT', rows=rows, change_yuan=str(sum(D(r['impact_yuan']) for r in rows)))
    if sector == 'bank' and book.pair('credit_impairment'):
        result['after_credit_change'] = bank_credit_calc(book, True)
    return result


def working_capital(book):
    rows, net = [], ZERO
    assets = book.stock('assets')
    for group, sign in ((OPERATING_ASSETS, 1), (OPERATING_LIABILITIES, -1)):
        for key, label in group:
            pair = book.pair(key, 'stock')
            if not pair:
                continue
            delta = pair[0] - pair[1]
            net += sign * delta
            rows.append({'key': key, 'label': label, 'side': 'asset' if sign > 0 else 'liability',
                         'current_yi': yi(pair[0]), 'year_start_yi': yi(pair[1]), 'change_yi': yi(delta),
                         'change_pct': growth(pair[0], pair[1]), 'share_of_assets_pct': pct(pair[0], assets),
                         'cash_effect': 'ABSORBS' if sign * delta > 0 else 'RELEASES' if delta else 'NONE'})
    rows.sort(key=lambda r: abs(D(r['change_yi'])), reverse=True)
    return {'rows': rows, 'net_operating_capital_change_yi': yi(net),
            'basis': 'STOCK_REPORT_END_VS_PREVIOUS_YEAR_END_NOT_YOY',
            'note': '较年初余额变动；资产增加=占用资金，负债增加=提供资金。不据此推断备货、回款或需求原因。'} if rows else None


def balance(book):
    a, l = book.pair('assets', 'stock'), book.pair('liabilities', 'stock')
    if not a or not l:
        return None
    out = {'leverage_pct': pct(l[0], a[0]), 'year_start_leverage_pct': pct(l[1], a[1])}
    debt = [(k, lab, book.pair(k, 'stock')) for k, lab in DEBT]
    debt = [(k, lab, p) for k, lab, p in debt if p]
    money = book.pair('money_funds', 'stock')
    if debt:
        cur = sum((p[0] for *_, p in debt), ZERO)
        pri = sum((p[1] for *_, p in debt), ZERO)
        out['interest_bearing_debt'] = {'keys': [k for k, *_ in debt], 'current_yi': yi(cur), 'year_start_yi': yi(pri)}
        if money:
            out['net_cash'] = {'current_yi': yi(money[0] - cur), 'year_start_yi': yi(money[1] - pri),
                               'note': '货币资金含受限资金，不等于现金及现金等价物；租赁负债计入有息负债。'}
    return out


# ------------------------------------------------------------------ tensions
# Materiality is judged against the base the reader would use: profit leads against the larger of
# the two periods' parent profit, cash/capital flows against revenue, balance leads against assets.
THRESHOLDS = {'parent': (D(20), D(8)), 'revenue': (D(5), D(2)), 'assets': (D(5), D(2))}
TOPIC_BASE = {'profit': 'parent', 'margin': 'parent', 'quality': 'parent', 'segment': 'parent', 'bank': 'parent',
              'cash': 'revenue', 'capital': 'revenue', 'balance': 'assets'}


def _rank(t, bases):
    impact = abs(D(t['impact_yuan']))
    base_name = TOPIC_BASE.get(t['topic'], 'revenue')
    base = bases.get(base_name)
    if not base:
        base_name, base = 'revenue', bases.get('revenue')
    share = (impact / base * 100) if base else D(0)
    high, medium = THRESHOLDS[base_name]
    level = 'HIGH' if share >= high else 'MEDIUM' if share >= medium else 'LOW'
    # A line that explains most of a small profit change is the story even when the level is small
    # (banks; flat-profit years): at least half of |Δ归母| and 3% of the profit level.
    change = bases.get('parent_change')
    if base_name == 'parent' and change and level != 'HIGH' and impact / change >= D('0.5') and share >= 3:
        level = 'HIGH'
        t['materiality_reason'] = 'EXPLAINS_MOST_OF_PARENT_PROFIT_CHANGE'
    t['materiality_base'] = base_name
    t['impact_share_pct'] = str(share.quantize(D('0.01')))
    t['materiality'] = level
    return t


def tensions(book, sector, wb):
    rev = book.flow('rev')
    parent = book.pair('parent_net')
    bases = {'parent': max(abs(parent[0]), abs(parent[1])) if parent else None,
             'revenue': abs(rev) if rev else None, 'assets': book.stock('assets'),
             'parent_change': abs(parent[0] - parent[1]) if parent and parent[0] != parent[1] else None}
    found = []

    def add(ident, topic, headline_text, impact, calcs, explanations, read, figures):
        calcs = [c for c in calcs if c]
        if not calcs:
            return
        found.append(_rank({'id': ident, 'topic': topic, 'status': 'REQUIRES_ANALYST_REVIEW',
                            'headline': headline_text, 'impact_yuan': str(impact),
                            'competing_explanations': explanations, 'evidence_to_read': read,
                            'suggested_candidates': figures, 'calculations': calcs,
                            'source_fact_keys': calc_keys(calcs)}, bases))

    bridge = wb.get('profit_bridge')
    gp = wb.get('gross_profit')
    r = book.pair('rev')
    if sector == 'industrial' and not bridge and parent and r and min(r) > 0 and book.ledger['issuer'].get('restatement_review_required'):
        for key, label, topic, reasons, refs in [
            ('parent_net', '归母净利率', 'profit', ['经营效率变化', '税费或少数股东占比变化'], ['合并利润表', '所得税附注']),
            ('cfo', '经营现金净流量占收入比', 'cash', ['收付款时点差异', '营运资金占用变化'], ['现金流量表补充资料', '应收与存货附注'])]:
            pair = book.pair(key)
            if not pair:
                continue
            effect = pair[0] - pair[1] * r[0] / r[1]
            add('verified-' + key.replace('_', '-'), topic,
                f'{label}由 {pct(pair[1], r[1])}% 变为 {pct(pair[0], r[0])}%。'
                f'按上期比率和本期收入计算，本期实际金额与该基准相差 {yi(effect)} 亿元。'
                '仅供定位差异，尚不能归因。',
                effect, [yoy_calc(k.replace('_', '-') + '-change', [(k, 1)], book) for k in ('rev', key)],
                reasons, refs, ['performance', 'verified-ratios'])
    if sector == 'industrial' and parent and r and bridge and bridge['closure'] == 'EXACT' and r[1] > 0:
        pg, rg = growth(*parent), growth(*r)
        # revenue and cost move together by construction; gross profit is analysed by margin-shift
        top = [i for i in bridge['items'] if i['key'] not in ('rev', 'cogs')][:2]
        if pg is not None and rg is not None and abs(D(pg) - D(rg)) >= 5 and top:
            names = '、'.join(f"{i['label']}（{'+' if D(i['impact_yuan']) > 0 else ''}{i['impact_yi']} 亿元）" for i in top)
            gp_part = (f"毛利变动 {gp['delta_yi']} 亿元（利润率效应 {gp['margin_effect_yi']} 亿元）；" if gp else '')
            add('profit-vs-revenue', 'profit',
                f'归母净利润同比 {pg}% 与营业收入同比 {rg}% 相差 {(D(pg) - D(rg)).quantize(D("0.01"))} 个百分点。'
                f'{gp_part}毛利之外对归母影响最大的是{names}。',
                D(bridge['parent_change_yuan']),
                [yoy_calc('parent-net-yoy', [('parent_net', 1)], book)]
                + [yoy_calc(i['key'].replace('_', '-') + '-yoy', [(i['key'], 1)], book) for i in top],
                ['经营杠杆：收入增长摊薄固定成本与费用', '非经营或一次性项目（投资收益、公允价值、减值转回、补贴）',
                 '比较期基数异常（上年一次性损失或收益）'],
                ['利润表逐行', '非经常性损益表', '费用与减值附注'], ['profit-formation', 'gross-profit-change', 'profit-quality'])
        elif parent[1] <= 0 < parent[0] or parent[0] <= 0 < parent[1] or parent[0] < 0:
            add('profit-sign', 'profit',
                f'归母净利润由 {yi(parent[1])} 亿元变为 {yi(parent[0])} 亿元（扭亏/转亏或持续亏损，常规增速不适用）。',
                parent[0] - parent[1], [yoy_calc('parent-net-yoy', [('parent_net', 1)], book)],
                ['毛利率修复或恶化', '减值、资产处置等一次性项目', '费用刚性与收入规模错配'],
                ['利润表逐行', '非经常性损益表', '经营情况讨论'], ['profit-formation', 'profit-quality'])
    if gp and abs(D(gp['margin_change_pp'])) >= 1:
        add('margin-shift', 'margin',
            f"毛利率由 {gp['prior_margin_pct']}% 变为 {gp['margin_pct']}%（{gp['margin_change_pp']} 个百分点）；"
            f"毛利变化 {gp['delta_yi']} 亿元中，规模效应 {gp['scale_effect_yi']} 亿元、利润率效应 {gp['margin_effect_yi']} 亿元。",
            D(gp['margin_effect_yi']) * YI,
            [yoy_calc('gross-profit-yoy', [('rev', 1), ('cogs', -1)], book)],
            ['产品/客户结构变化', '原材料或产能利用率带来的单位成本变化', '售价调整', '会计口径（运费、质保入成本）变化'],
            ['营业收入和营业成本附注', '分产品/分地区表', '成本构成表'], ['gross-profit-change', 'disclosed-business-economics'])
    c = wb.get('cash', {})
    conv = c.get('conversion') or {}
    np_ = book.pair('net_profit')
    ck = cash_key(book)
    cfo = book.pair(ck)
    scope = '' if ck == 'cfo' else '（剔除合并现金表金融业务行后）'
    if sector == 'industrial' and cfo and np_ and np_[0] > 0:
        ratio = D(conv['cfo_to_net_profit_pct']) if conv.get('cfo_to_net_profit_pct') else None
        prior = D(conv['prior_cfo_to_net_profit_pct']) if conv.get('prior_cfo_to_net_profit_pct') else None
        if ratio is not None and (ratio < 80 or (prior is not None and abs(ratio - prior) >= 30)):
            add('cash-vs-profit', 'cash',
                f"经营现金净额{scope}相当于净利润的 {conv['cfo_to_net_profit_pct']}%"
                + (f"（上年同期 {conv['prior_cfo_to_net_profit_pct']}%）。" if conv.get('prior_cfo_to_net_profit_pct')
                   else '（上年同期净利润≤0，现金含量不定义）。'),
                np_[0] - cfo[0],
                [level_calc('net-profit-less-cfo', [('net_profit', 1), (ck, -1)], book),
                 yoy_calc('cfo-yoy', [(ck, 1)], book)],
                ['营运资本占用（应收、存货增加或应付减少）', '季节性回款或集中采购', '收入确认早于收款（验收、账期政策）',
                 '非现金利润（投资收益、公允价值）'],
                ['现金流量表补充资料', '应收账款与存货附注', '合同负债附注'], ['cash-formation', 'operating-cash-direct', 'working-capital'])
    capex = book.pair('cash_capex')
    if sector == 'industrial' and cfo and capex and capex[0] > max(cfo[0], ZERO):
        add('capex-vs-cfo', 'capital',
            (f"经营现金{scope}净流出 {yi(-cfo[0])} 亿元的同时，现金购建长期资产 {yi(capex[0])} 亿元。" if cfo[0] < 0 else
             f"现金购建长期资产 {yi(capex[0])} 亿元，超过经营现金净额{scope} {yi(cfo[0])} 亿元。"),
            capex[0] - cfo[0], [level_calc('capex-less-cfo', [('cash_capex', 1), (ck, -1)], book)],
            ['主动扩产（在建工程、产能计划）', '经营现金阶段性偏弱', '融资或存量现金支撑'],
            ['在建工程与固定资产附注', '筹资活动现金流', '募投项目进展'], ['cash-reinvestment', 'cash-close'])
    q = wb.get('earnings_quality', {})
    nr = q.get('nonrecurring')
    if nr and nr.get('share_of_parent_pct') is not None and abs(D(nr['share_of_parent_pct'])) >= 10:
        add('nonrecurring', 'quality',
            f"非经常性损益净额 {nr['current_yi']} 亿元，占归母净利润 {nr['share_of_parent_pct']}%；扣非同比 {nr.get('adjusted_growth_pct')}%。",
            D(nr['current_yi']) * YI,
            [level_calc('parent-less-adjusted', [('parent_net', 1), ('adjusted_parent', -1)], book)],
            ['政府补助或资产处置的一次性贡献', '金融资产公允价值波动', '持续性的投资收益被列为非经常'],
            ['非经常性损益明细表'], ['profit-quality'])
    nog = q.get('non_operating_gains')
    if nog and nog.get('share_of_pretax_pct') and D(nog['share_of_pretax_pct']) >= 20:
        add('non-operating-gains', 'quality',
            f"投资收益、公允价值、其他收益与资产处置合计 {nog['current_yi']} 亿元，占利润总额 {nog['share_of_pretax_pct']}%。",
            D(nog['current_yi']) * YI, [level_calc('non-operating-gains', [(k, 1) for k in nog['keys']], book)],
            ['联营/合营企业经营贡献', '金融资产估值', '政府补助的持续性'], ['投资收益附注', '其他收益附注'], ['profit-quality', 'profit-formation'])
    imp = q.get('impairment')
    if imp and rev and abs(D(imp['change_yi']) * YI) >= abs(rev) * D('0.005'):
        add('impairment-shift', 'quality',
            f"信用与资产减值合计由 {imp['prior_yi']} 亿元变为 {imp['current_yi']} 亿元（利润表原符号，负数为损失）。",
            D(imp['change_yi']) * YI, [yoy_calc('impairment-yoy', [(k, 1) for k in imp['keys']], book)],
            ['应收账龄恶化或单项计提', '存货跌价（价格下行或呆滞）', '上年基数含大额计提或转回'],
            ['坏账准备附注', '存货跌价准备附注'], ['profit-formation', 'profit-quality'])
    wc = wb.get('working_capital')
    assets = book.stock('assets')
    if wc and assets and wc['rows']:
        top = wc['rows'][0]
        change = D(top['change_yi']) * YI
        if abs(change) >= assets * D('0.02'):
            add('working-capital', 'capital',
                f"{top['label']}较年初变动 {top['change_yi']} 亿元（{top.get('change_pct')}%），经营性营运资本净变动 {wc['net_operating_capital_change_yi']} 亿元。",
                change, [stock_calc(top['key'].replace('_', '-') + '-since-year-start', [(top['key'], 1)], book)],
                ['业务扩张的正常占用', '回款放缓或账期延长', '备货/在途或呆滞（需库龄证据）', '季节性'],
                ['应收账款账龄与前五名', '存货构成与跌价', '合同负债'], ['working-capital', 'cash-formation'])
    bal = wb.get('balance') or {}
    if sector == 'industrial' and bal.get('leverage_pct') and bal.get('year_start_leverage_pct'):
        shift = D(bal['leverage_pct']) - D(bal['year_start_leverage_pct'])
        if abs(shift) >= 2 and book.pair('liabilities', 'stock'):
            add('leverage-shift', 'balance',
                f"资产负债率由年初 {bal['year_start_leverage_pct']}% 变为 {bal['leverage_pct']}%。",
                book.pair('liabilities', 'stock')[0] - book.pair('liabilities', 'stock')[1],
                [stock_calc('liabilities-since-year-start', [('liabilities', 1)], book)],
                ['扩产融资', '经营性负债（应付、合同负债）增加', '分红宣告未付或回购'], ['借款与债券附注', '筹资活动现金流'],
                ['balance-structure', 'cash-close'])
    expense_reasons = {
        'selling': (['收入规模变化下的销售费用刚性', '渠道/营销主动投入', '股份支付等一次性费用'], ['销售费用附注']),
        'admin': (['规模效应摊薄或刚性', '股份支付、重组等一次性费用', '并购带来的合并范围变化'], ['管理费用附注']),
        'rd_expense': (['研发投入节奏或资本化比例变化', '收入规模变化下的摊薄', '研发人员与股份支付'], ['研发费用附注', '研发投入表']),
        'finance': (['汇兑损益方向变化', '利息收入随存款或利率下降', '有息负债增加'], ['财务费用附注', '借款附注']),
    }
    for row in wb.get('expense_ratios', []):
        if abs(D(row['change_pp'])) >= 1 and r:
            why, read = expense_reasons[row['key']]
            add(row['key'].replace('_', '-') + '-ratio', 'profit',
                f"{row['label']}由 {row['prior_pct']}% 变为 {row['current_pct']}%（{row['change_pp']} 个百分点）。",
                (book.flow(row['key']) or ZERO) - (book.flow(row['key'], True) or ZERO),
                [yoy_calc(row['key'].replace('_', '-') + '-yoy', [(row['key'], 1)], book)],
                why, read, ['profit-formation'])
    seg = wb.get('segments')
    if seg and seg['flags']:
        rows = [x for x in seg['rows'] if x.get('gp_yuan')]
        if rows:
            # impact = the gross profit misplaced if one read revenue shares as profit shares
            total_gp = sum((D(x['gp_yuan']) for x in rows), ZERO)
            gap = lambda x: abs(D(x.get('gp_share_pct') or 0) - D(x.get('rev_share_pct') or 0))
            widest = max(rows, key=gap)
            calcs = [level_calc('segment-gross-profit', [(widest['rev_key'], 1), (widest['cost_key'], -1)], book)]
            add('segment-economics', 'segment', '；'.join(seg['flags']) + '。', gap(widest) / 100 * total_gp, calcs,
                ['产品/地区定价能力差异', '规模与产能利用率差异', '口径：其他业务或内部抵销'],
                ['分产品/分地区收入成本表'], ['disclosed-business-economics'])
    if sector == 'bank':
        nii, fee, credit = book.pair('nii'), book.pair('fee_net'), book.pair('credit_impairment')
        if nii and r and nii[1] > 0 and r[1] > 0:
            ng, rg = growth(*nii), growth(*r)
            add('nii-vs-revenue', 'bank', f'净利息收入同比 {ng}%，营业收入同比 {rg}%。', nii[0] - nii[1],
                [yoy_calc('nii-yoy', [('nii', 1)], book),
                 yoy_calc('interest-income-yoy', [('fin_interest_income', 1)], book),
                 yoy_calc('interest-expense-yoy', [('fin_interest_expense', 1)], book)],
                ['生息资产规模变化', '资产收益率下行', '负债成本下降（存款重定价）'],
                ['利息净收入附注', '平均余额与平均利率表'], ['nii-change', 'earning-scale', 'interest-rates'])
        if fee and fee[1] > 0:
            add('fee-shift', 'bank', f'手续费及佣金净收入同比 {growth(*fee)}%。', fee[0] - fee[1],
                [yoy_calc('fee-net-yoy', [('fee_net', 1)], book)],
                ['财富管理/代销费率下调', '资本市场活跃度', '银行卡与结算业务'], ['手续费及佣金收入附注'], ['parent-profit-change'])
        if credit:
            credit = tuple(amount * bank_loss_sign(book.facts, 'credit_impairment'+suffix)
                           for amount,suffix in zip(credit, ('','_prior')))
            add('credit-cost', 'bank', f'信用减值损益由 {yi(credit[1])} 亿元变为 {yi(credit[0])} 亿元。', credit[0] - credit[1],
                [bank_credit_calc(book)],
                ['资产质量变化（不良生成）', '拨备覆盖率主动调节利润', '核销与回收'], ['贷款减值准备附注', '资产质量表'],
                ['parent-profit-change', 'bank-profit-flow'])
        admin = book.pair('admin_fin')
        if admin and r and r[0] > 0 and r[1] > 0:
            ci, cp = admin[0] / r[0] * 100, admin[1] / r[1] * 100
            if abs(ci - cp) >= 1:
                add('cost-income', 'bank', f'成本收入比（业务及管理费/营业收入）由 {cp.quantize(D("0.01"))}% 变为 {ci.quantize(D("0.01"))}%。',
                    admin[0] - admin[1], [yoy_calc('admin-fin-yoy', [('admin_fin', 1)], book)],
                    ['收入下行下的费用刚性', '科技与人员投入', '费用节约'], ['业务及管理费附注'], ['parent-profit-change'])
    for t in found:
        # Sign changes are material whatever their size: profitable but cash-negative operations,
        # or capital spending financed while operations consume cash.
        if t['id'] in ('cash-vs-profit', 'capex-vs-cfo') and cfo and cfo[0] < 0 and t['materiality'] != 'HIGH':
            t['materiality'], t['materiality_reason'] = 'HIGH', 'OPERATING_CASH_NEGATIVE'
    found.sort(key=lambda t: (-{'HIGH': 3, 'MEDIUM': 2, 'LOW': 1}[t['materiality']],
                              -abs(D(t['impact_yuan']))))
    return found


def question_matrix(wb, ledger):
    """Playbook 02's eight questions mapped to what this filing can and cannot answer."""
    period = str(ledger.get('issuer', {}).get('fiscal_period', ''))[4:]
    has = lambda k: bool(wb.get(k))
    rows = [
        ('Q1', '公司靠什么赚钱？', has('segments'), '分产品/地区收入成本表' if not has('segments') else None),
        ('Q2', '本期发生了什么？', has('headline'), None),
        ('Q3', '利润为什么和收入走得不一样？', (wb.get('profit_bridge') or {}).get('closure') == 'EXACT', None),
        ('Q4', '利润质量如何？', bool(wb.get('earnings_quality')), None),
        ('Q5', '利润变成现金了吗？', bool((wb.get('cash') or {}).get('conversion')), None),
        ('Q6', '增长占用了多少资本？', has('working_capital'), None),
        ('Q7', '资产负债表能撑住吗？', has('balance'), None),
        ('Q8', '下一次披露看什么？', True, None),
    ]
    if wb['sector_route'] == 'bank':
        facts = ledger['facts']
        rows = [
            ('Q1', '净利息和非息各贡献多少收入？', 'nii' in facts and 'fee_net' in facts, '净息与手续费明细'),
            ('Q2', '本期经营结果如何变化？', has('headline'), None),
            ('Q3', '收入与归母利润为何不同步？', (wb.get('profit_bridge') or {}).get('closure') == 'EXACT', None),
            ('Q4', '信用成本如何影响盈利？', 'credit_impairment' in facts, '信用减值与资产质量'),
            ('Q5', '净利息收入变化来自规模还是利率？', 'average_earning_assets' in facts and
             'average_earning_assets_prior' in facts and 'fin_interest_income' in facts, '两期平均生息资产及利息收入'),
            ('Q6', '贷款投放和存款来源如何变化？', 'loans' in facts and 'deposits' in facts, '贷款和存款余额'),
            ('Q7', '资本充足性是否约束扩张？', any('capital_adequacy' in k for k in facts), '资本充足率及风险加权资产'),
            ('Q8', '下一次披露看什么？', True, None),
        ]
    signals = wb.get('business_signals') or {}
    if wb['sector_route'] == 'industrial' and 'software' in signals:
        # Platform software: the lead question is recurring revenue and prepaid orders, not gross margin.
        rows[0] = ('Q1', '订阅/云服务与项目/许可收入各占多少，合同负债变化说明什么？', False,
                   '收入分类、合同负债与研发投入附注；合同负债增长不直接等于订单增长，需说明口径')
        rows[3] = ('Q4', '研发费用率、研发资本化与股份支付如何影响经营利润？', 'rd_expense' in ledger['facts'],
                   '研发投入表与股份支付附注')
    elif wb['sector_route'] == 'industrial' and 'resources' in signals:
        # Resources/utilities: revenue = volume x unit price; own production vs purchased.
        rows[0] = ('Q1', '收入变化来自销量还是单价，自产与外购各多少？', False,
                   '经营数据表（产量、销量、售价）与分部；发电量不等于售电量，量价未接入时只写金额变化')
        rows[5] = ('Q6', '资本开支相对折旧和分红留下多少余量？', has('cash'), '在建工程、分红方案与现金流量表')
    out = []
    for qid, q, ok, missing in rows:
        note = None
        if qid == 'Q1' and not ok and wb['sector_route'] != 'bank' and not signals:
            note = ('季报通常不披露分业务成本，写“季报未披露”并列 NOT_CHECKED'
                    if period in ('Q1', '9M') else '附注未能证明互斥闭合的业务分区：回原页核查或说明边界')
        out.append({'id': qid, 'question': q, 'machine_evidence': 'AVAILABLE' if ok else 'MISSING',
                    'author_decision': 'TODO_A_FIGURE_B_TEXT_C_OMIT_WITH_REASON', 'note': None if ok else note or missing})
    return out


def build(ledger, opportunities=None):
    sector = rc.sector_of(ledger)
    book = Book(ledger)
    issuer = ledger.get('issuer', {})
    wb = {'schema': SCHEMA, 'version': VERSION, 'issuer': issuer.get('code'),
          'fiscal_period': issuer.get('fiscal_period'), 'sector_route': sector,
          'source_pdf_sha256': ledger.get('source', {}).get('original_bytes_sha256'),
          'period_basis': book.basis, 'status': 'MACHINE_LEADS_REQUIRE_ANALYST_REVIEW'}
    if issuer.get('restatement_review_required'):
        wb['comparison_review'] = {
            'pages': issuer.get('comparison_review_pages', []),
            'verified': [k for k in ('rev', 'parent_net', 'cfo') if book.pair(k)],
            'unconfirmed': [k for k in book.facts if k + '_prior' in book.facts
                            and not book.pair(k, book.facts[k].get('type'))]}
    plan = rc.assess(ledger)
    wb['publication_route'], wb['route_blockers'] = plan['publication_route'], plan['blockers']
    if not book.basis:
        wb['status'] = 'PERIOD_BASIS_NOT_VERIFIED'
        return wb
    from sector_analysis import analyse
    if 'REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION' in plan['blockers']:
        # The statutory format is general. Suppress industrial analysis pending review.
        sector = wb['sector_route'] = 'real_estate'
        wb['sector_confirmation'] = rc.real_estate_signals(ledger)
    if 'FINANCIAL_BUSINESS_DOMINATES_GENERAL_FORMAT' in plan['blockers']:
        sector = wb['sector_route'] = rc.financial_business_sector(ledger)
        wb['consolidated_finance_evidence'] = rc.consolidated_finance_evidence(ledger)
    if sector == 'bank':
        from sector_analysis import bank_revenue
        wb['bank_revenue'] = bank_revenue(book)
    if sector == 'industrial' and not rc.financial_subsidiary_present(ledger):
        from sector_analysis import funding_cover
        wb['funding_cover'] = funding_cover(book)
    wb['sector_tests'] = analyse(ledger, plan['blockers'])
    if plan.get('research_route'):
        # Securities, insurance and property: research checks and an undisclosed list only.
        wb['research_route'] = plan['research_route']
    if plan.get('business_signals'):
        wb['business_signals'] = plan['business_signals']
    if sector in ('trust','financial_group','securities') and not plan['blockers']:
        from financial_scope import workbook
        return workbook(ledger,wb)
    if sector=='futures':
        groups = {
            '其他业务差额':[('other_business_rev',1),('other_business_cost',-1)],
            '投资与估值':[('investment_income',1),('fair_value',1)],
            '净手续费与利息':[('fee_net',1),('nii',1)],
            '其他收益汇兑处置':[('other_income',1),('fx_gain',1),('asset_disposal',1)],
            '准备税附与管理':[('futures_reserve',-1),('tax_surcharge',-1),('admin_fin',-1)],
            '减值影响':[('credit_impairment',-1),('asset_impairment',-1)]}
        bridge = []
        for label,terms in groups.items():
            if any(not book.pair(k) for k,_ in terms):
                raise ValueError('FUTURES_MISSING_PAIR '+label)
            now,old = [sum(book.pair(k)[side]*s for k,s in terms) for side in (0,1)]
            bridge.append(dict(name=label,current=str(now),prior=str(old),change=str(now-old),
                               proof=yoy_calc('effect_'+str(len(bridge)),terms,book)))
        for i,side in enumerate(('current','prior')):
            if not book.pair('operating_profit') or sum(D(row[side]) for row in bridge)!=book.pair('operating_profit')[i]:
                raise ValueError('FUTURES_BRIDGE_CONFLICT')
        from futures_candidate import QUESTIONS
        wb['question_matrix']=[dict(id=f'Q{i}',question=q,machine_evidence='AVAILABLE' if all(book.pair(k) for k in keys) else 'MISSING',
                                    author_decision='TODO',note=None) for i,(q,keys) in enumerate(QUESTIONS,1)]
        parent=book.pair('parent_net')
        if not parent:
            raise ValueError('FUTURES_ATTRIBUTION_UNPROVEN')
        bases=dict(parent=max(map(abs,parent)),parent_change=abs(parent[0]-parent[1]),revenue=abs(book.flow('total_rev')))
        wb['tensions']=[_rank(dict(id=r['proof']['id'],topic='profit',impact_yuan=r['change'],
                            headline=r['name'],calculations=[r['proof']],evidence_to_read=['合并利润表及对应附注'],
                            suggested_candidates=['operating-change'],competing_explanations=[g['name'] for g in bridge if g!=r],
                            source_fact_keys=calc_keys([r['proof']])),bases) for r in bridge]
        wb['tensions'].sort(key=lambda t:-abs(D(t['impact_yuan'])))
        wb.update(status='FUTURES_REVIEW_REQUIRED',operating_components=bridge,
                  boundary=plan['research_questions'],headline=headline(book,sector))
        return wb
    if sector not in ('industrial', 'bank'):
        wb['status'] = 'SECTOR_WORKBOOK_NOT_IMPLEMENTED'
        wb['headline'] = headline(book, sector)
        return wb
    wb['headline'] = headline(book, sector)
    wb['profit_bridge'] = profit_bridge(book, sector)
    wb['profit_checks_yuan'] = profit_checks(book, sector)
    wb['competing_drivers'] = competing_drivers(book, sector)
    if sector == 'industrial':
        wb['gross_profit'] = gross_profit(book)
        wb['expense_ratios'] = expense_ratios(book)
        wb['segments'] = segments(book)
        wb['earnings_quality'] = earnings_quality(book)
        wb['cash'] = cash(book)
        wb['working_capital'] = working_capital(book)
        wb['balance'] = balance(book)
    else:
        wb['balance'] = {k: book.pair(k, 'stock') for k in ('loans', 'deposits') if book.pair(k, 'stock')}
        wb['balance'] = {k: [str(v) for v in pair] for k, pair in wb['balance'].items()}
    from operating_diagnostics import diagnostics
    wb['diagnostics'] = diagnostics(book, sector)
    pages = {}
    for row in (opportunities or {}).get('page_signals', []):
        for topic in row.get('signals', {}):
            pages.setdefault(topic, []).append(row['physical_page'])
    leads = tensions(book, sector, wb)
    for t in leads:
        t['pages_to_read'] = sorted({p for s in TOPIC_SIGNALS.get(t['topic'], ()) for p in pages.get(s, [])})[:8]
    wb['tensions'] = leads
    wb['question_matrix'] = question_matrix(wb, ledger)
    wb['independent_financial_judgment'] = 'NOT_CHECKED'
    return wb


def material_ids(workbook):
    return [t['id'] for t in workbook.get('tensions', []) if t.get('materiality') == 'HIGH']


# ------------------------------------------------------------------ brief draft
def brief_draft(ledger, workbook, limit=3):
    """A research-brief skeleton whose arithmetic already verifies; every judgement is TODO."""
    issuer = ledger.get('issuer', {})
    leads = workbook.get('tensions', [])[:limit]
    fiscal = str(issuer.get('fiscal_period') or '')
    nxt = {'Q1': 'H1', 'H1': '9M', '9M': 'FY', 'FY': 'Q1'}.get(fiscal[4:], 'FY')
    next_period = (str(int(fiscal[:4]) + 1) if fiscal[4:] == 'FY' else fiscal[:4]) + nxt if fiscal[:4].isdigit() else 'TODO'
    theses = []
    for t in leads:
        theses.append({
            'id': t['id'],
            'question': 'TODO：把机器线索改写成读者会问的问题（≤28字，以？结尾）',
            'machine_lead': t['headline'],
            'conclusion': 'TODO：可被下一期推翻的结论；数字写宏或引用 calculations，不手写舍入数',
            'mechanism': 'TODO：回原页后写出经济机制，区分会计拆解与经营因果',
            'strongest_alternative': 'TODO：从 competing_explanations 中选出最强的一条并写清楚',
            'competing_explanations': t['competing_explanations'],
            'evidence_status': 'ACCOUNTING_ATTRIBUTION',
            'source_fact_keys': t['source_fact_keys'],
            'calculations': t['calculations'],
            'discriminating_evidence': {'status': 'NOT_DISCLOSED',
                                        'limitation': 'TODO：写出能区分两种机制的具体披露（页码）或说明缺失'},
            'next_disclosure_test': {'period': next_period,
                                     'metric': 'TODO：下一次披露要看的指标及口径',
                                     'falsifies_when': 'TODO：什么观察结果会推翻本判断'},
            'pages_to_read': t.get('pages_to_read', []),
        })
    if issuer.get('research_contract') and theses:
        theses[0]['argument'] = {'driver': 'TODO', 'rival': 'TODO'}
        theses[0]['next_disclosure_test'].update(baseline_calc='TODO', operator='TODO', period_alignment='TODO')
    candidates = [{'question': 'TODO：竞争问题 ' + t['id'], 'decision': 'lead' if i == 0 else 'support',
                   'source_fact_keys': t['source_fact_keys'][:4],
                   'rationale': 'TODO：为什么它最能/不能改变读者判断（机器线索：' + t['headline'] + '）'}
                  for i, t in enumerate(leads)]
    return {
        'schema': 'financials.research_evidence.v1',
        'status': 'DRAFT_FROM_ANALYSIS_WORKBOOK_NOT_VALID_UNTIL_TODO_REMOVED',
        'issuer': issuer.get('code'), 'fiscal_period': issuer.get('fiscal_period'),
        'source_pdf_sha256': ledger.get('source', {}).get('original_bytes_sha256'),
        'sector_route': workbook.get('sector_route'),
        'theses': theses,
        'editorial_selection': {
            'version': 2, 'lead_thesis_id': leads[0]['id'] if leads else 'TODO',
            'candidates': candidates,
            'lead_exhibit': {'figure_id': 'TODO_OR_NULL', 'answer': 'TODO：读者从首张论证图能直接指认什么',
                             'alternative': 'TODO：另一种合法图形', 'tradeoff': 'TODO：为什么选这一种'}},
        'question_review': {
            q['id']: {'decision': 'TODO', 'answer': 'TODO', 'source_fact_keys': [],
                      'thesis_id': None, 'figure_id': None, 'pages_checked': []}
            for q in workbook['question_matrix']},
        'workbook_review': {t['id']: {'decision': 'TODO_THESIS_SUPPORT_DEFER_OR_IMMATERIAL',
                                      'thesis_id': t['id'] if i < limit else None, 'reason': 'TODO'}
                            for i, t in enumerate(workbook.get('tensions', []))},
    }


def validate_questions(ledger, brief, workbook, figures=None):
    """A = plotted evidence, B = thesis evidence, C = documented disclosure limit."""
    review = brief.get('question_review')
    questions = {q['id']: q for q in workbook['question_matrix']}
    if not isinstance(review, dict) or set(review) != set(questions):
        raise ValueError('QUESTION_REVIEW_Q1_TO_Q8_REQUIRED')
    claims = {t['id']: t for t in brief['theses']}
    drawn = {f['id']: f for f in figures or []}
    answers = set()
    for qid, q in questions.items():
        item = review[qid]
        if not isinstance(item, dict) or item.get('decision') not in ('A', 'B', 'C'):
            raise ValueError('QUESTION_DECISION_REQUIRED ' + qid)
        answer = item.get('answer')
        if not isinstance(answer, str) or len(answer.strip()) < 12 or answer.strip() in answers:
            raise ValueError('QUESTION_NEEDS_DISTINCT_ANSWER ' + qid)
        answers.add(answer.strip())
        keys = item.get('source_fact_keys', [])
        if not isinstance(keys, list) or any(k not in ledger['facts'] for k in keys):
            raise ValueError('QUESTION_UNKNOWN_FACT ' + qid)
        if item['decision'] == 'C':
            pages = item.get('pages_checked')
            if (qid == 'Q8' or not isinstance(pages, list) or not pages or
                    any(type(p) is not int or not 1 <= p <= ledger['source']['physical_pages_observed'] for p in pages)):
                raise ValueError('QUESTION_NEEDS_DISCLOSURE_BOUNDARY ' + qid)
            if q['machine_evidence'] == 'AVAILABLE' and not keys:
                raise ValueError('QUESTION_OMISSION_NEEDS_SOURCE_KEYS ' + qid)
            if qid == 'Q2' and q['machine_evidence'] == 'AVAILABLE':
                raise ValueError('QUESTION_HEADLINE_CANNOT_BE_OMITTED')
            continue
        if not keys:
            raise ValueError('QUESTION_SOURCE_REQUIRED ' + qid)
        if ledger['issuer'].get('restatement_review_required') or ledger['issuer'].get('research_contract'):
            from comparison_basis import require_pair
            for k in keys:
                if k.endswith('_prior'):
                    require_pair(ledger, k[:-6], k)
        if item['decision'] == 'B' or qid == 'Q8':
            t = claims.get(item.get('thesis_id'))
            if not t or not set(keys) <= set(t['source_fact_keys']):
                raise ValueError('QUESTION_THESIS_SOURCE_MISMATCH ' + qid)
        if item['decision'] == 'A':
            fid = item.get('figure_id')
            if not isinstance(fid, str) or not fid.strip():
                raise ValueError('QUESTION_FIGURE_REQUIRED ' + qid)
            if figures is not None:
                from source_publication import cited
                fig = dict(drawn.get(fid, {}))
                if fig.get('family') not in ('income', 'income_flow_v3'):
                    fig.pop('facts', None)
                if fid not in drawn or not set(keys) <= set(cited(fig)):
                    raise ValueError('QUESTION_FIGURE_SOURCE_MISMATCH ' + qid)
    return {k: v['decision'] for k, v in review.items()}


def validate_review(ledger, brief):
    """Every HIGH-materiality machine lead must be answered, supported or consciously deferred."""
    workbook = build(ledger)
    review = brief.get('workbook_review')
    if not isinstance(review, dict):
        raise ValueError('WORKBOOK_REVIEW_REQUIRED')
    theses = {t.get('id') for t in brief.get('theses', []) if isinstance(t, dict)}
    for ident in material_ids(workbook):
        entry = review.get(ident)
        if not isinstance(entry, dict):
            raise ValueError('WORKBOOK_HIGH_MATERIALITY_LEAD_UNREVIEWED ' + ident)
        decision = entry.get('decision')
        reason = entry.get('reason')
        if decision not in ('thesis', 'support', 'defer', 'immaterial'):
            raise ValueError('WORKBOOK_REVIEW_DECISION_INVALID ' + ident)
        if decision == 'thesis' and entry.get('thesis_id') not in theses:
            raise ValueError('WORKBOOK_REVIEW_THESIS_NOT_IN_BRIEF ' + ident)
        if decision != 'thesis' and (not isinstance(reason, str) or len(reason.strip()) < 12 or 'TODO' in reason):
            raise ValueError('WORKBOOK_REVIEW_REASON_REQUIRED ' + ident)
    result = {'high_materiality_leads': material_ids(workbook), 'status': 'PASS_ALL_HIGH_LEADS_DISPOSED'}
    if ledger['issuer'].get('analysis_workbook_version') == 2:
        reasons = set()
        for t in workbook['tensions']:
            if t['materiality'] != 'HIGH':
                continue
            entry = review[t['id']]
            reason = entry.get('reason')
            if not isinstance(reason, str) or len(reason.strip()) < 12 or reason.strip() in reasons:
                raise ValueError('WORKBOOK_DISTINCT_REASON_REQUIRED ' + t['id'])
            reasons.add(reason.strip())
            if entry['decision'] in ('thesis', 'support'):
                claim = next((c for c in brief['theses'] if c['id'] == entry.get('thesis_id')), None)
                if not claim:
                    raise ValueError('WORKBOOK_MISSING_CLAIM ' + t['id'])
                # A segment-level calculation may explain a group-level lead.
                if not set(t['source_fact_keys']).intersection(claim['source_fact_keys']):
                    links = entry.get('bridge_keys', [])
                    if (not isinstance(links, list) or not set(links).intersection(t['source_fact_keys'])
                            or not set(links).intersection(claim['source_fact_keys'])
                            or not set(links) <= set(ledger['facts'])):
                        raise ValueError('WORKBOOK_UNRELATED_CLAIM ' + t['id'])
        result['questions'] = validate_questions(ledger, brief, workbook)
    return result


# ------------------------------------------------------------------ markdown
def markdown(wb):
    out = [f"# 分析工作底稿 · {wb.get('issuer')} {wb.get('fiscal_period')}", '',
           '> 机器从当前源账本逐元计算的分析线索，不是结论。每条张力都须回原页核实、写出最强替代解释，'
           '再决定写成论点、辅助证据还是有理由地省略。', '']
    if wb.get('status') != 'MACHINE_LEADS_REQUIRE_ANALYST_REVIEW':
        out.append(f"状态：`{wb.get('status')}`")
    if wb.get('route_blockers'):
        out += [f"**出版路由被阻断：{', '.join(wb['route_blockers'])}。** 下列线索仅供研究，"
                '不得据此套用工业模板出版（Playbook 10 §2）。', '']
    funding = wb.get('funding_cover', {})
    if funding.get('status') == 'EXACT':
        out.extend(['', '### 本期经营现金能覆盖购建和分配付息吗？',
                    '经营净额减购建付现绝对额 = '+funding['after_capex_yuan']+' 元。',
                    '再减分配股利、利润或偿付利息付现绝对额 = '+funding['after_distribution_and_interest_yuan']+' 元。',
                    '合并行含利息，不能当作纯分红。未计入其他投资收支或融资来源，不推定现金余额变化。',
                    '下期复核购建付款节奏与利息、股利分项；若支出错期，应撤回长期资金缺口判断。'])
        for key, cell in funding['evidence'].items():
            out.append(f"- p.{cell['page']} {cell['row']} {cell['yuan']} 元（{key}）")
    elif funding:
        out.append('本期现金覆盖未核实：'+funding['status']+' / '+funding['key'])
    for test in wb.get('sector_tests', []):
        out += ['## ' + test['question'], '']
        left, right, name = test['labels']
        if 'current' not in test:
            out += ['暂不计算，待核对 ' + '、'.join(test['current_blocked']), test['next_check'], '']
            continue
        out += [name + ' = ' + left + (' − ' if test['sign'] < 0 else ' + ') + right + '（元）', '']
        for key, label in [('current', '本期'), ('prior', '上年同期')]:
            if key in test:
                row = test[key]
                out.append(f"- {label}（{left} / {right} / {name}） " + ' / '.join(row['yuan'])
                           + '，原件页 ' + '、'.join(map(str, row['pages'])))
        if 'change' in test:
            out += [f"- {name}同比变动 {test['change']} 元。{left}贡献 {test['effects'][0]} 元，"
                    f"{right}贡献 {test['effects'][1]} 元。",
                    f"- 只固定{left}为上年同期值，{name}为 {test['hold_left']} 元。"
                    f"只固定{right}时为 {test['hold_right']} 元。两个情景不可相加。"]
        else:
            out.append('- 比较期未通过核验，不判断变动。待核对 ' + '、'.join(test['prior_blocked']))
        out += ['', test['boundary'], test['next_check'], '']
    if wb.get('research_route'):
        route = wb['research_route']
        out += [f"## 行业研究底稿（{route['route']}，不放行正式出版）", '']
        for c in route['checks']:
            if c['status'] == 'COMPUTED':
                value = c.get('yuan', c.get('value'))
                terms = c.get('terms') or c.get('numerator_terms', []) + c.get('denominator_terms', [])
                out.append(f"- {c['question']}：{value}" + ('（元）' if 'yuan' in c else '（比值）')
                           + '，原件页 ' + '、'.join(sorted({str(t[2]) for t in terms})))
            else:
                out.append(f"- {c['question']}：{c['disclosure']}")
        out += ['', '**未披露清单：** ' + ('；'.join(route['undisclosed']) or '无'), '']
    if wb.get('comparison_review'):
        review = wb['comparison_review']
        out += ['## 追溯调整逐项复核', '', '原件页码 ' + str(review['pages']),
                '已核主要指标 ' + ('、'.join({'rev': '营业收入', 'parent_net': '归母净利润',
                                        'cfo': '经营现金净额'}[k] for k in review['verified']) or '无'),
                f"另有 {len(review['unconfirmed'])} 个指标的比较基础待核。仅取本期，禁止同比或推导期初变化。详单见 JSON。", '']
    if wb.get('headline'):
        out += ['## 一、本期主要数字', '', '| 指标 | 本期（亿元） | 上年同期 | 变动 | 同比 |', '|---|---:|---:|---:|---:|']
        for r in wb['headline']:
            extra = f"（毛利率 {r['margin_pct']}%，{r['margin_change_pp']}pp）" if r.get('margin_pct') else ''
            g = f"{r['growth_pct']}%" if r.get('growth_pct') is not None else (r.get('sign_change') or '不适用')
            out.append(f"| {r['label']}{extra} | {r['current_yi']} | {r.get('prior_yi') or '—'} | {r.get('delta_yi') or '—'} | {g} |")
        out.append('')
    t = wb.get('tensions') or []
    if t:
        out += ['## 二、按重大性排序的研究张力（先读这里）', '']
        for i, x in enumerate(t, 1):
            base = {'parent': '归母净利润规模', 'revenue': '营业收入', 'assets': '总资产'}[x['materiality_base']]
            out += [f"### {i}. `{x['id']}` · {x['materiality']} · 影响 {yi(D(x['impact_yuan']))} 亿元"
                    f"（相当于{base}的 {x['impact_share_pct']}%）", '', x['headline'], '',
                    '- 竞争解释：' + '；'.join(x['competing_explanations']),
                    '- 回读证据：' + '、'.join(x['evidence_to_read']) + (
                        f"（线索页：{', '.join('p.' + str(p) for p in x['pages_to_read'])}）" if x.get('pages_to_read') else ''),
                    '- 可用候选图：' + '、'.join(x['suggested_candidates']),
                    '- 已核算式：' + '；'.join(f"{c['id']} = {yi(D(c['expected_yuan']))} 亿元" for c in x['calculations']), '']
    test = wb.get('competing_drivers', {})
    if test.get('status') == 'EXACT':
        label = '净利息收入' if test['target'] == 'nii' else '经营现金净额'
        out += [f"### {label}变动 {yi(D(test['change_yuan']))} 亿元，两期逐项闭合", '', test['boundary'], '']
        for row in test['rows']:
            out.append(f"- {row['label']}对变动的贡献 {yi(D(row['impact_yuan']))} 亿元，物理页 {row['pages']}")
        if test.get('after_credit_change'):
            net = D(test['after_credit_change']['expected_yuan'])
            out.append(f'- 净利息与信用减值损益两项变动合计 {yi(net)} 亿元，未计其他损益及税项。')
        out.append('')
    gaps = wb.get('profit_checks_yuan', {})
    if gaps and any(v is None or D(v) for v in gaps.values()):
        out += ['## 分段对账（披露小计减明细，元）', '',
                '每段由披露起点重算。未闭合或缺项时不画整条利润桥。',
                *[f"- {k} {v if v is not None else '缺可比源格'}" for k, v in gaps.items()], '']
    b = wb.get('profit_bridge')
    if b and b['closure'] == 'EXACT':
        out += ['## 三、归母净利润同比变动的逐行贡献', '',
                f"归母净利润变动 {b['parent_change_yi']} 亿元（同比 {(b['parent_growth_pct'] + '%') if b.get('parent_growth_pct') else '不适用'}），闭合状态 `{b['closure']}`。", '',
                '| 行项目 | 对归母的贡献（亿元） | 占变动绝对值 | 页 |', '|---|---:|---:|---:|']
        for r in b['items'][:12]:
            out.append(f"| {r['label']} | {r['impact_yi']} | {r.get('share_of_parent_change_pct') or '—'}% | {r.get('page') or ''} |")
        out += ['', b['note'], '']
    g = wb.get('gross_profit')
    if g:
        out += ['## 四、毛利：规模还是利润率', '',
                f"毛利 {g['current_yi']} 亿元（上年 {g['prior_yi']}），毛利率 {g['margin_pct']}%（{g['margin_change_pp']}pp）。"
                f"规模效应 {g['scale_effect_yi']} 亿元，利润率效应 {g['margin_effect_yi']} 亿元。", '', g['note'], '']
    s = wb.get('segments')
    if s:
        out += [f"## 五、业务经济性（维度：{s.get('axis')}）", '',
                '| 业务 | 收入（亿元） | 收入同比 | 收入占比 | 毛利（亿元） | 毛利变动 | 毛利占比 | 毛利率（变动pp） |',
                '|---|---:|---:|---:|---:|---:|---:|---:|']
        for r in s['rows']:
            out.append(f"| {r['label']} | {r['rev_yi']} | {(r['rev_growth_pct'] + '%') if r.get('rev_growth_pct') else '—'} | "
                       f"{r.get('rev_share_pct') or '—'}% | {r.get('gp_yi') or '—'} | {r.get('gp_delta_yi') or '—'} | "
                       f"{r.get('gp_share_pct') or '—'}% | {r.get('margin_pct') or '—'}%（{r.get('margin_change_pp') or '—'}） |")
        out += [''] + [f'- {f}' for f in s['flags']] + ['', s['note'], '']
    c = wb.get('cash') or {}
    if c:
        out += ['## 六、现金', '']
        if c.get('conversion'):
            out.append(f"- 经营现金/净利润：{c['conversion'].get('cfo_to_net_profit_pct') or '不定义'}%（上年同期 {c['conversion'].get('prior_cfo_to_net_profit_pct') or '不定义'}%）")
        if c.get('reinvestment'):
            out.append(f"- 经营现金−现金资本开支：{c['reinvestment']['cfo_minus_capex_yi']} 亿元（上年同期 {c['reinvestment']['prior_cfo_minus_capex_yi']}）；分析师定义")
        if c.get('collection'):
            out.append(f"- 销售收现/营业收入：{c['collection']['sales_cash_to_revenue_pct']}%（上年同期 {c['collection']['prior_sales_cash_to_revenue_pct']}%）")
        for r in c.get('reconciliation_top', []):
            out.append(f"- 补充资料调节项：{r['label']} {r['yi']} 亿元")
        out.append('')
    w = wb.get('working_capital')
    if w:
        out += ['## 七、营运资本（较年初，非同比）', '', '| 科目 | 期末 | 年初 | 变动 | 资金 |', '|---|---:|---:|---:|---|']
        for r in w['rows']:
            out.append(f"| {r['label']} | {r['current_yi']} | {r['year_start_yi']} | {r['change_yi']} | {'占用' if r['cash_effect'] == 'ABSORBS' else '提供' if r['cash_effect'] == 'RELEASES' else '—'} |")
        out += ['', w['note'], '']
    diag = wb.get('diagnostics')
    if diag:
        out += [f"## 资本回报与经营核查（本期 {diag['days']} 天）", '',
                '| 口径 | 本期 | 算式 | 原件物理页 |', '|---|---:|---|---|']
        for r in diag['rows']:
            v = r['value'] + r['unit'] if r['value'] is not None else '缺项或分母无效'
            out.append(f"| {r['label']} | {v} | {r['formula']} | {', '.join(map(str, r['pages']))} |")
        out += ['', diag['note'], '']
    q = wb.get('question_matrix')
    if q:
        out += ['## 八、八个问题的覆盖矩阵（作者逐项填 A 成图 / B 正文 / C 省略并写原因）', '']
        for r in q:
            out.append(f"- {r['id']} {r['question']} — 机器证据 {r['machine_evidence']}" + (f"；{r['note']}" if r.get('note') else ''))
        out.append('')
    out.append('独立财经判断：NOT_CHECKED。')
    return '\n'.join(out) + '\n'


def write(base, ledger, opportunities=None):
    wb = build(ledger, opportunities)
    from evidence_spread import folio
    issuer = ledger['issuer']
    now = issuer['fiscal_period']
    before = str(int(now[:4])-1) + now[4:]
    from comparison_basis import period_label
    charts = folio(wb.get('sector_tests', []), issuer.get('name') or issuer['code'], period_label(now), period_label(before), wb.get('bank_revenue'))
    dest = base / 'research-exhibits.html'
    if charts:
        dest.write_text(charts, encoding='utf-8')
    elif dest.is_file():
        dest.unlink()  # never carry a chart from an earlier comparable build
    (base / 'analysis-workbook.json').write_text(json.dumps(wb, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (base / 'analysis-workbook.md').write_text(markdown(wb), encoding='utf-8')
    if wb.get('tensions') is not None and not (base / 'research-brief.json').exists():
        draft = brief_draft(ledger, wb)
        (base / 'research-brief.draft.json').write_text(json.dumps(draft, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return wb


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--code', required=True)
    p.add_argument('--period')
    p.add_argument('--write', action='store_true', help='write analysis-workbook.json/.md and a brief draft into the dossier')
    a = p.parse_args(argv)
    import fin_intake as fi
    base = fi.folder(a.code, a.period)
    ledger = json.loads((base / 'source-ledger.json').read_text())
    opp = base / 'editorial-opportunities.json'
    opportunities = json.loads(opp.read_text()) if opp.is_file() else None
    if a.write:
        wb = write(base, ledger, opportunities)
        print('ANALYSIS_WORKBOOK_WRITTEN', base / 'analysis-workbook.md', 'leads', len(wb.get('tensions') or []),
              'high', len(material_ids(wb)))
    else:
        print(markdown(build(ledger, opportunities)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
