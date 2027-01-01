#!/usr/bin/env python3
"""EDITORIAL_V2 builder: AEI-style exhibits for any A-share source publication.

Commands (any issuer, any industry whose ledger uses the canonical keys of statement_extract):

  flowspec  write the income-flow stage definition (sources / stages / adjustments) for the V3 hero
            from canonical keys, closing every stage exactly; residuals become one explicit
            "其他营业收支" group of named terms, never a silent plug.
  findings  rank generic analytical findings (cost vs revenue, operating leverage, cash conversion,
            working-capital absorption, expense ratios, financing swing, impairment, NCI share,
            non-recurring share, segment divergence, leverage) with direction-checked sentences.

  numbers   print every computable growth / ratio / pp / balance change from the ledger, so the
            narrative is written against real directions (never "逐季提速" when a quarter fell).
  scaffold  write <folder>/v2-draft.json: data specs for kpi_board, growth_bars (P&L lines and every
            segment / region that has a prior-period cell), ratio_dumbbell (margins, cost ratios,
            segment gross margins), stock_delta (operating working-capital items), with TODO texts.
  apply     merge the authored draft into publication.json (design EDITORIAL_V2, glance, figure
            order, removals), every number as a quantified claim; update the editorial manifest
            (roles, hero after the KPI board, expanded titles) and the catalogue figure count.

Texts in the draft may use claim macros instead of numbers; `apply` turns them into audited
placeholders:  [g:rev]  growth %  [r:gm]  ratio %  [p:gm]  pp change  [y:parent_net]  亿元
[d:ar]  balance change 亿元 (signed).  Keys: ledger fact keys, or the built-in names gm / gp / op /
np / parent / opex3 / fin.  `apply` refuses any TODO, hand-typed decimal amount, or unknown macro.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import fin_intake as fi  # noqa: E402
import research_capabilities as rc  # noqa: E402
from comparison_basis import require_growth_base, require_pair
import research_evidence as ev  # noqa: E402

YI = D(100000000)
E = lambda k: [[k, 1]] if isinstance(k, str) else k
def diff(a, b): return E(a) + [[k, -c] for k, c in E(b)]
def prior(expr): return [[k + '_prior', c] for k, c in E(expr)]

# named expressions every industrial issuer has
NAMED = {'gm': ([['rev', 1], ['cogs', -1]], 'rev'), 'op': ('operating_profit', 'rev'), 'np': ('net_profit', 'rev'),
         'parent': ('parent_net', 'rev'), 'fin': ('finance', 'rev'),
         'opex3': ([['rd_expense', 1], ['admin', 1], ['selling', 1]], 'rev')}
GP = NAMED['gm'][0]
PL_LINES = [('营业收入', 'rev', False), ('营业成本', 'cogs', True), ('营业毛利', 'gp', False), ('销售费用', 'selling', True),
            ('管理费用', 'admin', True), ('研发费用', 'rd_expense', True), ('营业利润', 'operating_profit', False),
            ('归母净利润', 'parent_net', False), ('扣非归母净利润', 'adjusted_parent', False),
            ('销售商品收到的现金', 'sales_cash', False), ('经营现金净额', 'cfo', False)]
WC_ITEMS = [('应收账款', 'asset', 'ar'), ('应收票据', 'asset', 'notes_receivable'), ('应收款项融资', 'asset', 'receivable_financing'),
            ('合同资产', 'asset', 'contract_assets'), ('存货', 'asset', 'inventory'), ('预付款项', 'asset', 'prepayments'),
            ('应付账款', 'liability', 'ap'), ('应付票据', 'liability', 'notes_payable'), ('合同负债', 'liability', 'contract_liabilities')]
FIN_LINES = [('营业收入', 'rev', False), ('利息净收入', 'nii', False), ('手续费及佣金净收入', 'fee_net', False),
             ('保险服务收入', 'insurance_revenue', False), ('投资收益', 'investment_income', False), ('营业支出', 'opex_total', True),
             ('业务及管理费', 'admin_fin', True), ('营业利润', 'operating_profit', False), ('归母净利润', 'parent_net', False),
             ('经营现金净额', 'cfo', False)]
FIN_BS_ITEMS = [('发放贷款和垫款', 'asset', 'loans'), ('交易性金融资产', 'asset', 'trading_assets'), ('债权投资', 'asset', 'debt_investments'),
                ('其他债权投资', 'asset', 'other_debt_investments'), ('吸收存款', 'liability', 'deposits'),
                ('保险合同负债', 'liability', 'insurance_liabilities'), ('卖出回购金融资产款', 'liability', 'repo')]
REGION_WORDS = ('mainland', 'overseas', 'domestic', 'export', 'americas', 'europe', 'asia', 'north_america', 'southasia')


def load(code, period):
    base = fi.folder(code, period)
    pub = base / 'publication.json'
    return base, json.loads((base / 'source-ledger.json').read_text()), (
        json.loads(pub.read_text()) if pub.exists() else {'figures': []})


def val(facts, expr):
    return sum((D(facts[k]['yuan']) * c for k, c in E(expr)), D(0))


def has(facts, expr):
    return all(k in facts and k + '_prior' in facts for k, _ in E(expr))


def expr_of(key):
    return GP if key == 'gp' else NAMED[key][0] if key in NAMED else key


def segments(facts):
    """Segment / region revenue keys with a prior-period cell (skips totals main_/other_)."""
    out = []
    for k in facts:
        if (k.endswith('_rev') and k + '_prior' in facts and k != 'rev' and not k.startswith(('main_', 'other_rev', 'other_business'))
                and not re.match(r'q\d_', k)):  # q3_rev is a single quarter, not a segment
            out.append(k[:-4])
    return out


def labels(facts, s):
    lab = re.sub(r'[（(].*?[）)]', '', facts[s + '_rev']['label']).strip()
    changed = True
    while changed:  # strip stacked suffixes such as 南亚对外交易收入 -> 南亚
        changed = False
        for w in ('地区对外交易', '对外交易', '主营业务收入', '主营收入', '营业收入', '收入', '主营', '地区'):
            if lab.endswith(w) and len(lab) > len(w) + 1:
                lab, changed = lab[:-len(w)], True
    return lab


# ---------------------------------------------------------------- numbers
def cmd_numbers(a):
    _, ledger, _ = load(a.code, a.period)
    f = ledger['facts']
    pct = lambda x: f'{x:+.1f}%'
    print(f"== {ledger['issuer']['name']} {ledger['issuer']['fiscal_period']} vs {ledger['issuer']['comparative_period']}")
    def percent(numerator, denominator):
        return f'{numerator / denominator * 100:.2f}%' if denominator > 0 else '分母非正'

    lines = PL_LINES if rc.sector_of(ledger) == 'industrial' else [
        (f[k]['label'], k, False) for k in ('nii', 'fee_net', 'fin_interest_income',
        'fin_interest_expense', 'credit_impairment', 'operating_profit', 'parent_net') if k in f]
    for lab, k, _ in lines:
        e = expr_of(k)
        if not all(rc.pair_ok(ledger, key) for key, _ in E(e)):
            continue
        cur, pr = val(f, e), val(f, prior(e))
        growth = pct((cur / pr - 1) * 100) if pr > 0 else '上期≤0'
        share = ''
        if rc.pair_ok(ledger, 'rev'):
            share = '  占收入 ' + percent(cur, val(f, 'rev')) + ' ← 上期 ' + percent(pr, val(f, 'rev_prior'))
        print(f'  {lab:<10} {cur / YI:>10.2f}亿  上期 {pr / YI:>10.2f}亿  同比 {growth:>8}{share}')
    for s in segments(f):
        if not rc.pair_ok(ledger, s + '_rev'):
            continue
        cur, pr = val(f, s + '_rev'), val(f, s + '_rev_prior')
        gm = ''
        if rc.pair_ok(ledger, s + '_cost'):
            gm = '  毛利率 ' + percent(cur - val(f, s + '_cost'), cur) + ' ← ' + percent(pr - val(f, s + '_cost_prior'), pr)
        kind = '地区' if s.startswith(REGION_WORDS) else '分部'
        print(f'  [{kind}] {labels(f, s):<12} {cur / YI:>10.2f}亿  同比 {pct((cur / pr - 1) * 100) if pr > 0 else "上期≤0":>8}{gm}')
    for lab, side, k in WC_ITEMS:
        if rc.pair_ok(ledger, k, 'stock'):
            d = val(f, k) - val(f, k + '_prior')
            print(f'  [余额] {lab:<8} {val(f, k) / YI:>9.2f}亿  较{f[k + "_prior"]["period"]} {d / YI:+.2f}亿  ')


# ---------------------------------------------------------------- scaffold
TODO = 'TODO'


def text_block(**extra):
    return dict(question='TODO？', takeaway=TODO, trend=TODO, analysis=TODO, counter=TODO, **extra)


def offline_figures(ledger, plan):
    """Start from sector-specific relationships that the current PDF can support."""
    facts, issuer = ledger['facts'], ledger['issuer']
    bank = plan['sector_route'] == 'bank'
    periods = [issuer['comparative_period'], issuer['fiscal_period']]
    flow = [('净利息收入', 'nii'), ('手续费及佣金净收入', 'fee_net'), ('信用减值损益', 'credit_impairment'),
            ('营业收入', 'rev'), ('归母净利润', 'parent_net')] if bank else [
            ('营业收入', 'rev'), ('营业成本', 'cogs'), ('归母净利润', 'parent_net'), ('经营现金净额', 'cfo')]
    stock = [('发放贷款及垫款账面额', 'loans'), ('吸收存款账面额', 'deposits')] if bank else [
             ('应收账款', 'ar'), ('存货', 'inventory')]
    figures = []
    for ident, label, metrics, kind in (('performance', '损益与盈利', flow, 'flow'),
                                       ('balances', '期末余额', stock, 'stock')):
        pairs = [[name, key + '_prior', key] for name, key in metrics if rc.pair_ok(ledger, key, kind)]
        if not pairs:
            continue
        comparison_periods = periods
        if kind == 'stock':
            _, previous, current = pairs[0]
            comparison_periods = [facts[previous]['period'], facts[current]['period']]
        if any(facts[previous].get('disclosure_version') == 'restated' for _, previous, _ in pairs):
            # On a mixed chart, the prior labels are metric-local. Keep different bases in distinct exhibits.
            figures.extend(dict(id=ident + '-' + key.replace('_', '-'), family='comparison', nav=name,
                                eyebrow='两期对照', periods=[
                                    comparison_periods[0] + ('（重述后）' if facts[previous].get('disclosure_version') == 'restated' else ''),
                                    comparison_periods[1]], pairs=[[name, previous, key]], **text_block())
                           for name, previous, key in pairs)
        else:
            figures.append(dict(id=ident, family='comparison', nav=label, eyebrow='两期对照',
                                periods=comparison_periods, pairs=pairs, **text_block()))
    if bank and all(key in facts for key in ('fin_interest_income', 'fin_interest_expense', 'nii')):
        if val(facts, diff('fin_interest_income', 'fin_interest_expense')) == val(facts, 'nii'):
            figures.append(dict(id='interest-formation', family='signed_bridge', nav='净利息形成',
                                eyebrow='利息收支', rows=[
                                    ['利息收入', 'fin_interest_income', 'start'],
                                    ['利息支出', [['fin_interest_expense', -1]], 'step'],
                                    ['净利息收入', 'nii', 'total']], **text_block()))
    sys.path.insert(0, str(ROOT / 'research/shared'))
    from mechanism_exhibits import candidates
    for figure in candidates(ledger, plan['sector_route']):
        figures.append({**text_block(), **figure})
    return figures


def resolve_candidate(figure, candidates):
    candidate_id = figure.get('from_candidate')
    if candidate_id is None:
        return dict(figure)
    if candidate_id not in candidates:
        raise ValueError('EXHIBIT_EVIDENCE_UNAVAILABLE ' + str(candidate_id))
    # Source operands and presentation groups come from the current ledger.
    # An author can choose the visual, its name, placement and interpretation.
    editable = {'id', 'nav', 'chapter', 'eyebrow', 'question', 'takeaway', 'analysis',
                'trend', 'counter', 'identity', 'from_candidate', 'adaptive_layout', 'gain_key'}  # presentation-only opt-ins
    if figure.keys() - editable:
        raise ValueError('EXHIBIT_SOURCE_OVERRIDE ' + str(candidate_id))
    resolved = {k: v for k, v in candidates[candidate_id].items() if v not in (TODO, 'TODO？')}
    resolved.update({k: v for k, v in figure.items() if k != 'from_candidate'})
    return resolved


def offline_draft(ledger, plan):
    figures = offline_figures(ledger, plan)
    from mechanism_exhibits import required_industrial_exhibits
    required = required_industrial_exhibits(figures) if plan['sector_route'] == 'industrial' else []
    return {
        'required_relationships': [f['id'] for f in required],
        'generation_scope': 'EDITORIAL_AUTHORING_CANDIDATE',
        'capability_plan': plan,
        'article': {
            'title': TODO, 'deck': TODO, 'thesis': {'title': TODO, 'body': TODO},
            'metrics': [], 'essays': [], 'notes': [], 'accounting_identities': [],
        },
        'glance': [], 'figure_candidates': figures,
        'new_figures': [], 'order': [], 'roles': {},
    }


def cmd_scaffold(a):
    base, ledger, story = load(a.code, a.period)
    plan = rc.assess(ledger)
    source_probe = bool(getattr(a, 'source_probe', False))
    if not source_probe:
        rc.require_editorial_v2(ledger)  # inspect sector/period BEFORE depending on any publication
    if ledger['issuer'].get('offline_candidate') and not source_probe:
        draft = offline_draft(ledger, plan)
        out = Path(a.out) if a.out else base / 'v2-draft.json'
        out.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + '\n')
        print('V2_DRAFT_WRITTEN', out, 'candidate_figures', len(draft['figure_candidates']),
              'Read the material notes and research brief before selecting order and primary figure.')
        return
    f = ledger['facts']
    names = ledger['issuer'].get('period_names', {})
    periods = [names.get(ledger['issuer']['comparative_period'], ledger['issuer']['comparative_period']),
               names.get(ledger['issuer']['fiscal_period'], ledger['issuer']['fiscal_period'])]
    general = has(f, 'cogs')  # 一般企业格式; financial formats have no 营业成本 / gross margin
    tiles = [dict(label='营业收入', kind='money', value='rev', prior='rev_prior')]
    tiles.append(dict(label='毛利率', kind='ratio', num=GP, den='rev', prior_num=prior(GP), prior_den='rev_prior') if general else
                 dict(label='营业利润率', kind='ratio', num='operating_profit', den='rev', prior_num='operating_profit_prior', prior_den='rev_prior'))
    tiles.append(dict(label='归母净利润', kind='money', value='parent_net', prior='parent_net_prior'))
    for lab, k in (('经营现金净额', 'cfo'), ('销售商品收到的现金', 'sales_cash'), ('扣非归母净利润', 'adjusted_parent')):
        if has(f, k) and len(tiles) < 5 and (source_probe or rc.pair_ok(ledger, k)):
            tiles.append(dict(label=lab, kind='money', value=k, prior=k + '_prior'))
    for lab, side, k in WC_ITEMS:
        if side == 'asset' and has(f, k) and len(tiles) < 6 and (
                source_probe or rc.pair_ok(ledger, k, 'stock')):
            tiles.append(dict(label=lab + '（期末余额）', kind='money', value=k, prior=k + '_prior', delta_label='较年初',
                              prior_period=f[k + '_prior']['period'], lower_is_better=True))
    segs = [s for s in segments(f) if rc.pair_ok(ledger, s + '_rev')] if not source_probe else segments(f)
    lines = PL_LINES if general else FIN_LINES
    pairs = [[lab, prior(expr_of(k)) if k == 'gp' else k + '_prior', expr_of(k)] + ([{'lower_is_better': True}] if low else [])
             for lab, k, low in lines if has(f, expr_of(k)) and val(f, prior(expr_of(k))) > 0
             and (source_probe or all(rc.pair_ok(ledger, key) for key, _ in E(expr_of(k))))
             and k not in ('adjusted_parent',)][:8]
    seg_pairs = [[labels(f, s), s + '_rev_prior', s + '_rev'] for s in segs if val(f, s + '_rev_prior') > 0][:8]
    rows = [dict(label='毛利率', num=GP, den='rev', prior_num=prior(GP), prior_den='rev_prior')] if general else []
    for lab, k in (('营业利润率', 'operating_profit'), ('归母净利率', 'parent_net')):
        rows.append(dict(label=lab, num=k, den='rev', prior_num=k + '_prior', prior_den='rev_prior'))
    for s in segs:
        if s + '_cost' in f and s + '_cost_prior' in f and len(rows) < 6 and (
                source_probe or rc.pair_ok(ledger, s + '_cost')):
            rows.insert(1, dict(label=labels(f, s) + '毛利率', num=[[s + '_rev', 1], [s + '_cost', -1]], den=s + '_rev',
                                prior_num=[[s + '_rev_prior', 1], [s + '_cost_prior', -1]], prior_den=s + '_rev_prior'))
    for lab, k in (('研发费用率', 'rd_expense'), ('销售费用率', 'selling'), ('管理费用率', 'admin')):
        if has(f, k) and len(rows) < 7 and val(f, k) >= 0 and val(f, k + '_prior') >= 0 and (
                source_probe or rc.pair_ok(ledger, k)):
            rows.append(dict(label=lab, num=k, den='rev', prior_num=k + '_prior', prior_den='rev_prior', lower_is_better=True))
    # a dumbbell shows non-negative ratios only (loss makers: margins below zero go to the bridge instead)
    rows = [r for r in rows if val(f, r['num']) >= 0 and val(f, r['prior_num']) >= 0 and val(f, E(r['den'])) > 0 and val(f, E(r['prior_den'])) > 0]
    items = [[lab, side, k + '_prior', k] for lab, side, k in (WC_ITEMS if general else FIN_BS_ITEMS)
             if has(f, k) and (source_probe or rc.pair_ok(ledger, k, 'stock'))]
    dates = sorted({f[k[2]]['period'] for k in items} | {f[k[3]]['period'] for k in items}) if items else []
    draft = {
        'capability_plan': plan,  # evidence-candidate only; source, human and graphics audits remain separate
        'generation_scope': 'SOURCE_DIAGNOSTIC_ONLY_NOT_FOR_PUBLICATION' if source_probe else 'EDITORIAL_AUTHORING_CANDIDATE',
        'glance': [TODO] * 6,
        'new_figures': [
            dict(id='glance', family='kpi_board', nav='本期一览', eyebrow='AT A GLANCE', periods=periods, tiles=tiles,
                 adaptive_layout='KPI_TILE_WRAP_V2',
                 chapter=dict(kicker='01 / 本期一览', title=TODO, summary=TODO), **text_block()),
            dict(id='growth', family='growth_bars', nav='增速对比', eyebrow='GROWTH', periods=periods,
                 pairs=(seg_pairs + pairs)[:8] if seg_pairs else pairs, chapter=dict(kicker='02 / 增长与盈利', title=TODO, summary=TODO), **text_block()),
            dict(id='margins', family='ratio_dumbbell', nav='利润率', eyebrow='MARGINS & COST RATIOS', periods=periods, rows=rows, **text_block()),
            dict(id='stock-delta', family='stock_delta', nav='资本占用', eyebrow='WHERE THE CASH WENT', dates=dates, items=items,
                 chapter=dict(kicker='03 / 现金与资本', title=TODO, summary=TODO), **text_block()),
        ],
        'order': ['glance', 'growth', 'margins'] + [x['id'] for x in story['figures']][:0] + ['stock-delta'] + [x['id'] for x in story['figures']],
        'remove': [x['id'] for x in story['figures'] if x['id'] in ('working-capital',)],
        'roles': {'glance': 'secondary', 'growth': 'secondary', 'margins': 'secondary', 'stock-delta': 'secondary'},
        'existing_chapters': {},
        'notes': 'Edit texts; reorder `order` (references may sit anywhere, they move to the reconciliation layer); '
                 'keep at most 2 signed bridges in the body (set others to reference in `roles`); macros: [g:key] [r:key] [p:key] [y:key] [d:key].',
    }
    if not source_probe:
        qualified = {v['family'] for v in plan['visual_candidates']
                     if v['status'] == 'ELIGIBLE_PENDING_SOURCE_AND_VISUAL_AUDIT'}
        # Do not manufacture source-limited chart types just to satisfy EDITORIAL_V2's
        # historical variety quota. Missing evidence must remain an explicit omission.
        rejected = [x for x in draft['new_figures'] if x['family'] not in qualified]
        dropped_ids = {x['id'] for x in rejected}
        draft['omitted_for_evidence'] = [
            {'id': x['id'], 'family': x['family'], 'reason': next(
                (v['rationale'] for v in plan['visual_candidates'] if v['family'] == x['family']),
                'No admissible exhibit capability')} for x in rejected]
        draft['new_figures'] = [x for x in draft['new_figures'] if x['id'] not in dropped_ids]
        draft['order'] = [i for i in draft['order'] if i not in dropped_ids]
        draft['roles'] = {k: v for k, v in draft['roles'].items() if k not in dropped_ids}
    out = Path(a.out) if getattr(a, 'out', None) else base / 'v2-draft.json'
    out.write_text(json.dumps(draft, ensure_ascii=False, indent=1) + '\n')
    print('V2_DRAFT_WRITTEN', out, 'figures', len(draft['new_figures']), 'segments', len(segs), 'wc', len(items))


# ---------------------------------------------------------------- flowspec (V3 income flow, general format)
OP_GROUPS = [('销售及管理费用', [['selling', -1], ['admin', -1]]), ('研发费用', [['rd_expense', -1]]), ('财务净损益', [['finance', -1]]),
             ('税金及附加', [['tax_surcharge', -1]]), ('投资及公允价值损益', [['investment_income', 1], ['fair_value', 1], ['fx_gain', 1], ['hedge_gain', 1]]),
             ('信用及资产减值', [['credit_impairment', 1], ['asset_impairment', 1]]), ('其他收益及处置', [['other_income', 1], ['asset_disposal', 1]])]


# lines that 营业总收入 / 营业总成本 carry besides 营业收入 and the standard costs (finance subsidiaries, insurers)
FIN_BLOCK = [['fin_interest_income', 1], ['fee_income', 1], ['earned_premium', 1], ['fin_interest_expense', -1], ['fee_expense', -1],
             ['surrender', -1], ['claims_net', -1], ['reserve_net', -1], ['policy_dividend', -1], ['reinsurance_cost', -1]]


def flow_stages(facts):
    """Six closed stages from canonical keys. Raises when the statement is not in the general format."""
    for k in ('rev', 'cogs', 'operating_profit', 'pretax', 'net_profit', 'parent_net'):
        if k not in facts:
            raise SystemExit(f'FLOWSPEC_NEEDS_{k}: income flow V3 is defined for the 一般企业 format; financial formats use signed bridges')
    present = lambda terms: [[k, c] for k, c in terms if k in facts]
    groups = [{'label': lab, 'terms': present(t)} for lab, t in OP_GROUPS if present(t)]
    gross = val(facts, GP)
    residual = val(facts, 'operating_profit') - gross - sum((val(facts, g['terms']) for g in groups), D(0))
    if residual:
        # 营业总收入 / 营业总成本 also hold a finance subsidiary's or insurer's own lines: name them term by term
        extra = [[k, c] for k, c in FIN_BLOCK if k in facts]
        if extra:
            groups.append({'label': '金融及其他营业收支', 'terms': extra})
        left = val(facts, 'operating_profit') - gross - sum((val(facts, g['terms']) for g in groups), D(0))
        if left:
            raise SystemExit(f'FLOWSPEC_OPERATING_RESIDUAL {left}: run fin_intake auto and map the missing line items')
    pre = [[k, c] for k, c in (('operating_profit', 1), ('nonop_income', 1), ('nonop_expense', -1)) if k in facts]
    if val(facts, pre) != val(facts, 'pretax'):
        raise SystemExit('FLOWSPEC_STAGE_NOT_CLOSED pretax')
    stages = [
        {'id': 'revenue', 'label': '营业收入', 'terms': [['rev', 1]], 'adjustments': []},
        {'id': 'gross', 'label': '营业毛利', 'terms': GP, 'adjustments': [{'label': '营业成本', 'terms': [['cogs', -1]]}]},
        {'id': 'operating', 'label': '营业利润', 'terms': [['operating_profit', 1]], 'adjustments': groups},
        {'id': 'pretax', 'label': '税前利润', 'terms': pre, 'adjustments': [{'label': l, 'terms': [[k, c]]} for l, k, c in (('营业外收益', 'nonop_income', 1), ('营业外支出', 'nonop_expense', -1)) if k in facts]},
        {'id': 'net', 'label': '合并净利润', 'terms': [['net_profit', 1]], 'adjustments': [{'label': '所得税费用', 'terms': [['income_tax', -1]]}]},
        {'id': 'parent', 'label': '归母净利润', 'terms': [['parent_net', 1]], 'adjustments': [{'label': '少数股东归属调整', 'terms': [['nci', -1]]}] if 'nci' in facts else []},
    ]
    for prev, st in zip(stages, stages[1:]):
        left = val(facts, st['terms']) - val(facts, prev['terms']) - sum((val(facts, a['terms']) for a in st['adjustments']), D(0))
        if left:
            raise SystemExit('FLOWSPEC_STAGE_NOT_CLOSED ' + st['id'])
    return stages


def income_bridge(facts, convention='expenses_positive'):
    """Fallback when the V3 income flow is refused (financial formats, losses, gains larger than the
    carried profit): one signed bridge from 营业收入 to 归母净利润 built from canonical keys, closed exactly."""
    d = lambda k: [[k, -1]]  # canonical ledger: expenses positive (statement_extract normalises at intake)
    rows = [['营业收入', 'rev', 'start']]
    if 'cogs' in facts:
        rows.append(['营业成本', d('cogs'), 'step'])
        for g in flow_stages_groups(facts):
            rows.append([g['label'], g['terms'], 'step'])
    elif 'opex_total' in facts:
        rows.append(['营业支出', d('opex_total'), 'step'])
    def checkpoint(key):
        subtotal = val(facts, 'rev') + sum((val(facts, row[1]) for row in rows[1:]), D(0))
        if key not in facts or val(facts, key) != subtotal:
            raise SystemExit('INCOME_BRIDGE_NOT_CLOSED ' + key)

    checkpoint('operating_profit')
    for lab, k, sign in (('营业外收入', 'nonop_income', 1), ('营业外支出', 'nonop_expense', -1), ('所得税费用', 'income_tax', -1)):
        if k == 'income_tax':
            checkpoint('pretax')
        if k in facts:
            rows.append([lab, [[k, 1]] if sign > 0 else d(k), 'step'])
    checkpoint('net_profit')
    if 'nci' in facts:  # an attribution, not an expense line: always subtracted as printed
        rows.append(['少数股东损益', [['nci', -1]], 'step'])
    rows.append(['归母净利润', 'parent_net', 'total'])
    total = val(facts, 'rev') + sum((val(facts, r[1]) for r in rows[1:-1]), D(0))
    if total != val(facts, 'parent_net'):
        raise SystemExit(f'INCOME_BRIDGE_NOT_CLOSED residual {val(facts, "parent_net") - total}: map the missing line items (fin_intake auto)')
    return rows


def flow_stages_groups(facts):
    present = lambda terms: [[k, c] for k, c in terms if k in facts]
    groups = [{'label': lab, 'terms': present(t)} for lab, t in OP_GROUPS if present(t)]
    gross = val(facts, GP)
    if val(facts, 'operating_profit') - gross - sum((val(facts, g['terms']) for g in groups), D(0)):
        extra = [[k, c] for k, c in FIN_BLOCK if k in facts]
        if extra:
            groups.append({'label': '金融及其他营业收支', 'terms': extra})
    return groups


def cmd_flowspec(a):
    base, ledger, story = load(a.code, a.period)
    f = ledger['facts']
    stages = flow_stages(f)
    segs = [s for s in ledger.get('segments', []) if s.get('revenue')] if ledger.get('segments') else []
    sources = [{'label': s['label'], 'terms': [[s['revenue'], 1]]} for s in segs] or [{'label': '营业收入', 'terms': [['rev', 1]]}]
    spec = {'sources': sources, 'stages': stages,
            'editorial': {'primary_question': 'TODO？', 'income_basis': 'TODO', 'takeaway': 'TODO', 'counter': 'TODO',
                          'layout': 'INCOME_FLOW_V3', 'hero_position': 'after_first'},
            'figure_roles': {x['id']: {'role': 'secondary', 'rationale': 'TODO'} for x in story['figures']}, 'topics': []}
    out = Path(a.out) if a.out else base / 'editorial-spec.json'
    if out.exists() and not a.out:
        old = json.loads(out.read_text())
        old['stages'] = stages
        spec = old
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=1) + '\n')
    print('FLOWSPEC_WRITTEN', out, 'operating groups', len(stages[2]['adjustments']))


# ---------------------------------------------------------------- findings (generic analysis rules)
def growth_of(f, e):
    cur, pr = val(f, e), val(f, prior(e))
    return (cur / pr - 1) * 100 if pr > 0 else None


def ratio_pp(f, num, den='rev'):
    if not (has(f, num) and has(f, den)) or not val(f, den) or not val(f, prior(den)):
        return None
    return (val(f, num) / val(f, den) - val(f, prior(num)) / val(f, prior(den))) * 100


def findings(f):
    """Generic, industry-neutral rules. Each finding: id, score (materiality), and a sentence with macros
    whose direction words are chosen from the measured sign (so `apply` re-checks and audits them)."""
    out = []
    add = lambda i, score, text: out.append({'id': i, 'score': round(float(score), 2), 'text': text})
    up = lambda x, a='上升', b='下降': a if x > 0 else b
    gr = growth_of(f, 'rev') if has(f, 'rev') else None
    gc = growth_of(f, 'cogs') if has(f, 'cogs') else None
    if gr is not None and gc is not None:
        pp = ratio_pp(f, GP)
        # The publication renders pp to two decimals: never claim a 0.00pp decline.
        if pp is not None and abs(pp) >= D('0.005'):
            add('cost_vs_revenue', abs(gc - gr), f"营业收入同比[g:rev]%，营业成本同比[g:cogs]%，毛利率{up(pp)}[P:gm]个百分点。")
    go = growth_of(f, 'operating_profit') if has(f, 'operating_profit') else None
    if gr is not None and go is not None and abs(go - gr) >= D('0.01'):
        if gr > 0:
            tail = '营业利润同比增速高于收入，原因仍需核对费用及非经营项目' if go > gr else '营业利润同比增速低于收入，需核对成本、费用及减值'
        elif gr < 0:
            if go > 0:
                tail = '收入同比下降而营业利润增长，需核对非主营、费用及减值项目'
            elif go == 0:
                tail = '收入同比下降而营业利润基本持平'
            else:
                tail = '两者同比均下降，营业利润降幅更大' if go < gr else '两者同比均下降，营业利润降幅较小'
        else:
            tail = '收入同比持平而营业利润增长' if go > 0 else '收入同比持平而营业利润下降'
        add('operating_leverage', abs(go - gr) / 2, f"营业利润同比[g:operating_profit]%，营业收入同比[g:rev]%：{tail}。")
    if has(f, 'cfo') and has(f, 'net_profit') and val(f, 'net_profit') > 0 and val(f, 'net_profit_prior') > 0:
        cur, pr = val(f, 'cfo') / val(f, 'net_profit') * 100, val(f, 'cfo_prior') / val(f, 'net_profit_prior') * 100
        # A sub-0.01pp difference cannot justify a direction when both ratios print to two decimals.
        if abs(cur - pr) >= D('0.01'):
            add('cash_conversion', abs(cur - pr) / 5, f"经营现金净额相当于净利润的[r:cfo_np]%（上年同期[r:cfo_np_p]%），利润的现金含量{up(cur - pr, '提高', '下降')}。")
    # Balance-sheet comparisons are end-date vs previous year-end snapshots, not Y/Y
    # flow growth. Never rank or narrate an AR-vs-revenue "growth gap" across these bases.
    if has(f, 'ar') and val(f, 'ar_prior') > 0:
        ga = (val(f, 'ar') / val(f, 'ar_prior') - 1) * 100
        if ga and abs(val(f, 'ar') - val(f, 'ar_prior')) > YI / 200:
            add('receivables', abs(ga) / 4,
                f"应收账款较年初{up(ga, '增加', '减少')}[D:ar]亿元；余额变化本身不能证明回款效率改善或恶化，需结合账龄、销售收现及可比期间收入核验。")
    if has(f, 'inventory') and val(f, 'inventory_prior') > 0:
        gi = (val(f, 'inventory') / val(f, 'inventory_prior') - 1) * 100
        if gi and abs(val(f, 'inventory') - val(f, 'inventory_prior')) > YI / 200:
            add('inventory', abs(gi) / 4,
                f"存货较年初{up(gi, '增加', '减少')}[D:inventory]亿元；余额变化本身不能证明备货或去库存原因，需结合存货构成、跌价准备及周转核验。")
    for k, lab in (('selling', '销售费用率'), ('admin', '管理费用率'), ('rd_expense', '研发费用率')):
        pp = ratio_pp(f, k)
        if pp is not None and abs(pp) >= 0.3:
            add('ratio_' + k, abs(pp), f"{lab}{up(pp)}[P:{k}]个百分点。")
    if has(f, 'finance') and val(f, 'finance') * val(f, 'finance_prior') < 0:
        add('finance_swing', abs(ratio_pp(f, 'finance') or 0), f"财务费用由上年同期的{'净收益转为净支出' if val(f, 'finance') > 0 else '净支出转为净收益'}，本期为[y:finance]亿元。")
    imp = [k for k in ('credit_impairment', 'asset_impairment') if has(f, k)]
    if imp and has(f, 'rev') and val(f, 'rev') > 0:
        cur = sum(val(f, k) for k in imp); pr = sum(val(f, k + '_prior') for k in imp)
        if cur < pr:
            add('impairment', abs(cur - pr) / val(f, 'rev') * 100, '信用及资产减值损失合计比上年同期增加。')
    if has(f, 'nci') and has(f, 'net_profit') and val(f, 'net_profit') > 0:
        share = val(f, 'nci') / val(f, 'net_profit') * 100
        if share >= 10:
            add('nci_share', share / 5, '少数股东损益占净利润的[r:nci_np]%，归母利润明显低于合并利润。')
    if has(f, 'adjusted_parent') and has(f, 'parent_net') and val(f, 'parent_net') > 0:
        gap = (val(f, 'parent_net') - val(f, 'adjusted_parent')) / val(f, 'parent_net') * 100
        if abs(gap) >= 5:
            tail = ('；扣非同比[g:adjusted_parent]%，归母同比[g:parent_net]%。'
                    if val(f, 'adjusted_parent_prior') > 0 and val(f, 'parent_net_prior') > 0
                    else '；比较期利润基数非正，常规同比增速不适用。')
            add('nonrecurring', abs(gap) / 3,
                f"非经常性损益使归母净利润{'高于' if gap > 0 else '低于'}扣非利润{tail}")
    if has(f, 'liabilities') and has(f, 'assets') and min(val(f, 'assets'), val(f, 'assets_prior')) > 0:
        pp = (val(f, 'liabilities') / val(f, 'assets') - val(f, 'liabilities_prior') / val(f, 'assets_prior')) * 100
        if abs(pp) >= 1:
            add('leverage', abs(pp), f"资产负债率较年初{up(pp)}[P:leverage]个百分点。")
    segs = [s for s in segments(f) if not s.startswith(REGION_WORDS) and val(f, s + '_rev_prior') > 0]
    if len(segs) >= 2:
        gs = sorted(((growth_of(f, s + '_rev'), s) for s in segs), key=lambda x: x[0])
        if gs[-1][0] - gs[0][0] >= 5:
            add('segment_divergence', (gs[-1][0] - gs[0][0]) / 3, f"{labels(f, gs[-1][1])}同比[g:{gs[-1][1]}_rev]%，{labels(f, gs[0][1])}同比[g:{gs[0][1]}_rev]%，分部走势分化。")
    return sorted(out, key=lambda x: -x['score'])


def cmd_findings(a):
    _, ledger, story = load(a.code, a.period)
    if rc.sector_of(ledger) == 'bank' and ledger['issuer'].get('offline_candidate'):
        plan = rc.require_editorial_v2(ledger)
        sys.path.insert(0, str(ROOT / 'research/shared'))
        from mechanism_exhibits import candidates
        from source_publication import cited, volume_rate_rows
        for fig in candidates(ledger, plan['sector_route']):
            if fig['family'] == 'volume_rate':
                print(fig['question'], '（本报告期间，元）')
                for label, amount, _, _ in volume_rate_rows(ledger, fig):
                    print(' ', label, amount)
                print('  原件物理页', sorted({ledger['facts'][k]['page'] for k in cited(fig)}))
        return
    if rc.sector_of(ledger) != 'industrial':
        print('SECTOR_RESEARCH_ADAPTER_REQUIRED ' + rc.sector_of(ledger) + ': generic industrial findings refused')
        return
    C = Claims({'quantified_claims': {}}, ledger['facts'])
    sys.path.insert(0, str(ROOT / 'research' / 'shared'))
    from source_publication import expand_claims  # noqa: E402
    for x in findings(ledger['facts']):
        shown = expand_claims({'quantified_claims': C.c, 'p': C.expand(x['text'])}, ledger)['p']
        print(f"[{x['score']:6.2f}] {x['id']:<20} {shown}\n{'':29}{x['text']}")


# ---------------------------------------------------------------- apply
MACRO = re.compile(r'\[([grpydGPD]):([a-z0-9_]+)\]')  # upper case = absolute value, for use after a direction word


class Claims:
    def __init__(self, story, facts, ledger=None):
        self.c, self.f = story.setdefault('quantified_claims', {}), facts
        self.ledger = ledger

    def _put(self, name, spec):
        if name in self.c and self.c[name] != spec:
            raise SystemExit('V2_CLAIM_NAME_CLASH ' + name)
        self.c[name] = spec
        return '{{' + name + '}}'

    def _num_den(self, key):
        special = {'cfo_np': ('cfo', 'net_profit'), 'nci_np': ('nci', 'net_profit'), 'leverage': ('liabilities', 'assets')}
        if key.endswith('_p') and key[:-2] in special:  # prior-period version of a ratio
            n, d = special[key[:-2]]
            return prior(n), prior(d)
        if key in special:
            return special[key]
        if key in NAMED:
            return NAMED[key]
        if key.endswith('_gm'):
            s = key[:-3]
            return [[s + '_rev', 1], [s + '_cost', -1]], s + '_rev'
        return key, 'rev'

    def macro(self, kind, key):
        if kind in 'GPD':  # magnitude after a direction word (上升/下降): same formula, absolute value
            name = self.macro(kind.lower(), key)[2:-2]
            spec = {k: v for k, v in self.c[name].items() if k != 'signed'}
            spec['absolute'] = True
            return self._put(name + '_abs', spec)
        if kind == 'g':
            e = GP if key == 'gm' else expr_of(key)
            self._need(e)
            if val(self.f, prior(e)) <= 0:
                raise SystemExit('V2_GROWTH_NONPOSITIVE_COMPARATIVE ' + key)
            if self.ledger:
                require_growth_base(val(self.f, prior(e)), key)
            return self._put('v2g_' + key, {'expression': diff(e, prior(e)), 'denominator': prior(e), 'scale': '1', 'multiplier': '100', 'decimals': 2, 'signed': True})
        if kind == 'y':
            e = expr_of(key)
            return self._put('v2y_' + key, {'expression': E(e), 'scale': '100000000', 'decimals': 2})
        if kind == 'd':
            self._need(key)
            return self._put('v2d_' + key, {'expression': diff(key, key + '_prior'), 'scale': '100000000', 'decimals': 2, 'signed': True})
        num, den = self._num_den(key)
        if kind == 'r':
            return self._put('v2r_' + key, {'expression': E(num), 'denominator': E(den), 'scale': '1', 'multiplier': '100', 'decimals': 2})
        base = 'v2b_' + key
        self._need(num); self._need(den)
        self.c[base] = {'expression': prior(num), 'denominator': prior(den), 'scale': '1', 'multiplier': '100', 'decimals': 2}
        return self._put('v2p_' + key, {'expression': E(num), 'denominator': E(den), 'less': base, 'scale': '1', 'multiplier': '100', 'decimals': 2, 'signed': True})

    def _need(self, e):
        for k, _ in E(e):
            if k not in self.f or k + '_prior' not in self.f:
                raise SystemExit(f'V2_MACRO_NEEDS_PRIOR_CELL {k}')
            if self.ledger:
                require_pair(self.ledger, k, k + '_prior')

    UP = re.compile(r'(增长|增加|上升|提高|扩大|改善|回升|提速|加速)[^，。；、]{0,6}$')
    DOWN = re.compile(r'(下降|减少|下滑|降低|收缩|恶化|放缓|回落)[^，。；、]{0,6}$')

    def direction_check(self, text):
        """A direction word right before a signed macro must agree with the measured sign."""
        for m in MACRO.finditer(text):
            kind, key = m.groups()
            if kind.lower() not in 'gpd':
                continue
            head = text[:m.start()]
            name = self.macro(kind.lower(), key)[2:-2]
            spec = self.c[name]
            sys.path.insert(0, str(ROOT / 'research' / 'shared'))
            from source_publication import expand_claims  # noqa: E402
            shown = expand_claims({'quantified_claims': self.c, 'p': '{{' + name + '}}'}, {'facts': self.f, 'issuer': {}, 'source': {}})['p']
            neg = shown.startswith('-')
            up, down = self.UP.search(head), self.DOWN.search(head)
            if kind.isupper() and not (up or down):
                raise SystemExit(f'V2_ABSOLUTE_MACRO_NEEDS_DIRECTION_WORD: “{head[-12:]}{m.group(0)}”')
            if (up or down) and shown.lstrip('+-') in ('0.00', '0.0', '0'):
                raise SystemExit(f'V2_DIRECTION_ROUNDS_TO_ZERO: “{head[-12:]}{m.group(0)}”')
            if (up and neg) or (down and not neg):
                raise SystemExit(f'V2_DIRECTION_CONTRADICTS_DATA: “{head[-12:]}{m.group(0)}” but the value is {shown}')

    def expand(self, text):
        if TODO in text:
            raise SystemExit('V2_DRAFT_HAS_TODO: ' + text[:60])
        if re.search(r'[0-9]+\.[0-9]+\s*(亿|%|万)', MACRO.sub('', text)):
            raise SystemExit('V2_DRAFT_HAND_TYPED_NUMBER: ' + text[:80])
        self.direction_check(text)
        return MACRO.sub(lambda m: self.macro(m.group(1), m.group(2)), text)


SOURCE_QUOTE = re.compile(r'\[quote:([a-z0-9_]+)\]')


def source_quotes(code, period, specs):
    """Verify verbatim PDF excerpts for disclosed text and non-monetary measures."""
    if not specs:
        return {}
    from fin_intake import folder, pymupdf
    ledger = json.loads((folder(code, period) / 'source-ledger.json').read_text())
    source = ledger['source']
    original = ROOT / source['source_path']
    if hashlib.sha256(original.read_bytes()).hexdigest() != source['original_bytes_sha256']:
        raise ValueError('SOURCE_QUOTE_PDF_BYTES_MISMATCH')
    quotes = {}
    with pymupdf().open(original) as document:
        for key, spec in specs.items():
            page, excerpt = spec['page'], ' '.join(spec['text'].split())
            if type(page) is not int or not 1 <= page <= len(document):
                raise ValueError('SOURCE_QUOTE_INVALID_PAGE ' + key)
            original = ' '.join(document[page - 1].get_text().split())
            if spec.get("mode") in ("passage", "quarterly_rate"):
                from author_research import quarterly_rate
                from fin_intake import squash
                excerpt = squash(excerpt)
                if len(excerpt) < 12 or squash(original).count(excerpt) != 1:
                    raise ValueError('SOURCE_QUOTE_NOT_UNIQUE ' + key)
                if spec["mode"] == "quarterly_rate":
                    excerpt = quarterly_rate(original, excerpt, period)
                quotes[key] = f'{excerpt}（原件第{page}页）'
                continue
            if len(excerpt) < 12 or excerpt not in original:
                raise ValueError('SOURCE_QUOTE_NOT_IN_ORIGINAL ' + key)
            quotes[key] = f'「{excerpt}」（原件第 {page} 页）'
    return quotes

def check_deposit_citation(article, draft):
    source_page = article['source_quotes']['deposit_paid']['page']
    if source_page != article['source_quotes']['interest_paid']['page']:
        raise ValueError('DEPOSIT_SAVING_SOURCE_PAGE')
    for fig in draft['new_figures']:
        for value in fig.values():
            if isinstance(value,str) and '[quote:deposit_share]' in value:
                if re.findall(r'第\s*(\d+)\s*页',value) != [str(source_page)]:
                    raise ValueError('DEPOSIT_SAVING_SOURCE_PAGE')


def operating_tables(notes, ident):
    """Only called with replayed evidence, never an editable draft table."""
    from decimal import Decimal as D

    tables = []

    def add(title, labels, rows, pages):
        tables.append(dict(title=title, labels=labels, rows=rows, pages=sorted(set(pages))))

    def yi(n):
        return f"{D(n)/10**8:,.2f}"

    if ident=='cash-boundary' and 'broker_flows' in notes:
        tables.append(notes['broker_flows'])
    if ident == 'margin-transmission':
        for grid in notes.get('mix', []):
            if len(grid['rows']) < 2:
                continue
            rows = []
            for x in grid['rows']:
                a, b = map(D, x['amounts'])
                c = x['cells']
                rows.append(
                    [
                        x['label'],
                        yi(a),
                        yi(b),
                        yi(a - b),
                        c['rate'],
                        f"{D(c['points'][:-1]):+.2f}" if 'points' in c else '未列示',
                    ]
                )
            total = sum(D(x['amounts'][0]) - D(x['amounts'][1]) for x in grid['rows'])
            scope = '与合并毛利一致' if grid['complete'] else '部分覆盖，仅计表列项目'
            add(
                f"按{grid['axis']} · 本期毛利 {total:,.2f} 元，{scope}",
                [grid['axis'], '收入（亿）', '成本（亿）', '毛利（亿）', '毛利率', '同比（百分点）'],
                rows,
                [grid['header']],
            )
    bank = notes.get('bank_metrics', {})
    if ident == 'nii-change':
        keys = ['fin_interest_income', 'fin_interest_expense']
        if all(k in bank for k in keys):
            rows = []
            for label, k in zip(['利息收入', '利息支出'], keys):
                a, b = bank[k]['total']
                rows.append([label, yi(b), yi(a), yi(D(a) - D(b))])
            add(
                '利息收付 · 亿元，支出按正额列示',
                ['项目', *bank[keys[0]]['dates'][::-1], '增减'],
                rows,
                [r['page'] for k in keys for r in bank[k]['rows']],
            )
        if 'average' in bank:
            avg = bank['average']
            rows = [
                [k, yi(v), rate + '%']
                for k, (v, rate) in avg['values'].items()
                if k.endswith(('贷款', '存款')) and k not in ('贷款', '存款')
            ]
            if not rows:
                rows = [
                    [k, yi(v), rate + '%']
                    for k, (v, rate) in avg['values'].items()
                    if k in ('生息资产', '付息负债')
                ]
            add(
                avg['period'] + ' · 平均余额与利率',
                ['项目', '平均余额（亿元）', '平均利率'],
                rows,
                [r['page'] for r in avg['rows']],
            )
    ratios = bank.get('ratios', {})
    for group in (
        ['roe', 'roa', 'spread', 'nim'],
        ['efficiency', 'capital', 'tier', 'core', 'npl', 'coverage'],
    ):
        if ident != ('performance' if 'roe' in group else 'balances'):
            continue
        items = [ratios[k] for k in group if k in ratios]
        if items:
            rows = [
                [
                    i['row']['text'][0],
                    i['values'][1] + '%',
                    i['values'][0] + '%',
                    f"{D(i['values'][0])-D(i['values'][1]):+.2f}",
                ]
                for i in items
            ]
            add(
                '表列口径 · 百分比与百分点',
                ['指标', *items[0]['dates'][::-1], '变动（百分点）'],
                rows,
                [i['row']['page'] for i in items],
            )
    return tables


def cmd_apply(a):
    sys.path.insert(0, str(ROOT / 'research' / 'shared'))
    from source_publication import expand_claims  # noqa: E402
    base, ledger, story = load(a.code, a.period)
    capability_plan = rc.require_editorial_v2(ledger)  # fail before touching publication or editorial manifest
    if not (base / 'publication.json').exists():
        raise SystemExit('V2_APPLY_NEEDS_PUBLICATION: create publication skeleton before applying edits')
    draft = json.loads((base / 'v2-draft.json').read_text())
    if draft.get('generation_scope') == 'SOURCE_DIAGNOSTIC_ONLY_NOT_FOR_PUBLICATION':
        raise SystemExit('V2_SOURCE_PROBE_NOT_PUBLISHABLE: generate a normal, evidence-screened editorial draft')
    brief_path = base / 'research-brief.json'
    try:
        if not brief_path.is_file():
            raise ValueError('RESEARCH_BRIEF_REQUIRED ' + str(brief_path))
        brief = json.loads(brief_path.read_text())
        evidence_review = ev.validate(ledger, brief)
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit('V2_RESEARCH_BRIEF_NOT_READY ' + str(exc)) from exc
    offline = ledger['issuer'].get('offline_candidate')
    if offline:
        ids = [f['id'] for f in draft['new_figures']]
        order = draft['order']
        if (not order or len(set(ids)) != len(ids) or len(order) != len(set(order))
                or set(ids) != set(order) or set(draft['roles']) != set(ids)):
            raise SystemExit('OFFLINE_SELECT_FIGURES_AND_ORDER_AFTER_RESEARCH')
        article = draft['article']
        story = {'figures': [], 'composition': 'OFFLINE_RESEARCH_CANDIDATE_V1',
                 'quantified_claims': article.get('quantified_claims', {})}
        if article.get('evidence_spread')=='SOURCE_BOUND_V1':
            story['evidence_spread']='SOURCE_BOUND_V1'
        if article.get('publication_navigation')=='CATALOG_RETURN_V1':
            story['publication_navigation']='CATALOG_RETURN_V1'
    C = Claims(story, ledger['facts'], ledger if offline else None)
    tax_pages=[]
    verified_notes = {}
    quotes = source_quotes(a.code, a.period, article.get('source_quotes', {})) if offline else {}

    if offline:
        for calc in article.get('calculations',[]):
            if calc=='deposit_share':
                check_deposit_citation(article, draft)
                def saving(key):
                    match=re.search(r' ([0-9,]+) [0-9.]+ ([0-9,]+) [0-9.]+',quotes[key])
                    a,b=(D(x.replace(',','')) for x in match.groups())
                    return b-a
                quotes[calc]=f"{saving('deposit_paid')*100/saving('interest_paid'):.1f}%"
            elif calc=='broker_evidence':
                from financial_scope import broker_notes,verify
                with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as pdf:
                    verify(ledger,pdf)
                lines,grid,flows=broker_notes(ledger)
                verified_notes['broker_flows']=flows
                quotes.update(lines)
                verified_notes['broker_risk']=grid
            elif calc=='futures_notes':
                from futures_candidate import note_copy
                quotes.update(note_copy(ledger))
            elif calc=='daily_interest':
                from economic_evidence import bank_copy
                with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as pdf:
                    quotes.update(bank_copy(ledger,pdf))
            elif calc=='product_volume':
                from disclosure_drivers import volume_copy
                with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as pdf:
                    lines,proof = volume_copy(pdf,ledger)
                    if proof!=article['product_sources']:
                        raise ValueError("PRODUCT_ROW_EVIDENCE_DRIFT")
                    quotes.update(lines)
            elif calc=='profit_sensitivity':
                from profit_drivers import explain, rank
                with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as pdf:
                    moves, sources = explain(ledger,pdf,rank(ledger))
                    if sources != article["sensitivity_sources"]:
                        raise ValueError("PROFIT_NOTE_EVIDENCE_DRIFT")
                    verified_notes = sources
                    quotes.update(moves)
            elif calc=='profit_notes':
                from material_notes import profit_notes
                lines,tax,tax_pages = profit_notes(ledger, include_pages=True)
                if tax:
                    quotes['tax_driver']=tax
                for i,line in enumerate(lines):
                    quotes[f'profit_note_{i}']=line
            elif calc=='region_conflict':
                from disclosure_drivers import conflict_copy
                quotes[calc]=conflict_copy(ledger)
            elif calc=='acquisition':
                from acquisition_evidence import calculate
                for i,line in enumerate(calculate(ledger)):
                    quotes[f'acq_line_{i}']=line
            elif calc=='gross_split':
                r,c,r0,c0=(D(ledger['facts'][k]['yuan']) for k in ('rev','cogs','rev_prior','cogs_prior'))
                scale=(r-r0)*((r0-c0)/r0+(r-c)/r)/2
                rate=r-c-(r0-c0)-scale
                quotes[calc]=f'按两期平均毛利率，收入规模影响{scale/D(10**8):+.4f}亿元。按两期平均收入计，毛利率变化影响{rate/D(10**8):+.4f}亿元'
            else:
                raise ValueError('UNKNOWN_SOURCE_CALCULATION')

    authored=None
    if offline and ('author_plan' in draft or 'author_research' in brief):
        from author_research import replay
        authored=replay(ledger,brief,draft)
        quotes.update({'evidence_'+k:v for k,v in authored['quotes'].items()})
        story['author_research']={k:v for k,v in brief['author_research'].items() if k!='reading'}
        story['author_panels']=draft['author_plan']['panels']
        if 'reader_lens' in draft['author_plan']:
            story['reader_lens'] = draft['author_plan']['reader_lens']
        story['author_comparisons']=draft['author_plan'].get('comparisons',{})

    def walk(value):
        if isinstance(value, str):
            return SOURCE_QUOTE.sub(lambda m: quotes[m.group(1)], C.expand(value))
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value
    if offline:
        for field in ('title', 'deck', 'thesis', 'metrics', 'essays', 'notes'):
            story[field] = walk(article[field])
        if article.get('title_lines'):
            story['title_lines'] = article['title_lines']
        story['accounting_identities'] = article['accounting_identities']
    TEXT = ('question', 'takeaway', 'trend', 'analysis', 'counter', 'chapter')
    old = {f['id']: f for f in story['figures']}
    new = {}
    templates = {}
    if offline and any('from_candidate' in fg for fg in draft['new_figures']):
        templates = {f['id']: f for f in offline_figures(ledger, capability_plan)}
    for fg in draft['new_figures']:
        fg = resolve_candidate(fg, templates)
        # Append only pages replayed against the PDF. Never let the draft
        # override the source fields of a ledger-derived exhibit.
        if verified_notes:
            cited = {q for field in TEXT for q in SOURCE_QUOTE.findall(fg.get(field, ''))}
            for quote, key in [('profit_interest','nii'), ('profit_tax','income_tax'), ('profit_gap','summary'), ('profit_margin','margin')]:
                if quote in cited:
                    note = verified_notes[key]
                    fg['note_pages'] = sorted(set(fg.get('note_pages', [])) |
                                              set(range(note['start'], note['end']+1)))
        if offline and ledger['issuer'].get('operating_evidence_version'):
            if fg['family']=='comparison' and ledger['issuer']['statement_format']=='bank':
                fg['common_scale']=True
            tables=operating_tables(verified_notes,fg['id'])
            if tables:
                fg['operating_tables']=tables
                pages={x for table in tables for x in table['pages']}
                if fg['id']=='nii-change':
                    ratios=verified_notes['bank_metrics'].get('ratios',{})
                    pages.update(ratios[k]['row']['page'] for k in ('spread','nim') if k in ratios)
                if fg['id']=='balances' and 'capital_sentence' in verified_notes['bank_metrics']:
                    pages.add(verified_notes['bank_metrics']['capital_sentence']['page'])
                fg['note_pages']=sorted(set(fg.get('note_pages',[]))|pages)
        if offline and fg['id']=='disclosed-business-economics' and any(k.endswith('_move') for k in article.get('quantified_claims',{})):
            fg['note_pages']=sorted({ledger['facts'][k]['page'] for name,c in article['quantified_claims'].items()
                                     if name.endswith('_move') for k,_ in c['expression']})
        if '[quote:tax_driver]' in fg.get('analysis',''):
            fg['note_pages']=tax_pages
        if offline and fg['id']=='cash-reinvestment' and 'cfo_ex_fin' in ledger['facts']:
            from signed_panel import cash_bases
            fg.update(cash_bases(ledger))
        if authored:
            refs = {q for field in TEXT for q in SOURCE_QUOTE.findall(fg.get(field, ''))}
            pages = {spec['page'] for k, spec in article.get('source_quotes', {}).items() if k in refs}
            if 'financing_offset' in refs:
                from author_research import financing_offset
                quotes['financing_offset'], cash_pages = financing_offset(ledger)
                pages.update(cash_pages)
            if pages:
                fg['note_pages'] = sorted(set(fg.get('note_pages', [])) | pages)
            if fg['id'] in draft['author_plan'].get('evidence_first',{}):
                fg['evidence_first']=draft['author_plan']['evidence_first'][fg['id']]
            panels=[authored['panels'][k] for k in story['author_panels'].get(fg['id'],[])]
            if panels:
                fg['author_panels']=panels
                fg['note_pages']=sorted(set(fg.get('note_pages',[]))|{p for g in panels for p in g['pages']})
            if '产品经济性' in story['author_panels'].get(fg['id'],[]):
                if fg['family']!='income':raise ValueError('AUTHOR_PRODUCT_KIND')
                fg['product_order']=authored['trace']['order']
        for k in TEXT:
            if k in fg:
                fg[k] = walk(fg[k])
        if authored and fg['family'] == 'signed_bridge':
            from bridge_basis import basis_for, check_question
            from source_publication import presentation_rows
            basis = basis_for(ledger, presentation_rows(fg))
            if basis:
                overrides = draft['author_plan']['figures'].get(fg['id'], {})
                try:
                    check_question(fg['question'], basis, ledger)
                except ValueError as exc:
                    if 'question' in overrides or not str(exc).startswith('BRIDGE_QUESTION_BASIS'):
                        raise
                    # A legacy default may not express a testable premise. Never
                    # pass it through as an assertion or rewrite an author's input.
                    fg['question'] = '哪些项目影响了' + basis['metric'] + '的同比变动？'
                    check_question(fg['question'], basis, ledger)
                fg['bridge_basis'] = basis
                fg['nav'] = basis['metric'] + '变动'
                if basis.get('subtotal'):
                    fg['eyebrow'] = '收入分项按贡献绝对值排序 · 再扣营业支出'
                    fg['identity'] = '营业收入变动小计减营业支出变动等于营业利润变动，小计不重复计入。'
        if 'identity' not in fg:
            fg['identity'] = {'comparison': '按图例所列期间核对相同项目。',
                                   'signed_bridge': '起点加有符号变动等于终点。',
                                   'income': '同一收入分区加总至集团收入，各项成本与披露营业成本勾稽。',
                                   'balance': '各报告日资产等于负债加所有者权益。',
                                   'components': '同一口径下各披露项目加总至合计。',
                                   'income_flow_v3': '营业收入减成本，计入营业损益、税项及归属后，与披露归母净利润闭合。',
                                   'product_economics': '产品毛利等于其自身收入减去成本。',
                                   'volume_rate': '规模影响按上期实际比率估算，其余变动含比率、结构及交互影响。',
                                   'bank_income_sankey': '净收入来源加总为营业收入，各项营业支出与营业利润之和等于营业收入。',
                                   'kpi_board': '各格为合并口径；流量与上年同期比较，余额与年初比较。', 'growth_bars': '各条为本期相对上年同期的同比增速；成本费用类增加标红。',
                                   'ratio_dumbbell': '空心点为上年同期，实心点为本期。', 'stock_delta': '各条为期末余额减年初余额；资产增加或负债减少占用资金。',
                                   'period_columns': '各柱为独立列示或由同年度累计披露计算的单季金额。'}[fg['family']]
        new[fg['id']] = fg
    for fid, ch in draft.get('existing_chapters', {}).items():
        old[fid]['chapter'] = walk(ch)
    for fid in draft.get('remove', []):
        old.pop(fid)
    order = list(dict.fromkeys(draft['order']))
    missing = set(old) - set(order)
    if missing:
        raise SystemExit('V2_ORDER_MISSING ' + ','.join(sorted(missing)))
    story['figures'] = [new.get(i) or old[i] for i in order if i in new or i in old]
    try:
        ev.validate_editorial_selection(ledger, brief, figures=story['figures'])
    except ValueError as exc:
        raise SystemExit('V2_EDITORIAL_DECISION_NOT_READY ' + str(exc)) from exc
    if offline and (ledger['issuer'].get('source_coverage_version') == 1
                    or getattr(a, 'require_editorial_coverage', False)):
        from mechanism_exhibits import require_source_coverage
        try:
            require_source_coverage(ledger, story['figures'])
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    if offline and 'broker_risk' in verified_notes:
        story['parent_risk']=verified_notes['broker_risk']
    story['design'] = 'EDITORIAL_V2'
    story['capability_plan'] = capability_plan  # verified from the ledger, NOT the editable draft
    story['research_evidence_gate'] = {
        'status': evidence_review['status'],
        'brief_sha256': hashlib.sha256(brief_path.read_bytes()).hexdigest(),
        'source_pdf_sha256': evidence_review['source_pdf_sha256'],
        'professional_causal_inference': evidence_review['professional_causal_inference'],
        'independent_financial_reviewer': evidence_review['independent_financial_reviewer'],
        'independent_visual_editor': evidence_review['independent_visual_editor'],
        'release_authorization': evidence_review['release_authorization'],
    }
    story['glance'] = walk(draft['glance'])
    for e in story.get('essays', []):
        if e.get('after') in draft.get('remove', []):
            e['after'] = 'stock-delta'
    # manifest roles, hero position, expanded titles
    mpath = (base / 'editorial-manifest.json' if offline else
             fi.editorial_path(a.code, ledger['issuer']['fiscal_period'], a.period))
    m = {'editorial': {'figures': []}} if offline else json.loads(mpath.read_text())
    shown = {f['id']: f['question'] for f in expand_claims(story, ledger)['figures']}
    before = {f['id']: f for f in m['editorial']['figures']}
    figs = []
    for i, f in enumerate(story['figures']):
        r = dict(before.get(f['id'], {'summary': False, 'focus': []}))
        if f['id'] in draft['roles']:
            r['role'] = draft['roles'][f['id']]
            r['rationale'] = r.get('rationale') or 'EDITORIAL_V2 图族：' + f['nav']
        if 'role' not in r:
            raise SystemExit('V2_ROLE_MISSING ' + f['id'])
        r.update(index=i, id=f['id'], title=shown[f['id']])
        figs.append({k: r[k] for k in ('index', 'id', 'title', 'role', 'rationale', 'summary', 'focus') if k in r})
    roles = {f['id']: f['role'] for f in figs}
    issues = fi.lint(story, expand_claims(story, ledger), roles, capabilities=capability_plan, ledger=ledger)
    if issues:
        raise SystemExit('V2_LINT ' + json.dumps(issues, ensure_ascii=False))
    if offline:
        from source_publication import validate
        validate(ledger, story)
        if set(draft['roles'].values()) - {'primary', 'secondary', 'reference'} or figs[0]['role'] != 'primary' or sum(
                f['role'] == 'primary' for f in figs) != 1:
            raise SystemExit('OFFLINE_EDITORIAL_PRIMARY_FIGURE_REQUIRED')
        m.update(issuer=a.code, period=ledger['issuer']['fiscal_period'],
                 source_sha256=ledger['source']['original_bytes_sha256'],
                 schema='financials.offline_editorial.v1')
    (base / 'publication.json').write_text(json.dumps(story, ensure_ascii=False, indent=1) + '\n')
    m['editorial']['figures'] = figs
    m['editorial']['hero_position'] = 'first' if offline else 'after_first'
    mpath.write_text(json.dumps(m, ensure_ascii=False, indent=2) + '\n')
    spec = base / 'editorial-spec.json'  # period reports regenerate the manifest from the spec: keep it in step
    if spec.exists():
        s = json.loads(spec.read_text())
        s['figure_roles'] = {f['id']: {k: f[k] for k in ('role', 'rationale', 'summary', 'focus') if k in f} for f in figs}
        s['editorial']['hero_position'] = 'after_first'
        spec.write_text(json.dumps(s, ensure_ascii=False, indent=1) + '\n')
    print('V2_APPLIED', a.code, a.period or '', len(figs), 'figures; next: publish, set catalogue figures = qa.json figures, browser QA')


def cmd_capabilities(a):
    # Available immediately after source-ledger extraction; a publication.json must NOT exist yet.
    base = fi.folder(a.code, a.period)
    ledger = json.loads((base / 'source-ledger.json').read_text())
    report = rc.assess(ledger)
    shown = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if getattr(a, 'out', None):
        Path(a.out).write_text(shown)
        print('RESEARCH_CAPABILITIES_WRITTEN', a.out)
    else:
        print(shown, end='')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    for name in ('numbers', 'scaffold', 'apply', 'flowspec', 'findings', 'capabilities'):
        s = sub.add_parser(name); s.add_argument('--code', required=True); s.add_argument('--period')
        if name in ('scaffold', 'flowspec', 'capabilities'):
            s.add_argument('--out', help='draft path (default <folder>/v2-draft.json)')
        if name == 'scaffold':
            s.add_argument('--source-probe', action='store_true',
                           help='diagnostic-only technical exhibits; never authorizes sector publication')
        if name == 'apply':
            s.add_argument('--require-editorial-coverage', action='store_true',
                           help='enforce supported research coverage for current deliverables')
    a = p.parse_args(argv)
    {'numbers': cmd_numbers, 'scaffold': cmd_scaffold, 'apply': cmd_apply, 'flowspec': cmd_flowspec,
     'findings': cmd_findings, 'capabilities': cmd_capabilities}[a.cmd](a)


if __name__ == '__main__':
    main()
