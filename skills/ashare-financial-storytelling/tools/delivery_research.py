"""Select a falsifiable filing question and compile only source-backed observations."""

from decimal import Decimal as D

import analysis_workbook as aw
from material_notes import findings, by_kind, parts, reconciled_investment
import research_evidence as evidence


WC = {
    'inventory_release': '存货调节',
    'operating_ar_change': '经营性应收调节',
    'operating_ap_change': '经营性应付调节',
}
LABELS = dict(
    WC,
    rev='营业收入',
    cogs='营业成本',
    operating_profit='营业利润',
    pretax='利润总额',
    income_tax='所得税费用',
    parent_net='归母净利润',
    adjusted_parent='扣非归母',
    net_profit='合并净利润',
    cash_capex='购建长期资产付现',
    cfo='经营现金净额',
    sales_cash='销售收现',
    purchase_cash='采购付现',
    cff='筹资现金净额',
    cash_close='期末现金及等价物',
    assets='资产合计',
    liabilities='负债合计',
    equity='所有者权益',
    inventory='存货',
    ar='应收账款',
    nci='少数股东损益',
    nonop_income='营业外收入',
    nonop_expense='营业外支出',
    other_income='其他收益',
    investment_income='投资收益',
    finance='财务费用',
    fx_gain='汇兑收益',
    op_inflow='经营流入',
    op_outflow='经营流出',
    cash_open='期初现金及等价物',
    cfi='投资现金净额',
    cash_fx='汇率影响',
    net_cash_change='现金净变动',
    lease='租赁负债',
    admin='管理费用',
    debt_repay='偿还债务',
    invest_outflow='投资流出合计',
    tax_paid='支付税费',
    employee_cash='职工付现',
    borrow_cash='借款收现',
)


def direction(n):
    return '增加' if n > 0 else '减少' if n < 0 else '持平'


ADJUSTED_CASH_LABEL = '经营现金净额（剔除合并现金表金融业务行）'


def adjusted_cash_terms(ledger):
    """The proven operand rows of cfo_ex_fin (printed CFO minus financial-business rows), or None.

    A group with a finance company must argue about operating cash on the adjusted basis that the
    capability gate approved, and the same terms must hold for both periods.
    """
    import research_capabilities as rc
    facts = ledger['facts']
    now, old = facts.get(rc.ADJUSTED_CFO), facts.get(rc.ADJUSTED_CFO + '_prior')
    if not now or not old or not rc.financial_subsidiary_separated(ledger):
        return None
    terms = [[k, int(s)] for k, s in now['derivation']['terms']]
    if [[k + '_prior', s] for k, s in terms] != [[k, int(s)] for k, s in old['derivation']['terms']]:
        return None
    return terms


def cash_rank(operating, investment):
    if operating+investment==0:
        return '净变动为零'
    if operating==investment:
        return '两项贡献相同'
    return '经营现金贡献更大' if abs(operating)>abs(investment) else '购建付现贡献更大'


def select(ledger, book, notes):
    """Each row is a signed sum of comparative changes. No unconstrained remainder."""
    pair = book.pair

    def delta(k):
        if not pair(k):
            # e.g. a restated comparative that the summary table does not prove for this line
            raise ValueError('DELIVERY_COMPARATIVE_PAIR_NOT_VERIFIED ' + k)
        now, old = pair(k)
        return now - old

    def impact(row):
        return sum(delta(k) * s for k, s in row[1])

    def line(k, sign=1):
        return [LABELS[k], [[k, sign]]]

    rows = []
    cash_row = line('cfo')
    if ledger.get('adjustment_table') and (pair('adjusted_parent') or pair('pretax')):
        if pair('adjusted_parent'):
            mode, target = 'quality', 'parent_net'
            question = '归母利润的变化，扣非后还成立吗？'
            rows = [
                line('adjusted_parent'),
                ['非经常损益净影响', [['parent_net', 1], ['adjusted_parent', -1]]],
            ]
            limit = '归母减扣非只识别非经常损益的净影响，不能把其他收益整行视作一次性利润。'
        else:
            mode, target = 'attribution', 'parent_net'
            question = '税前利润和归母利润为何不同步？'
            rows = [line('pretax'), ['税及少数股东合计影响', [['parent_net', 1], ['pretax', -1]]]]
            limit = '税前至归母的合计差异包含所得税与少数股东损益，不单独归因于税率。'
    elif (
        reconciled_investment(notes, ledger['facts'])
        and pair('cfi')
        and pair('cash_capex')
        and abs(delta('cfi')) > max(abs(delta('cfo')), abs(delta('cash_capex')))
    ):
        mode, target = 'liquidity', 'after_investing'
        question = '经营与投资合计现金变化，能用购建支出解释吗？'
        rows = [line('cfo'), line('cfi')]
        limit = '投资净额包括资产处置及金融安排，不能全部作为实体再投资。'
    elif (
        pair('cogs')
        and not by_kind(notes, 'presentation')
        and (by_kind(notes, 'product') or by_kind(notes, 'volume') or by_kind(notes, 'cost_reason'))
        and abs(delta('rev') - delta('cogs')) > abs(delta('parent_net')) / 2
        and delta('rev') != delta('cogs')
    ):
        mode, target = 'gross', 'gp'
        question = '营业收入和营业成本各怎样改变毛利？'
        rows = [line('rev'), ['营业成本影响', [['cogs', -1]]]]
        limit = '桥上先分开收入和成本。用两期平均毛利率和平均收入分解规模与毛利率影响，不用集团成本率推断产品盈利。'
    elif pair('income_tax') and pair('pretax') and abs(delta('income_tax')) > abs(delta('pretax')):
        mode, target = 'tax', 'net_profit'
        question = '净利润变化，来自经营还是税费？'
        rows = [line('pretax'), ['所得税影响', [['income_tax', -1]]]]
        limit = (
            '税前利润还包含投资与其他收益。所得税费用与实际缴税不同，缺税率调节证据时不能推断税收优惠变化。'
        )
    else:
        keys = ledger.get('cash_reconciliation_keys', [])
        can_split = (
            all(k in keys for k in WC)
            and all(pair(k) for k in ['net_profit', *keys])
            and all(sum(pair(k)[i] for k in ['net_profit', *keys]) == pair('cfo')[i] for i in (0, 1))
        )
        if can_split and max(abs(delta(k)) for k in WC) >= abs(delta('net_profit')):
            mode, target = 'conversion', 'cfo'
            question = '经营现金为何与利润反向变化？' if delta('net_profit') * delta('cfo') < 0 else '利润与营运资金怎样影响经营现金？'
            rows = [line('net_profit'), *[line(k) for k in WC]]
            others = [[k, 1] for k in keys if k not in WC]
            if others:
                # A mixed residual can have the opposite sign to depreciation.
                rows.extend([[ledger['facts'][k]['label'], [[k, 1]]] for k, _ in others])
            limit = '应收调节含经营性往来，不能等同于客户回款。存货调节也不能直接证明销售变化。'
        elif pair('cash_capex'):
            mode, target = 'reinvestment', 'surplus'
            question = (
                '购建后的现金余量，靠经营还是少付？'
                if delta('cash_capex') < 0
                else '经营现金能覆盖新增购建支出吗？'
            )
            adjusted = adjusted_cash_terms(ledger)
            cash_row = [ADJUSTED_CASH_LABEL, adjusted] if adjusted else line('cfo')
            rows = [cash_row, ['购建付现影响', [['cash_capex', -1]]]]
            limit = (
                '购建付现受付款进度影响。扣除购建后的余额没有计入收购、租赁与分红，不代表可自由分配的现金。'
            )
        else:
            mode, target = 'direct', 'cfo'
            rows = [line('op_inflow'), ['经营流出影响', [['op_outflow', -1]]]]
            question = '经营现金变化，收款还是支出更重要？'
            limit = '经营流入还含税费返还与其他往来，不能将流入变化都归于客户。'

    rows.sort(key=lambda r: -abs(impact(r)))
    net = sum(map(impact, rows))
    if target == 'surplus':
        expected = impact(cash_row) - delta('cash_capex')
    elif target == 'gp':
        expected = delta('rev') - delta('cogs')
    elif target == 'after_investing':
        expected = delta('cfo') + delta('cfi')
    else:
        expected = delta(target)
    if net != expected:
        raise ValueError('DELIVERY_CHANGE_DOES_NOT_CLOSE')
    if not net or not impact(rows[0]):
        raise ValueError('NO_MATERIAL_MOVEMENT')
    driver = next(r for r in rows if impact(r) * net > 0)
    rival = next((r for r in rows if impact(r) * net < 0), next(r for r in rows if r != driver))
    name = {'gp': '营业毛利', 'after_investing': '经营与投资合计净额', 'surplus': '购建后现金余量'}.get(
        target, LABELS.get(target)
    )
    answer = name + direction(net) + '，最大同向贡献来自' + driver[0] + '。'
    opposite = impact(rival) * net < 0
    rival_text = (
        '若只看' + rival[0] + '，会得到相反方向。它抵消了部分变动，不能解释最终方向。'
        if opposite
        else rival[0] + '也支持这一方向，但绝对贡献没有超过' + driver[0] + '。'
    )
    if mode=='reinvestment' and len(cash_row[1])>1:
        question='购建后余量变化，两种口径的主因相同吗？'
        investment=-delta('cash_capex')
        answer=('法定合并口径'+cash_rank(delta('cfo'),investment)+'，剔除金融行后'+
                cash_rank(impact(cash_row),investment)+'。')
        rival_text='同一笔购建款在两种口径下贡献相同，经营现金变动才是两者的差别。'
        limit+='下期即使仍有少付，若少付额小于剔除后的经营现金增量，经营改善的贡献就更大。'
    if mode == 'liquidity':
        rival_text = '若购建是投资变化的主要解释，购建影响应与投资净变化同向且占较大份额。' + (
            '实际方向相反。' if delta('cash_capex') * delta('cfi') > 0 else '需单列购建以外的投资收付。'
        )
    if mode == 'quality':
        rival_text = (
            '若归母变化来自持续经营，扣非应与之同向。实际两者方向相反，需先剥离非经常损益。'
            if delta('adjusted_parent') * net < 0
            else '扣非与归母同向，再比较两者幅度，不能将净差额外推为主营变化。'
        )
    if mode == 'tax':
        rival_text = '若税前经营变化占主导，利润总额的变动就应更大。实际税费变动的绝对额超过了税前变动。'
    if mode == 'conversion':
        rival_text += (
            '净利润与经营现金变化方向相反。应收、应付及存货的调节能改变当期现金表现，不能据此推断盈利改善。'
            if delta('net_profit') * delta('cfo') < 0 else
            '逐项固定应收、应付及存货调节，检验经营现金的变化是否主要来自利润。'
            if abs(delta('net_profit')) < abs(impact(driver))
            else '利润贡献也应与三项营运资金净影响比较。'
        )
    return dict(
        mode=mode,
        target=target,
        name=name,
        question=question,
        answer=answer,
        limit=limit,
        rival=rival_text,
        rows=rows,
        driver=rows.index(driver),
        challenger=rows.index(rival),
    )


def offset(first, rest):
    if not first:
        return '毛利持平。'
    if not rest:
        return '其余税前损益持平。'
    if first * rest > 0:
        return '与毛利变化同向。'
    if abs(first) == abs(rest):
        return '完全抵消毛利变动。'
    return '部分抵消毛利变动。' if abs(rest) < abs(first) else '抵消毛利变动后，税前利润变动方向反转。'


def build(ledger, wb, notes):
    issuer, facts = ledger['issuer'], ledger['facts']
    if wb.get('route_blockers'):
        raise ValueError(str(wb['route_blockers']))
    if wb['sector_route'] != 'industrial' or issuer['statement_format'] != 'general':
        raise ValueError('DELIVERY_SECTOR_NOT_SUPPORTED')
    book = aw.Book(ledger)
    pair = book.pair
    if not all(pair(k) for k in ('rev', 'parent_net', 'cfo')):
        raise ValueError('INSUFFICIENT_COMPARABLE_HEADLINES')
    lead = select(ledger, book, notes)
    calcs = [aw.yoy_calc('line_' + str(i), terms, book) for i, (_, terms) in enumerate(lead['rows'])]
    driver, rival = (calcs[lead[x]] for x in ('driver', 'challenger'))
    # If an economic difference contains the rival's operand, take the
    # non-overlapping disclosed leg as the comparator for the brief.
    if not set(aw.calc_keys([rival])) - set(aw.calc_keys([driver])):
        # Reconcile the net to two disjoint measurements. The difference
        # itself is displayed, but not offered as independent evidence.
        driver = aw.yoy_calc('headline', [(lead['target'], 1)], book)
        calcs.append(driver)
    values = {}

    def value(key, terms, *, denominator=None):
        amount = sum(D(facts[k]['yuan']) * s for k, s in terms)
        if denominator:
            amount = amount * 100 / D(facts[denominator]['yuan'])
        values[key] = dict(terms=terms, denominator=denominator, result=str(amount))
        return amount

    for k in LABELS:
        if k not in facts:
            continue
        value(k, [[k, 1]])
        if pair(k, facts[k]['type']):
            value('d_' + k, [[k, 1], [k + '_prior', -1]])
    if 'q3_rev' in facts:
        value('q3_rev', [['q3_rev', 1]])
        value('first_half', [['rev', 1], ['q3_rev', -1]])
    for i, calc in enumerate(calcs):
        value(calc['id'], [[k, int(s)] for k, s in calc['terms']])
    value('net', [term for c in calcs[: len(lead['rows'])] for term in values[c['id']]['terms']])

    def num(key):
        return D(values[key]['result'])

    def has(*keys):
        return all(k in values for k in keys)

    gross = value('gp', [['rev', 1], ['cogs', -1]])
    # the reinvestment lead argues on its own cash row (adjusted CFO for a group with a finance company)
    cash_terms = (next(t for _, t in lead['rows'] if t != [['cash_capex', -1]])
                  if lead['mode'] == 'reinvestment' else [['cfo', 1]])
    balance = value('surplus', [*cash_terms, ['cash_capex', -1]])
    value('debt_pct', [['liabilities', 1]], denominator='assets')
    if not gross or not has(
        'pretax', 'net_profit', 'income_tax', 'cash_close', 'cff', 'sales_cash', 'purchase_cash'
    ):
        raise ValueError('INSUFFICIENT_CORE_CELLS')
    segments = ledger.get('segments') or []
    for segment in notes['comparable_segments']:
        for k in ('rev', 'cost'):
            key = segment[k]
            value('d_' + key, [[key, 1], [key + '_prior', -1]])
    business = '营业收入{rev}，扣除成本{cogs}，留下毛利{gp}。'
    if notes['comparable_segments']:
        business += '同一分类下两期收入和成本均与合并表相符。'
    elif parts(notes, facts):
        business += '本期合同分类与相应收入和成本小计相符。上期没有完成同维度核验，不拆产品同比毛利。'
    elif segments and all(s.get('rev') in facts and s.get('cost') in facts for s in segments):
        best = max(segments, key=lambda s: book.flow(s['rev']) - book.flow(s['cost']))
        value('segment_profit', [[best['rev'], 1], [best['cost'], -1]])
        business += (
            '披露的同一分类里，'
            + best['label']
            + '贡献毛利最多，为{segment_profit}。本期规模不能替代增长归因。'
        )
    elif any(k.startswith(('region','channel','main_')) and k.endswith('_rev') for k in facts):
        business += '分别核对业务、地区与渠道的已披露列。只有两期范围与成本都闭合，才能解释该维度的毛利变化。'
    else:
        business += '未取得同一维度下能与合并成本闭合的分项，不能断定具体产品或渠道的贡献。'
    operating = '营业利润{operating_profit}，利润总额{pretax}，扣除所得税{income_tax}，合并净利{net_profit}。'
    if has('d_cogs'):
        gp_delta = value('d_gp', [['rev', 1], ['rev_prior', -1], ['cogs', -1], ['cogs_prior', 1]])
        operating += '收入同比变动{d_rev}，成本变动{d_cogs}，毛利变动{d_gp}。'
        if has('d_pretax'):
            other = value(
                'below_gp',
                [
                    ['pretax', 1],
                    ['pretax_prior', -1],
                    ['rev', -1],
                    ['rev_prior', 1],
                    ['cogs', 1],
                    ['cogs_prior', -1],
                ],
            )
            operating += '其余税前损益合计变动{below_gp}，' + offset(gp_delta, other)
        if has('d_fx_gain') and num('d_fx_gain') != 0:
            operating += '利润表单列汇兑收益同比变动{d_fx_gain}，影响税前损益，不能混入产品毛利。'
        from profit_drivers import rank
        ranked = rank(ledger) if has('d_operating_profit') else []
        if ranked:
            top = next((r for r in ranked if r['flip']),ranked[0])
            value('material_move',[[k+s,c*m] for k,c in top['terms'] for s,m in (('',1),('_prior',-1))])
            operating += '营业利润同比变动{d_operating_profit}，其中'+top['label']+'贡献{material_move}。'
        elif has('d_other_income'):
            operating += '其中其他收益变动{d_other_income}，需查补助明细才能判断持续性。'
    else:
        operating += '收入同比变动{d_rev}。成本的比较基础未单独证实，不拆同比毛利。'
    quality = '归母净利润{parent_net}，同比变动{d_parent_net}。'
    if has('q3_rev'):
        quality += (
            '前三季度收入中，上半年按累计减单季为{first_half}，第三季度为{q3_rev}，不按时间占比分摊成本。'
        )
    if has('adjusted_parent'):
        value('exception', [['parent_net', 1], ['adjusted_parent', -1]])
        quality += '扣非归母{adjusted_parent}，两者相差{exception}。'
        if has('d_adjusted_parent'):
            value('exception_prior', [['parent_net_prior',1],['adjusted_parent_prior',-1]])
            quality += '上期归母减扣非为{exception_prior}。扣非同比变动{d_adjusted_parent}，' + (
                '与归母方向相反，归母变化不能代表经常性盈利。'
                if num('d_adjusted_parent') * num('d_parent_net') < 0
                else '需区分经营结果与非经常损益的幅度。'
            )
        else:
            quality += '没有同口径扣非比较金额，不从百分比还原。'
    else:
        quality += '未核到同口径扣非金额，盈利的持续性仍待检验。'
    cash = '经营现金{cfo}，同比变动{d_cfo}。'
    gap = value('cash_gap', [['cfo', 1], ['net_profit', -1]])
    cash += '相对合并净利的差额为{cash_gap}。'
    if has('d_net_profit'):
        cash += '合并净利变动{d_net_profit}，' + (
            '与现金方向相反。' if num('d_net_profit') * num('d_cfo') < 0 else '与现金变化需分开看。'
        )
    if num('net_profit') > 0:
        value('conversion', [['cfo', 1]], denominator='net_profit')
        cash += '本期经营现金与合并净利润之比为{conversion}。'
    if any(r['kind'] == 'cash_columns' for r in notes['records']):
        cash += '列报变化按本次合并现金流量表核对，原披露分项不参与计算。'
    elif has('d_sales_cash', 'd_purchase_cash'):
        cash += '销售收现变动{d_sales_cash}，采购付现变动{d_purchase_cash}。收付含税且可能跨期，不能将销售收现等同本期收入。'
    else:
        cash += '本期销售收现{sales_cash}，采购付现{purchase_cash}，不将未核比较期的收付明细用于解释变动。'
    if has('d_sales_cash', 'd_purchase_cash'):
        value(
            'trading',
            [
                ['sales_cash', 1],
                ['sales_cash_prior', -1],
                ['purchase_cash', -1],
                ['purchase_cash_prior', 1],
            ],
        )
        cash += '两项收付之差同比变动{trading}，其余收支仍会改变净额。'
    wc = [k for k in WC if has('d_' + k)]
    working = ''
    if wc:
        working += '补充资料中，' + '、'.join(WC[k] + '同比贡献{d_' + k + '}' for k in wc) + '。'
        if 'operating_ar_change' in wc:
            working += '应收调节范围宽于应收账款，不能据此确认客户账期变化。'
    for k in ('ar', 'inventory'):
        if has('d_' + k):
            working += LABELS[k] + '较年初变动{d_' + k + '}。'
    if has('d_inventory'):
        working += '存货金额同时受数量、单位成本和跌价影响，不能据此判定各品类库存数量都在下降。'
    working += '期末余额受范围及非现金变动影响，不能代替现金流调节。'
    if lead['mode'] == 'conversion' and 'd_operating_ar_change' in values:
        without = value(
            'without_ar',
            [['cfo', 1], ['cfo_prior', -1], ['operating_ar_change', -1], ['operating_ar_change_prior', 1]],
        )
        working += '若应收调节保持上期水平，其他项不变，则经营现金同比变动为{without_ar}。'
        if without * num('d_cfo') < 0:
            working += '方向翻转，说明应收变化对本期结果至关重要。'
    if 'd_operating_ap_change' in values:
        value('without_ap', [['cfo',1],['cfo_prior',-1],['operating_ap_change',-1],['operating_ap_change_prior',1]])
        working += '若经营性应付调节维持上期水平，其他项不变，合并经营现金同比变动为{without_ap}。付款时点改变也能影响现金。'
        if num('without_ap') * num('d_cfo') < 0:
            working += '去掉应付调节增量后方向反转，需核对下期是否回转。'
    if len(wc) == 3:
        wc_change = value('wc_change', [[k + s, sign] for k in WC for s, sign in [('', 1), ('_prior', -1)]])
        working += '三项合计影响{wc_change}。'
        major = max(wc, key=lambda k: abs(num('d_' + k)))
        working += '其中' + WC[major] + '变动最大。'
        if major == 'inventory_release':
            working += (
                '存货调节从释放转为占用。'
                if num('inventory_release') < 0 < num('inventory_release') - num('d_inventory_release')
                else '应联查产成品结构与跌价准备。'
            )
    if len(cash_terms)>1:
        value('group_surplus', [['cfo',1],['cash_capex',-1]])
    scope = ADJUSTED_CASH_LABEL if len(cash_terms)>1 else '经营现金'
    invest = scope+'扣除长期资产购建付现{cash_capex}后，余额为{surplus}，' + (
        '足以覆盖这项支出。' if balance >= 0 else '存在资金缺口。'
    )
    if has('d_cash_capex'):
        change = value(
            'd_surplus', [[name, sign] for key, weight in [*cash_terms, ['cash_capex', -1]]
                          for name, sign in ((key, weight), (key+'_prior', -weight))]
        )
        invest += '购建付现同比变动{d_cash_capex}，扣后余量变动{d_surplus}。'
        cash_change = change + num('d_cash_capex')
        if change > 0 and cash_change <= 0:
            invest += '余量扩大靠购建少付，经营现金并未改善。付款时点与项目完工进度可能不同。'
        elif change < 0 and cash_change > 0:
            invest += '新增购建超过经营现金增量，留给其他支出的空间反而缩小。'
    capital = '期末负债{liabilities}，占资产{debt_pct}。筹资现金净额{cff}，期末现金及等价物{cash_close}。'
    if has('d_borrow_cash'):
        capital += '取得借款收现变动{d_borrow_cash}，借入和偿还须分开看。'
    if has('d_liabilities'):
        capital += '负债较年初变动{d_liabilities}，其中还可能包括经营性应付，不代表等额新增借款。'
    if has('lease'):
        capital += '租赁负债{lease}，购建口径未扣未来租金。'
    capital += (
        '筹资净流出也在消耗现金。' if num('cff') < 0 else '期末现金还须区分筹资来源。'
    ) + '缺少逐笔到期安排与可用现金核对，不能推定偿债安全。'
    if has('d_pretax', 'd_income_tax'):
        operating += (
            '税前变动{d_pretax}，减去税费变动{d_income_tax}，得到净利润变动{d_net_profit}。'
            if has('d_net_profit')
            else ''
        )
    if has('d_cash_capex'):
        invest += '仅凭购建付款不能指定对应项目。余量未扣并购、租赁与分红，不代表可分配现金。'
    if lead['mode'] == 'liquidity':
        invest += '投资净额{cfi}，同比变动{d_cfi}。'
    details = findings(notes, values, facts)
    sections = [
        ['利润从哪里来', business, operating],
        ['归母能否代表持续盈利', quality],
        ['利润兑现与资金占用', cash, working],
        ['再投资后的资金空间', invest, capital],
    ]
    period = issuer['fiscal_period']
    detailed = lead['mode'] == 'conversion'
    year, suffix = int(period[:4]), period[4:]
    next_suffix = {
        'FY': 'H1' if detailed else 'Q1',
        'Q1': 'H1',
        'H1': 'FY' if detailed else '9M',
        '9M': 'FY',
    }[suffix]
    future = str(year + int(suffix == 'FY')) + next_suffix
    baseline = calcs[lead['driver']]
    next_metric = lead['rows'][lead['driver']][0]
    sign = D(baseline['expected_yuan']) > 0
    window = {'Q1': '第一季度', 'H1': '半年报', '9M': '前三季度', 'FY': '年报'}
    lead['test'] = (
        future[:4]
        + '年'
        + window[next_suffix]
        + '披露后，按该期累计与可比上年同期重算。若'
        + lead['name']
        + '仍'
        + direction(num('net'))
        + '，而'
        + next_metric
        + '同比贡献'
        + ('不大于零' if sign else '不小于零')
        + '，或贡献仍同向但被其他项追平或超过，就撤回单独主导判断。若比较基础变化或缺明细，暂不判定。'
    )
    links = {
        'quality': ['exception', 'cash_reason'],
        'gross': ['gross', 'volume', 'product', 'cost_reason', 'segment_change'],
        'liquidity': ['investing', 'comparable', 'presentation'],
        'reinvestment': ['cash_quality', 'operations', 'funding'],
        'conversion': ['cash_quality', 'cash_reason', 'direct'],
    }
    decisive = [i for i, item in enumerate(details) if item['kind'] in links.get(lead['mode'], [])]
    priority = {
        'liquidity': 'investing',
        'gross': 'gross',
        'reinvestment': 'cash_quality',
        'quality': 'exception',
    }
    decisive.sort(key=lambda i: details[i]['kind'] != priority.get(lead['mode']))
    lead['observations'] = decisive
    required = {
        'gross': {'volume', 'segment_change'},
        'liquidity': {'investing'},
        'quality': {'exception'},
        'reinvestment': {'cash_quality'},
        'conversion': {'direct', 'cash_quality'},
    }
    lead['grade'] = (
        'SUPPORTED'
        if required.get(lead['mode'], set()) & {details[i]['kind'] for i in decisive}
        else 'NARROW'
    )
    if lead['mode'] == 'gross':
        lead['rival'] = (
            '收入与成本按本期减上期计算，成本取反。收入也受售价和品类结构影响，不能把收入贡献直接视作销量贡献。'
        )
    if lead['mode'] == 'reinvestment' and 'wc_change' in values:
        lead['rival'] += ' 经营现金还受营运资金调节影响，不能把利润增减直接代入。'
    questions = [
        (['rev', 'cogs'], business),
        (['rev', 'parent_net'], quality),
        (['pretax', 'income_tax'], operating),
        (['net_profit', 'parent_net'], quality + '不由税前水平推断经营质量。'),
        (['cfo', 'sales_cash'], cash),
        (['cash_capex', 'cfo'], invest),
        (['liabilities', 'cff'], capital),
        (aw.calc_keys([driver, rival]), lead['test']),
    ]
    support = sorted({k for expr in values.values() for k, _ in expr['terms']} | {'assets'})
    thesis = dict(
        id='mechanism',
        question=lead['question'],
        conclusion=lead['answer'],
        mechanism=lead['limit'],
        observations=[details[i] for i in decisive],
        strongest_alternative=lead['rival'],
        evidence_status='ACCOUNTING_ATTRIBUTION',
        calculations=calcs,
        source_fact_keys=support,
        argument=dict(driver=driver['id'], rival=rival['id']),
        discriminating_evidence=dict(status='SOURCE_FACTS', source_fact_keys=aw.calc_keys([rival])),
        next_disclosure_test=dict(
            period=future,
            metric=next_metric + '对同比变动的贡献',
            metric_terms=lead['rows'][lead['driver']][1],
            baseline_calc=baseline['id'],
            baseline_yuan=baseline['expected_yuan'],
            threshold_yuan='0',
            net_direction=direction(num('net')),
            period_alignment='NEXT_YTD_VS_PRIOR_YEAR_SAME_INTERVAL',
            comparison=str(int(future[:4]) - 1) + next_suffix,
            operator='LE' if sign else 'GE',
            falsifies_when=lead['test'],
        ),
    )
    brief = aw.brief_draft(ledger, wb)
    brief.update(
        status='OFFLINE_RESEARCH',
        theses=[thesis],
        question_review={
            'Q' + str(i): dict(decision='B', answer=a, source_fact_keys=k, thesis_id='mechanism')
            for i, (k, a) in enumerate(questions, 1)
        },
    )
    brief['editorial_selection'] = dict(
        version=2,
        lead_thesis_id='mechanism',
        candidates=[
            dict(
                question=lead['question'],
                decision='lead',
                source_fact_keys=aw.calc_keys(calcs),
                rationale=lead['answer'],
            ),
            dict(
                question='期末资金能否说明经营改善？',
                decision='support',
                source_fact_keys=['cff', 'cash_close'],
                rationale=capital,
            ),
        ],
        lead_exhibit=dict(
            figure_id='effects',
            answer=lead['answer'],
            alternative='两期水平并排比较',
            tradeoff='同一零轴同时保留相反贡献及净影响，原始水平另列源表。',
        ),
    )
    brief['workbook_review'] = {}
    for t in wb['tensions']:
        overlap = set(t['source_fact_keys']) & set(support)
        match = max(questions[:-1], key=lambda x: len(set(x[0]) & overlap))
        brief['workbook_review'][t['id']] = dict(
            decision='support' if overlap else 'defer',
            thesis_id='mechanism',
            reason=t['headline']
            + '。'
            + (match[1] if overlap else '缺少可逐格核对的同口径分项，不对本项作经营归因。'),
        )
    evidence.validate(ledger, brief)
    from research_depth import check_story

    check_story(sections)
    # Reported comparative values are a separate dataset from the YTD ledger.
    table = ledger.get('adjustment_table', {})
    comparisons = []
    for k, row in table.items():
        for group in ('quarter', 'cumulative'):
            if row[group]:
                amounts = [D(n['printed'].replace(',', '')) for n in row[group]]
                comparisons.append(
                    dict(
                        key=k,
                        period=group,
                        label=LABELS[k],
                        page=row['page'],
                        amounts=[str(x) for x in amounts],
                        change=str(amounts[0] - amounts[2]),
                    )
                )
    if table and not {'rev', 'parent_net', 'cfo'} <= table.keys():
        raise ValueError('INCOMPLETE_RESTATEMENT')
    if comparisons:
        q, y = [D(r['change']) for r in comparisons if r['key'] == 'parent_net']
        quality += '按调整后基数，归母单季' + direction(q) + '、累计' + direction(y) + '。'
        if q * y < 0:
            quality += '单季与累计方向相反，不能把前期积累外推为当前趋势。'
        if q * y < 0:
            lead['rival'] += (
                '归母单季' + direction(q) + '、累计' + direction(y) + '，单季结果不支持把累计方向直接外推。'
            )
        sections[1][1] = quality
        brief['theses'][0]['strongest_alternative'] = lead['rival']
    story = dict(
        composition='OFFLINE_EVIDENCE_ONLY',
        scope='PRIMARY_FILING_ONLY',
        peers=[],
        period=period,
        issuer=issuer['code'],
        name=issuer['name'],
        sha256=issuer['filing_sha256'],
        lead=lead,
        sections=sections,
        values=values,
        future=future,
        comparisons=comparisons,
        findings=details,
    )
    from research_panels import edit

    edit(story, notes, ledger)
    brief['research_sections'] = story['discussion']
    brief['evidence_panels'] = story['panels']
    brief['cover'] = story['cover']
    return brief, story
