"""Construct optional explanatory exhibits from verified relationships in one dossier."""
from collections import Counter
from decimal import Decimal

from coverage_review import check_dependencies
from research_capabilities import fact_ok, pair_ok


def _current(ledger, keys):
    return all(fact_ok(ledger['facts'], k, 'flow', ledger['issuer']['fiscal_period'])
               and ledger['facts'][k].get('unit') == '元' for k in keys)


def _amount(ledger, key):
    return Decimal(ledger['facts'][key]['yuan'])


def gross_profit_change(ledger):
    if not _current(ledger, ('rev', 'cogs')) or not all(pair_ok(ledger, k) for k in ('rev', 'cogs')):
        return None
    return dict(id='gross-profit-change', family='signed_bridge', nav='毛利变动',
                eyebrow='同期收入与成本', question='收入与成本各影响了多少毛利？', rows=[
                    ['上期毛利', [['rev_prior', 1], ['cogs_prior', -1]], 'start'],
                    ['收入变化', [['rev', 1], ['rev_prior', -1]], 'step'],
                    ['成本变化影响', [['cogs_prior', 1], ['cogs', -1]], 'step'],
                    ['本期毛利', [['rev', 1], ['cogs', -1]], 'total']])


def cash_reconciliation(ledger):
    keys = ledger.get('cash_reconciliation_keys', [])
    if not keys or len(keys) != len(set(keys)) or {'cfo', 'net_profit'}.intersection(keys):
        return None
    if not _current(ledger, ['net_profit', *keys, 'cfo']):
        return None
    amounts = [_amount(ledger, k) for k in keys]
    if _amount(ledger, 'net_profit') + sum(amounts) != _amount(ledger, 'cfo'):
        return None

    # Expose the largest disclosed adjustments individually; never net opposite
    # signs in the remaining group. The source table retains every original row.
    prominent = sorted(range(len(keys)), key=lambda i: -abs(amounts[i]))[:3]
    short_labels = {'inventory_release': '存货调节', 'operating_ar_change': '经营性应收调节',
                    'operating_ap_change': '经营性应付调节', 'depreciation': '折旧',
                    'provisions': '资产减值准备', 'credit_provision': '信用减值准备'}
    rows = [['合并净利润', 'net_profit', 'start']]
    rows.extend([ledger['facts'][k]['label'], k, 'step'] for k in keys)
    rows.append(['经营现金净额', 'cfo', 'total'])
    groups = [{'label': short_labels.get(keys[i], rows[i + 1][0]), 'indices': [i + 1]}
              for i in prominent]
    for sign, label in ((1, '其余调增'), (-1, '其余调减'), (0, '零额调节')):
        indices = [i + 1 for i, amount in enumerate(amounts)
                   if i not in prominent and (amount > 0) - (amount < 0) == sign]
        if indices:
            groups.append({'label': label, 'indices': indices})
    return dict(id='cash-formation', family='signed_bridge', nav='利润兑现',
                eyebrow='现金流补充资料', question='哪些调节拉开了利润与经营现金？',
                rows=rows, editorial_groups=groups)


def bank_exhibits(ledger):
    from source_publication import volume_rate_rows
    facts = ledger['facts']
    ratios = []
    for key, base, ident, nav in (
            ('fin_interest_income', 'average_earning_assets', 'earning-scale', '生息资产规模'),
            ('fin_interest_expense', 'average_interest_bearing_liabilities', 'funding-scale', '付息负债成本')):
        if not all(pair_ok(ledger, k) for k in (key, base)) or not _current(ledger, (key, base)):
            continue
        fig = dict(id=ident, family='volume_rate', nav=nav, eyebrow='合并利率分析',
                   question=nav + '如何影响' + facts[key]['label'] + '？', flow=key, average_balance=base)
        try:
            volume_rate_rows(ledger, fig)
        except ValueError:
            continue
        yield fig
        if min(_amount(ledger, key), _amount(ledger, key + '_prior')) >= 0:
            ratios.append(dict(label='资产期间收益率' if key == 'fin_interest_income' else '负债期间成本率',
                               num=key, den=base, prior_num=key + '_prior', prior_den=base + '_prior',
                               lower_is_better=key == 'fin_interest_expense'))
    if len(ratios) == 2:
        yield dict(id='interest-rates', family='ratio_dumbbell', nav='资产与负债定价',
                   eyebrow='合并口径 · 未年化', question='资产收益与负债成本如何变化？',
                   periods=[ledger['issuer']['comparative_period'], ledger['issuer']['fiscal_period']],
                   rows=ratios)
    keys = ('fin_interest_income', 'fin_interest_expense', 'nii')
    if not _current(ledger, keys) or not all(pair_ok(ledger, k) for k in keys):
        return
    income, expense, net = keys
    for suffix in ('', '_prior'):
        if _amount(ledger, income + suffix) - _amount(ledger, expense + suffix) != _amount(ledger, net + suffix):
            return
    yield dict(id='nii-change', family='signed_bridge', nav='净利息变动', eyebrow='同期收支贡献',
               question='利息收支各贡献多少净利息变动？', rows=[
                   ['上期净利息收入', net + '_prior', 'start'],
                   ['利息收入变动', [[income, 1], [income + '_prior', -1]], 'step'],
                   ['利息支出影响', [[expense, -1], [expense + '_prior', 1]], 'step'],
                   ['本期净利息收入', net, 'total']])


def bank_parent_profit_change(ledger):
    """Reconcile each period before attributing the change in parent profit."""
    required = ('nii', 'fee_net', 'rev', 'credit_impairment', 'opex_total',
                'operating_profit', 'nonop_income', 'nonop_expense', 'pretax',
                'income_tax', 'net_profit', 'nci', 'parent_net')
    if not _current(ledger, required) or not all(pair_ok(ledger, k) for k in required):
        return None

    for suffix in ('', '_prior'):
        v = {k: _amount(ledger, k + suffix) for k in required}
        if (v['rev'] - v['opex_total'] != v['operating_profit']
                or v['operating_profit'] + v['nonop_income'] - v['nonop_expense'] != v['pretax']
                or v['pretax'] - v['income_tax'] != v['net_profit']
                or v['net_profit'] - v['nci'] != v['parent_net']):
            return None

    groups = [
        ('净利息收入', [('nii', 1)]),
        ('手续费及佣金净收入', [('fee_net', 1)]),
        ('其余非息收入', [('rev', 1), ('nii', -1), ('fee_net', -1)]),
        ('信用减值损益', [('credit_impairment', 1)]),
        ('其余营业支出', [('opex_total', -1), ('credit_impairment', -1)]),
        ('营业外收支', [('nonop_income', 1), ('nonop_expense', -1)]),
        ('所得税', [('income_tax', -1)]),
        ('少数股东损益', [('nci', -1)]),
    ]
    rows = [['上期归母净利润', 'parent_net_prior', 'start']]
    for label, terms in groups:
        from analysis_workbook import bank_loss_sign
        change = [[key+suffix, direction*coefficient*(
            bank_loss_sign(ledger['facts'],key+suffix) if key=='credit_impairment' else 1)]
            for suffix,direction in (('',1),('_prior',-1)) for key,coefficient in terms]
        rows.append([label, change, 'step'])
    rows.append(['本期归母净利润', 'parent_net', 'total'])
    return dict(id='parent-profit-change', family='signed_bridge', nav='归母利润桥',
                eyebrow='两期合并利润表', question='净利息增量如何传导至归母利润？', rows=rows)


def require_bank_profit_coverage(ledger, figures):
    """Require the reconciled numerical bridge when the original supports it."""
    if ledger['issuer'].get('statement_format') != 'bank':
        return
    candidate = bank_parent_profit_change(ledger)
    if not candidate:
        return

    expected = _bridge_signature(candidate)
    for figure in figures:
        if (figure.get('family') == 'signed_bridge' and len(figure.get('rows', [])) == len(candidate['rows'])
                and _bridge_signature(figure) == expected):
            return
    raise ValueError('BANK_PARENT_PROFIT_BRIDGE_MISSING: reconcile both periods through parent profit')

def bank_income_sankey_candidate(ledger):
    from source_publication import bank_income_flow, BANK_SANKEY_FACTS
    candidate = dict(id='bank-profit-flow', family='bank_income_sankey',
                     nav='银行利润桑基', eyebrow='本期合并利润表',
                     question='净收入如何覆盖支出并形成营业利润？')
    try:
        bank_income_flow(ledger, candidate['question'])
        check_dependencies(ledger, BANK_SANKEY_FACTS)
    except ValueError as exc:
        if str(exc) != 'BANK_SANKEY_SIGNED_FLOW_REQUIRES_BRIDGE':
            return None
        from analysis_workbook import bank_loss_sign
        check_dependencies(ledger, BANK_SANKEY_FACTS)
        sign = bank_loss_sign(ledger['facts'], 'credit_impairment')
        candidate.update(family='signed_bridge', nav='营业利润桥', rows=[
            ['营业收入','rev','start'], ['业务及管理费',[['admin_fin',-1]],'step'],
            ['信用减值损益',[['credit_impairment',sign]],'step'],
            ['其他营业支出',[['opex_total',-1],['admin_fin',1],['credit_impairment',-sign]],'step'],
            ['营业利润','operating_profit','total']])
    return candidate


def require_bank_income_sankey(ledger, figures):
    expected = bank_income_sankey_candidate(ledger)
    if expected:
        if not figures or figures[0].get('family') != expected['family']:
            raise ValueError('BANK_SANKEY_REQUIRED_AS_PROFIT_OVERVIEW')
        if expected['family']=='signed_bridge' and _bridge_signature(figures[0]) != _bridge_signature(expected):
            raise ValueError('BANK_SIGNED_OVERVIEW_REQUIRED')



def industrial_profit_overview(ledger):
    """Provide the appropriate complete profit figure, including a signed loss path."""
    from dossier_profit_chain import build, statement_stages
    from source_publication import amount

    try:
        chain = build(ledger)
    except (ValueError, KeyError, ArithmeticError):
        chain = None
    if chain is not None:
        return dict(id='profit-formation', family='income_flow_v3', nav='完整利润主图',
                    eyebrow='本期合并利润表', question='营业收入如何成为归母净利润？',
                    facts=[*chain['facts'], *chain['comparatives']['facts']])

    stages = statement_stages(ledger['facts'])
    keys = {key for stage in stages for group in (stage, *stage['adjustments'])
            for key, _ in group['terms']}
    if not _current(ledger, keys):
        return None
    rows = [['营业收入', 'rev', 'start']]
    checkpoints = {}
    # A signed statement does not have trustworthy positive flow widths. Read
    # each verified stage on ONE zero axis, with non-additive subtotal markers.
    # Group terms by signed contribution, not by visual size; the exact raw rows
    # remain attached and can be expanded in the source table.
    for before, after in zip(stages, stages[1:]):
        adjustments = after['adjustments']
        difference = sum(amount(ledger, r['terms']) for r in adjustments)
        if amount(ledger, before['terms']) + difference != amount(ledger, after['terms']):
            return None
        if after['id'] == 'operating':
            for sign, label in ((-1, '营业费用及损失'), (1, '其他营业收益')):
                terms = [term for group in adjustments for term in group['terms']
                         if (amount(ledger, [term]) * sign > 0 or (sign < 0 and amount(ledger, [term]) == 0))]
                if terms:
                    rows.append([label, terms, 'step'])
        else:
            for r in adjustments:
                label=r['label']
                if r['terms']==[('nci',-1)] or r['terms']==[['nci',-1]]:
                    label='减：少数股东亏损（归属调整）' if amount(ledger,r['terms'])>0 else '减：少数股东损益（归属调整）'
                rows.append([label,r['terms'],'step'])
        terms = after['terms']
        expr = terms[0][0] if len(terms) == 1 and terms[0][1] == 1 else terms
        rows.append([after['label'], expr, 'total'])
        if after['id'] in {'operating', 'pretax', 'net'}:
            checkpoints[str(len(rows) - 1)] = expr
    return dict(id='profit-formation', family='signed_bridge', nav='完整损益桥',
                eyebrow='本期合并利润表', question='营业收入如何成为归母净利润？',
                rows=rows, source_checkpoints=checkpoints)


def cash_flows(ledger):
    """Use disclosed cash rows where they reconcile without a residual."""
    facts = ledger['facts']

    def bridge(ident, nav, question, opening, terms, closing):
        keys = [opening, *(key for key, _ in terms), closing]
        if not _current(ledger, keys):
            return None
        if _amount(ledger, opening) + sum(_amount(ledger, key) * sign for key, sign in terms) != _amount(ledger, closing):
            return None
        rows = [[facts[opening]['label'], opening, 'start']]
        rows.extend([facts[key]['label'], [[key, sign]], 'step'] for key, sign in terms)
        rows.append([facts[closing]['label'], closing, 'total'])
        return dict(id=ident, nav=nav, family='signed_bridge', eyebrow='合并现金流量表',
                    question=question, rows=rows)

    core = {'sales_cash', 'purchase_cash', 'employee_cash', 'tax_paid', 'cfo'}
    if core <= facts.keys():
        direct = [('tax_refund', 1), ('other_op_in', 1), ('purchase_cash', -1),
                  ('employee_cash', -1), ('tax_paid', -1), ('other_op_out', -1)]
        yield bridge('operating-cash-direct', '经营现金收支', '哪些收付留成了经营现金？',
                     'sales_cash', [(key, sign) for key, sign in direct if key in facts], 'cfo')

    terms = [(key, 1) for key in ('cfo', 'cfi', 'cff')]
    if 'cash_fx' in facts:
        terms.append(('cash_fx', 1))
    yield bridge('cash-close', '现金余额', '经营、投资和融资如何改变现金余额？',
                 'cash_open', terms, 'cash_close')
    if _current(ledger, ('cfo', 'cash_capex')):
        yield dict(id='cash-reinvestment', nav='再投资现金', family='signed_bridge',
                   eyebrow='合并现金流量表', question='经营现金能覆盖多少现金购建支出？', rows=[
                       ['经营现金净额', 'cfo', 'start'],
                       ['现金购建支出', [['cash_capex', -1]], 'step'],
                       ['购建后现金差额', [['cfo', 1], ['cash_capex', -1]], 'total']])


def profit_quality(ledger):
    if not _current(ledger, ('adjusted_parent', 'parent_net')):
        return None
    return dict(id='profit-quality', family='signed_bridge', nav='扣非与归母', eyebrow='本期法定披露',
                question='非经常损益给归母利润增减多少？', rows=[
                    ['扣非归母净利润', 'adjusted_parent', 'start'],
                    ['非经常性损益净影响', [['parent_net', 1], ['adjusted_parent', -1]], 'step'],
                    ['归母净利润', 'parent_net', 'total']])


def _bridge_terms(expr):
    terms = [[expr, 1]] if isinstance(expr, str) else expr
    return tuple(sorted(tuple(term) for term in terms))


def _bridge_signature(figure):
    start, *steps, end = figure['rows']
    return ((_bridge_terms(start[1]), start[2]), (_bridge_terms(end[1]), end[2]),
            Counter((_bridge_terms(expr), role) for _, expr, role in steps))


def required_industrial_exhibits(available):
    by_id = {fig['id']: fig for fig in available}
    ids = ('profit-formation', 'disclosed-business-economics', 'gross-profit-change',
           'profit-quality', 'cash-reinvestment', 'cash-close')
    cash = by_id.get('cash-formation') or by_id.get('operating-cash-direct')
    return [by_id[key] for key in ids if key in by_id] + ([cash] if cash else [])


def industrial_coverage(ledger, figures):
    """Check actual rendered operands, including equivalent authored bridges."""
    from source_publication import cited

    for candidate in required_industrial_exhibits(candidates(ledger, 'industrial')):
        ident, family = candidate['id'], candidate['family']
        choices = figures[:1] if ident == 'profit-formation' else figures
        matches = []
        for figure in choices:
            if figure['family'] != family:
                continue
            if family in {'income_flow_v3', 'income'}:
                matched = set(candidate['facts']) <= set(cited(figure))
            elif len(figure.get('rows', [])) == len(candidate['rows']):
                matched = (_bridge_signature(figure) == _bridge_signature(candidate)
                           and (ident != 'profit-formation' or
                                figure.get('source_checkpoints', {}) == candidate.get('source_checkpoints', {})))
            else:
                matched = False
            if matched:
                matches.append(figure.get('id') or candidate['id'])
        yield ident, list(dict.fromkeys([*cited(candidate), *candidate.get('source_checkpoints', {}).values()])), matches


def require_industrial_coverage(ledger, figures):
    missing = [ident for ident, _, matches in industrial_coverage(ledger, figures) if not matches]
    if missing:
        raise ValueError('INDUSTRIAL_RESEARCH_COVERAGE_MISSING ' + ', '.join(missing))


def require_source_coverage(ledger, figures):
    if ledger.get('financial_scope'):
        from financial_scope import coverage
        return coverage(ledger,figures)
    fmt = ledger['issuer'].get('statement_format')
    if fmt == 'bank':
        require_bank_income_sankey(ledger, figures)
        require_bank_profit_coverage(ledger, figures)
    elif fmt == 'futures':
        from futures_candidate import coverage
        coverage(ledger,figures)
    elif fmt == 'general':
        require_industrial_coverage(ledger, figures)
        effects=[f for f in figures if f['id']=='effects']
        if ledger['issuer'].get('flow_display')=='RAW_YI_V1':
            direct=[f for f in figures if f['id']=='operating-cash-direct']
            if direct:
                template=next((f for f in cash_flows(ledger) if f and f['id']=='operating-cash-direct'),None)
                if not template or len(direct)!=1 or direct[0].get('rows')!=template['rows']:
                    raise ValueError('DIRECT_CASH_ROWS_DRIFT')
                if any(term in direct[0].get('counter','') for term in ('补充资料','调节量')):
                    raise ValueError('DIRECT_CASH_BASIS_DRIFT')
        if ledger['issuer'].get('tax_note_contract')=='PAIRED_EXPENSE_V1':
            from material_notes import profit_notes
            _,text,pages=profit_notes(ledger,include_pages=True)
            if not text or len(effects)!=1 or effects[0].get('note_pages')!=pages or text not in effects[0].get('analysis',''):
                raise ValueError('TAX_NOTE_CITATION_DRIFT')
        if ledger['issuer'].get('cash_driver_contract')=='INDIRECT_CONTRIBUTIONS_V1':
            from formal_candidate import cash_conversion
            if len(effects)!=1 or effects[0].get('rows')!=cash_conversion(ledger,{})['rows']:
                raise ValueError('INDIRECT_CONTRIBUTION_DRIFT')
        if ledger['issuer'].get('offline_candidate') and ('cfo_ex_fin' in ledger['facts'] or
                (ledger.get('financial_subsidiary_cash') or {}).get('status')=='SEPARATED' or
                ledger['issuer'].get('cash_basis_version')==2):
            from signed_panel import validate_cash,cash_effects
            levels=[f for f in figures if f['id']=='cash-reinvestment']
            if len(levels)!=1:
                raise ValueError('CASH_TABLE_INCOMPLETE')
            validate_cash(ledger,levels[0])
            if ledger['issuer'].get('cash_driver_contract')=='TWO_BASIS_CHANGE_V1':
                effects=[f for f in figures if f['id']=='effects']
                if len(effects)!=1 or any(effects[0].get(k)!=v for k,v in cash_effects(ledger).items()):
                    raise ValueError('CASH_EFFECTS_DRIFT')


def operating_exhibits(ledger):
    """Convert verified relationships into reusable existing chart grammars."""
    from analysis_workbook import Book, profit_bridge, PROFIT_LINES
    book = Book(ledger)
    if not book.basis:
        return
    periods = [book.basis['flow_prior'], book.basis['flow_current']]

    def supported(key):
        return (pair_ok(ledger, key) and book.pair(key) is not None and
                ledger['facts'][key + '_prior'].get('disclosure_version') not in
                ('original_before_restatement', 'restated'))

    if supported('rev') and min(book.pair('rev')) > 0:
        rows = []
        if supported('cogs') and all(0 <= c <= r for c, r in zip(book.pair('cogs'), book.pair('rev'))):
            rows.append(dict(label='毛利率', num=[['rev', 1], ['cogs', -1]], den='rev',
                             prior_num=[['rev_prior', 1], ['cogs_prior', -1]], prior_den='rev_prior'))
        for key, label in [('operating_profit', '营业利润率'), ('parent_net', '归母净利率'),
                           ('adjusted_parent', '扣非归母净利率')]:
            if supported(key) and min(book.pair(key)) >= 0:
                rows.append(dict(label=label, num=key, den='rev', prior_num=key + '_prior', prior_den='rev_prior'))
        if len(rows) >= 2:
            yield dict(id='margin-transmission', family='ratio_dumbbell', adaptive_layout='RATIO_POINTS_V2', nav='利润率传导', periods=periods,
                       eyebrow='同口径收入分母', question='毛利率变化传导到了归母端吗？', rows=rows)

    if (ledger['issuer'].get('restatement_review_required') and not supported('cogs')
            and all(supported(k) for k in ('rev', 'parent_net', 'cfo')) and min(book.pair('rev')) > 0
            and all(0 <= value <= rev for k in ('parent_net', 'cfo')
                    for value, rev in zip(book.pair(k), book.pair('rev')))):
        yield dict(id='verified-ratios', family='ratio_dumbbell', adaptive_layout='RATIO_POINTS_V2', nav='利润与现金', periods=periods,
                   eyebrow='同口径收入分母', question='每百元收入对应的归母利润与经营现金净流量如何变化？',
                   rows=[dict(label=label, num=k, den='rev', prior_num=k + '_prior', prior_den='rev_prior')
                         for k, label in [('parent_net', '归母净利率'), ('cfo', '经营现金净额占收入比')]])
    groups = ledger.get('segments') or []
    keys = [g.get(k) for g in groups for k in ('rev', 'cost')]
    if (2 <= len(groups) <= 8 and len(keys) == len(set(keys)) and all(k and supported(k) for k in keys)
            and supported('rev') and supported('cogs') and all(
                sum(book.flow(g[k], prior) for g in groups) == book.flow(total, prior)
                for prior in (False, True) for k, total in [('rev', 'rev'), ('cost', 'cogs')])):
        from source_income_adapter import compile_disclosed_income
        try:
            compile_disclosed_income(ledger)
        except (ValueError, KeyError, ArithmeticError):
            pass
        else:
            pairs = [[g['label'], [[g['rev'] + '_prior', 1], [g['cost'] + '_prior', -1]],
                      [[g['rev'], 1], [g['cost'], -1]]] for g in groups]
            yield dict(id='segment-gp-change', family='comparison', common_scale=True, nav='分项毛利', periods=periods,
                       eyebrow='同一分区两期闭合', question='各项业务的毛利贡献如何变化？', pairs=pairs)

    bridge = profit_bridge(book, 'industrial')
    if not bridge or bridge['closure'] != 'EXACT' or not supported('parent_net'):
        return
    # A missing leg cannot be replaced with zero even if two omissions offset.
    terms = [(key, sign) for key, _, sign in PROFIT_LINES
             if key in book.facts or key + '_prior' in book.facts]
    if (not {'rev', 'cogs'} <= {k for k, _ in terms} or not all(supported(k) for k, _ in terms)
            or any(sum(book.flow(k, prior) * sign for k, sign in terms) != book.flow('parent_net', prior)
                   for prior in (True, False))):
        return
    rows = [['上期归母净利润', 'parent_net_prior', 'start']]
    for item in bridge['items']:
        key, sign = item['key'], item['sign']
        rows.append([item['label'], [[key, sign], [key + '_prior', -sign]], 'step'])
    if len(rows) < 3:
        return
    rows.append(['本期归母净利润', 'parent_net', 'total'])
    groups = [{'indices': [i], 'label': row[0]} for i, row in enumerate(rows[1:6], 1)]
    for positive, label in [(True, '其余增利项'), (False, '其余减利项')]:
        indices = [i for i, item in enumerate(bridge['items'], 1)
                   if i > 5 and (Decimal(item['impact_yuan']) > 0) == positive]
        if indices:
            groups.append({'label': label, 'indices': indices})
    yield dict(id='parent-profit-change', family='signed_bridge', nav='归母利润变动', rows=rows,
               eyebrow='逐行同比贡献', question='哪些损益项目改变了归母利润？', editorial_groups=groups)


def industrial_context(ledger):
    """Supply optional high-information stock and disclosed business relationships."""
    from source_income_adapter import compile_disclosed_income

    facts = ledger['facts']
    if ledger['issuer'].get('analysis_workbook_version') == 2:
        yield from operating_exhibits(ledger)
    try:
        parts = compile_disclosed_income(ledger)
    except (ValueError, KeyError, ArithmeticError):
        pass
    else:
        source_keys = ['rev', 'cogs', *(seg[key] for seg in ledger['segments'] for key in ('rev', 'cost'))]
        yield dict(id='disclosed-business-economics', family='income',
                   nav='披露分部毛利', eyebrow='同一互斥分区', question=parts.title, facts=source_keys)
    keys = ('assets', 'liabilities', 'equity')
    if all(pair_ok(ledger, key, 'stock') for key in keys):
        dates = [[facts['assets' + suffix]['period'], *(key + suffix for key in keys)] for suffix in ('_prior', '')]
        if all(_amount(ledger, a) == _amount(ledger, l) + _amount(ledger, e) for _, a, l, e in dates):
            yield dict(id='balance-structure', family='balance', nav='资产与资金来源',
                       eyebrow='期末与年初', question='期末资产如何由负债与权益支撑？', dates=dates)
    operating = [('应收账款', 'asset', 'ar'), ('存货', 'asset', 'inventory'),
                 ('应付账款', 'liability', 'ap'), ('合同负债', 'liability', 'contract_liabilities')]
    items = [[label, side, key + '_prior', key] for label, side, key in operating if pair_ok(ledger, key, 'stock')]
    if len(items) >= 2:
        key = items[0][3]
        yield dict(id='working-capital', family='stock_delta', nav='营运资本占用',
                   eyebrow='期末与年初', question='哪些经营余额改变了资金占用？',
                   dates=[facts[key + '_prior']['period'], facts[key]['period']], items=items)


def candidates(ledger, sector):
    from source_publication import cited
    if sector == 'bank':
        figures = [bank_income_sankey_candidate(ledger), *bank_exhibits(ledger),
                   bank_parent_profit_change(ledger)]
    elif sector == 'industrial':
        figures = [industrial_profit_overview(ledger), gross_profit_change(ledger),
                   profit_quality(ledger), cash_reconciliation(ledger), *cash_flows(ledger),
                   *industrial_context(ledger)]
    else:
        return []
    eligible = []
    for fig in figures:
        if fig is None:
            continue
        try:
            check_dependencies(ledger, [*cited(fig), *fig.get('source_checkpoints', {}).values()])
        except ValueError as exc:
            if not str(exc).startswith('UNMAPPED_DEPENDENCY_BLOCKED'):
                raise
            continue
        eligible.append(fig)
    return eligible
