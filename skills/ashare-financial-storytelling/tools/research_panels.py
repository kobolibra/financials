"""Choose question-specific exhibits and competing explanations from comparable facts."""

from decimal import Decimal as D
from material_notes import amount, reconciled_investment
from analysis_workbook import Book


def compose(ledger, notes, story):
    book = Book(ledger)
    f = ledger['facts']
    v = story['values']
    lead = story['lead']
    N = lambda k: D(v[k]['result'])
    panels = []

    def direction(x):
        return '增加' if x > 0 else '减少' if x < 0 else '持平'

    def movement(x):
        return direction(x) + (amount(abs(x)) if x else '')

    def pair(k):
        return book.pair(k, f[k]['type']) if k in f else None

    def add(kind, chapter, question, answer, rival, test, rows, keys=(), source=None):
        pages = sorted({f[k]['page'] for k in keys} | {r['page'] for r in (source or {}).get('rows', [])})
        panels.append(
            dict(
                kind=kind,
                chapter=chapter,
                question=question,
                answer=answer,
                rival=rival,
                test=test,
                keys=list(keys),
                pages=pages,
                source=source,
                rows=[[label, *map(str, nums)] for label, *nums in rows],
            )
        )

    def paired(keys):
        return [k + s for k in keys for s in ('', '_prior')]

    def delta(k):
        a, b = pair(k)
        return a - b

    def pct(x):
        return f'{x:.2f}%'

    # Channel, geography and product are separate views, never summed.
    for table in notes.get('axes', []):
        kind, axis = table['kind'], table['axis']
        rs = [(r['label'], *map(D, r['amounts'])) for r in table['rows']]
        if kind == 'mix':
            rows = sorted([(k, 100 * (a - b) / a) for k, a, b in rs], key=lambda r: -r[1])
            best = rows[0][0]
            scale, a, b = max(rs, key=lambda r: r[1])
            share = 100 * a / sum(x[1] for x in rs)
            gp = sum(x[1] - x[2] for x in rs)
            if not gp:
                continue
            add(
                'mix',
                1,
                '按' + axis + '看，哪里的毛利率更高？',
                ('只覆盖已列示项目。' if table.get('scope')=='partial' else '') +
                f'{scale}占该表收入的{pct(share)}，贡献毛利的{pct(100*(a-b)/gp)}。'
                + f'{best}的毛利率为{pct(rows[0][1])}，与{rows[-1][0]}相差{rows[0][1]-rows[-1][1]:.2f}个百分点。',
                '若增长集中在低毛利率一侧，收入扩张也可能伴随综合毛利率下降。只有当期截面，不能量化结构变化的贡献。',
                '下一份同维度明细同时核对收入份额与各自毛利率，区分内部盈利变化与份额迁移。',
                rows,
                source=table,
            )
        else:
            rs.sort(key=lambda r: -abs(r[1] - r[2]))
            top, x, y = rs[0]
            total = sum(a - b for _, a, b in rs)
            if kind == 'partial':
                question = '经营性往来对现金变化有多大影响？'
                answer = f'{top}一项同比影响为{amount(x-y)}，图列各项合计影响为{amount(total)}。'
                rest = N('d_cfo') - (x - y)
                answer += f'仅将{top}调节固定在上年同期，经营现金同比将{movement(rest)}。'
                rival = '只比较能够复核的调节项。补充资料未逐项闭合，不列完整利润转现金桥。'
                test = '下一期同时核对经营性应收和应付调节，观察二者能否继续相互抵消。'
            elif kind == 'stock':
                question = '存货的变化集中在哪一环？'
                answer = f'存货账面价值较年初{movement(total)}，其中{top}{movement(x-y)}。'
                rival = '增加可能来自数量、单价或减值变化。存货余额的差额不能替代现金流量表的存货调节。'
                test = f'下期核对{top}余额与销售、跌价准备是否同步。'
            elif kind == 'related':
                question = axis + '有多少变化？'
                answer = f'以下{len(rs)}家关联方合计{movement(total)}。其中{top}{movement(x-y)}。'
                rival = '只列本期金额靠前且有两期数的交易，不代表全网或全部客户。不能把合并收入的变化只归于终端需求。'
                test = '下次核对同一组交易与合并收入的方向是否继续一致。'
            else:
                question = axis + '的增长与收缩抵消了多少？'
                answer = f'{top.removesuffix("收入")}收入{movement(x-y)}，同表其余项目合计{movement(total-x+y)}，净变动为{amount(total)}。'
                rival = '收入份额不能代替利润份额。没有两期同维度成本就无法判定哪一项贡献了更多毛利。'
                test = f'下一次核对剔除{top}后其余收入合计的方向。'
                for r in table['rows']:
                    if 'zero_margin' in r:
                        answer += r['label'] + '本期收入与成本相等，毛利为零。'
                        rival = '本期零毛利业务会扩大收入分母。缺上期同口径成本，不能将集团毛利率的全部变化归给结构。'
            add(
                kind,
                3 if kind in ('partial', 'stock') else 1,
                question,
                answer,
                rival,
                test,
                rs,
                source=table,
            )
    if 'd_gp' in v and pair('rev') and min(pair('rev')) > 0:
        r, r0 = pair('rev')
        c, c0 = pair('cogs')
        old = (r0 - c0) / r0
        a = ((r - r0) * (old+(r-c)/r)/2).quantize(D('0.01'))
        b = N('d_gp') - a
        rec = any(item['kind'] == 'presentation' for item in story['findings'])
        if not rec:
            add(
                'split',
                1,
                '规模与毛利率，哪一项更重要？',
                f'按两期平均毛利率 {pct(50*(old+(r-c)/r))} 计算，收入规模变化使毛利{movement(a)}。本期毛利率为 {pct(100*(r-c)/r)}，按两期平均收入计算的率差影响为{amount(b)}。',
                '规模包含销量、售价和品类组合。若只看收入增减，会漏掉每元收入留下的毛利变化。',
                '下期若毛利仍沿原方向变化，比较按两期平均毛利率计算的规模贡献与实际增量。',
                [('收入规模', a), ('毛利率变化', b), ('毛利净变动', a + b)],
                paired(['rev', 'cogs']),
            )
        if rec and pair('admin'):
            expense = delta('admin') + delta('cogs')
            add(
                'reclass',
                1,
                '管理费用下降，成本真的省下了吗？',
                '把重分类两端放回一起，合计支出'
                + movement(expense)
                + '。收入扣除这两项后'
                + movement(delta('rev') - expense)
                + '。',
                '单看管理费用会高估节约。合看可以消除两项间搬移的影响，仍不能隔离折旧、运量或采购单价。',
                '下期按同样合并范围比较两项支出合计占收入的比例。',
                [('营业成本', delta('cogs')), ('管理费用', delta('admin')), ('合计支出', expense)],
                paired(['cogs', 'admin', 'rev']),
            )
        levels = [('营业利润率', 'operating_profit'), ('税前利润率', 'pretax'), ('合并净利率', 'net_profit')]
        if all(pair(k) for _, k in levels):
            rows = [(label, 100 * pair(k)[0] / r, 100 * pair(k)[1] / r0) for label, k in levels]
            if not rec:
                rows.insert(0, ('毛利率', 100 * (r - c) / r, 100 * old))
            dx = rows[-1][1] - rows[-1][2]
            add(
                'margin',
                2,
                '每百元收入，最后能留下多少？',
                '合并净利率从'
                + pct(rows[-1][2])
                + '变为'
                + pct(rows[-1][1])
                + f'，相差{abs(dx):.2f}个百分点。'
                + '从毛利到税前，其余损益合计对增量的影响为'
                + amount(delta('pretax') - N('d_gp'))
                + '。',
                '净利率还受税负影响。若税前与税后不同步，不能只从成本解释净利变化。',
                '下一期若净利率改善而税前利润率走低，优先核对税费与递延所得税。',
                rows,
                paired(['rev', 'cogs', *[k for _, k in levels]]),
            )
    if pair('adjusted_parent') and lead['mode'] != 'quality':
        a, b = delta('parent_net'), delta('adjusted_parent')
        add(
            'quality',
            2,
            '扣除非经常项目，盈利方向变了吗？',
            '归母净利润'
            + movement(a)
            + '，扣非后'
            + movement(b)
            + '。非经常净影响的变化'
            + (
                '抵消了部分扣非变动。'
                if (a - b) * b < 0 and a * b > 0
                else '改变了利润方向。' if a * b < 0 else '与扣非变化同向或持平。'
            ),
            '扣非仍包括经营中的价格、费用和减值波动，不等于可稳定重复的利润。',
            '下期若归母与扣非变化方向相反，应复核非经常项目能否延续。',
            [('扣非归母', b), ('非经常净影响', a - b), ('归母变动', a)],
            paired(['parent_net', 'adjusted_parent']),
        )
    expenses = {
        'selling': '销售费用',
        'admin': '管理费用',
        'rd_expense': '研发费用',
        'finance': '财务费用',
        'tax_surcharge': '税金及附加',
    }
    costs = sorted(
        [
            (label, -delta(k), k)
            for k, label in expenses.items()
            if pair(k) and not (k == 'admin' and any(x['kind'] == 'reclass' for x in panels))
        ],
        key=lambda x: -abs(x[1]),
    )
    if len(costs) > 1:
        label, eff, k = costs[0]
        detail = ''
        keys = [x[2] for x in costs]
        if k == 'finance' and pair('interest_expense') and pair('interest_income'):
            detail = (
                '其中利息支出减利息收入的差额'
                + movement(delta('interest_expense') - delta('interest_income'))
                + '。'
            )
            keys += ['interest_expense', 'interest_income']
        add(
            'cost',
            2,
            '哪项费用对营业利润影响最大？',
            '列示项目中，' + label + '变动最大，对营业利润的影响为' + amount(eff) + '。' + detail,
            '图中只比较可核对的费用项。减值、投资收益和其他损益也会改变营业利润，不能把几项相加当作完整利润桥。',
            '下期比较' + label + '与收入的相对变化，检查费用压力是否持续。',
            [(label, x) for label, x, k in costs],
            paired(keys),
        )
    wc = {
        'inventory_release': '存货',
        'operating_ar_change': '经营性应收',
        'operating_ap_change': '经营性应付',
    }
    adjustments = ledger.get('cash_reconciliation_keys', [])
    if adjustments and all(k in f for k in adjustments) and len(set(adjustments)) == len(adjustments):
        groups = [
            ('折旧与摊销', [k for k in adjustments if k == 'depreciation' or 'amort' in k]),
            *[(wc[k], [k]) for k in wc if k in adjustments],
        ]
        other = [k for k in adjustments if not any(k in block for _, block in groups)]
        groups.append(('其余已披露调节', other))
        groups = [(name, keys) for name, keys in groups if keys]
        rows = [(name, sum(D(f[k]['yuan']) for k in block)) for name, block in groups]
        if sum(x for _, x in rows) + N('net_profit') == N('cfo'):
            item, x = max(rows, key=lambda r: abs(r[1]))
            add(
                'realization',
                3,
                '本期利润如何兑现成现金？',
                '从合并净利到经营现金，差额为'
                + amount(N('cfo') - N('net_profit'))
                + '。其中'
                + item
                + '的影响最大，为'
                + amount(x)
                + '。',
                '折旧摊销加回没有带来额外收款。若把本期调节额误作同比贡献，就会混淆现金水平和变化。',
                '下一份补充资料中，对照净利、非现金调节与经营性往来的方向。',
                [('合并净利', N('net_profit')), *rows, ('经营现金', N('cfo'))],
                ['net_profit', *adjustments, 'cfo'],
            )
            panels[-1]['blocks'] = dict(groups)
    changes = sorted([(label, delta(k), k) for k, label in wc.items() if pair(k)], key=lambda r: -abs(r[1]))
    if changes:
        label, x, k = changes[0]
        rest = N('d_cfo') - sum(r[1] for r in changes)
        add(
            'working',
            3,
            '若经营往来的调节不变，现金还会同向吗？',
            '图列调节中，绝对变化最大的是'
            + label
            + '调节，贡献'
            + amount(x)
            + '。若图中各项维持上期水平，其余不变，经营现金将'
            + movement(rest)
            + '。'
            + (
                '方向会反转。'
                if rest * N('d_cfo') < 0
                else '原来的方向仍成立。' if rest * N('d_cfo') > 0 else ''
            ),
            '这是现金流量表补充资料中的调节量。经营性应收范围宽于应收账款，不能单独证明客户提前付款。',
            '下一份现金流补充资料若显示' + label + '的贡献反向，复查扣除这些调节后的现金趋势。',
            [(label, x) for label, x, k in changes],
            paired([r[2] for r in changes] + ['cfo']),
        )
    if pair('cash_capex') and lead['mode'] != 'reinvestment':
        residual = N('surplus')
        change = delta('cfo') - delta('cash_capex')
        add(
            'cover',
            4,
            '购建支出之后，还剩多少经营现金？',
            '经营现金'
            + movement(delta('cfo'))
            + '，购建付款'
            + movement(delta('cash_capex'))
            + '。扣除购建后'
            + ('余下' if residual >= 0 else '仍缺')
            + amount(abs(residual))
            + '，同比'
            + movement(change)
            + '。',
            '付款节奏可能与投产错开。差额尚未扣除并购、租赁及分红，不能视作可分配现金。',
            '下期若购建恢复而经营现金未跟上，重新核对余量能否覆盖资金需求。',
            [
                ('经营现金', *pair('cfo')),
                ('购建付现', *pair('cash_capex')),
                ('扣后余量', residual, residual - change),
            ],
            paired(['cfo', 'cash_capex']),
        )
    legs = {'cfo': '经营活动', 'cfi': '投资活动', 'cff': '筹资活动', 'cash_fx': '汇率影响'}
    keys = [k for k in legs if k in v]
    gap = N('cash_close') - N('cash_open')
    if sum(N(k) for k in keys) == gap:
        top = max(keys, key=lambda k: abs(N(k)))
        add(
            'cash',
            4,
            '期末现金的变化来自哪里？',
            '期初现金及等价物'
            + amount(N('cash_open'))
            + '，期末'
            + amount(N('cash_close'))
            + '。其中'
            + legs[top]
            + '的净额绝对值最大。若剔除筹资收支，现金将'
            + movement(gap - N('cff'))
            + '。',
            '筹资净额包括还本、借款与分配。现金等价物与货币资金的范围不同，期末余额不能直接当作偿债空间。',
            '下期比较不含筹资的现金变化与实际净变化，若前者转负而余额仍上升，须查资金来源。',
            [(legs[k], N(k)) for k in keys] + [('净变动', gap)],
            keys + ['cash_open', 'cash_close'],
        )
    debts = {
        'short_debt': '短期借款',
        'current_debt': '一年内到期的非流动负债',
        'long_debt': '长期借款',
        'lease': '租赁负债',
    }
    rows = [(label, *pair(k)) for k, label in debts.items() if pair(k)]
    if len(rows) >= 2:
        line, a, b = max(rows, key=lambda r: abs(r[1] - r[2]))
        add(
            'debt',
            4,
            '负债期限结构哪里变动最大？',
            line + '较年初' + movement(a - b) + '。同期筹资现金净额为' + amount(N('cff')) + '。',
            '到期重分类也会改变长短端余额，不能视作等额借款或偿付。这里只列两端都有披露的项目，不代表全部债务。',
            '下期若短端继续增加，同时购建后余量收窄，优先检查偿付安排和现金限制。',
            rows,
            paired([k for k in debts if pair(k)]) + ['cff'],
        )
    if story['comparisons']:
        rows = [
            (r['label'] + ('单季' if r['period'] == 'quarter' else '累计'), D(r['change']))
            for r in story['comparisons']
            if r['key'] in ('parent_net', 'adjusted_parent')
        ]
        add(
            'quarter',
            2,
            '单季是否支持累计趋势？',
            '归母净利润单季' + movement(rows[0][1]) + '，累计' + movement(rows[1][1]) + '。',
            '单季已经包含在累计数内，两者不可相加。图中只用调整后对照列。',
            '年报披露后用全年减累计核对第四季度，若基准改变则不作差。',
            rows,
            paired(['parent_net']),
        )
        panels[-1]['pages'] = sorted({r['page'] for r in story['comparisons']})
    cash_rows = [r for r in notes['records'] if r['kind'] == 'cash_columns']
    if cash_rows:
        a, b, c, d, e, _, net = [D(r['current_yuan']) - D(r['comparison_yuan']) for r in cash_rows]
        add(
            'payments',
            3,
            '流入能否抵消采购与税费压力？',
            '经营流入' + movement(a) + '，购货及税费合计付款' + movement(b + d) + '。',
            '同表差额可核，不能倒推各行重述前数或将全部采购变动归给涨价。',
            '下一期对照购货付现和销售收现的差额。',
            [('流入', a), ('采购', -b), ('税费', -d), ('职工及其他', -c - e), ('净变动', net)],
            paired(['cfo']),
        )
        panels[-1]['cash_cells'] = cash_rows
    panels.sort(key=lambda p: p['chapter'])
    for p in panels:
        for k in p['keys']:
            if k not in v:
                v[k] = dict(terms=[[k, 1]], result=f[k]['yuan'], denominator=None)
    return panels


def cash_driver(rows, change):
    # An offset can be larger than the driver. Never use it as evidence for the direction.
    return max((r for r in rows if change * D(r[1]) > 0),
               key=lambda r: abs(D(r[1])), default=None)


def edit(story, notes, ledger):
    panels = compose(ledger, notes, story)
    v = story['values']

    def num(k):
        return D(v[k]['result'])

    def move(x):
        return ('增加' if x > 0 else '减少') + amount(abs(x)) if x else '持平'

    kind = story['lead']['mode']
    groups = {p['kind']: p for p in panels}
    title = story['lead']['question']
    dek = story['lead']['answer']
    stats = [
        ('营业收入', 'rev', 'd_rev'),
        ('归母净利润', 'parent_net', 'd_parent_net'),
        ('经营现金', 'cfo', 'd_cfo'),
    ]
    if kind == 'liquidity':
        hits = reconciled_investment(notes, ledger['facts'])
        if hits and '定期存款' in hits[0]['printed'] and num('d_cash_capex') < 0 and num('d_cfi') < 0:
            title = '购建少付了钱，投资净流出为何反而扩大？'
            dek = (
                '经营现金'
                + move(num('d_cfo'))
                + '，购建少付'
                + amount(-num('d_cash_capex'))
                + '。真正拉开差距的是投资端。定期存款也被列作投资支付，把全部流出视作扩产，会把资金调度误读成产能增长。'
            )
            stats[-1] = ('投资现金净额', 'cfi', 'd_cfi')
    if kind == 'gross' and 'split' in groups:
        a, b, _ = [D(r[1]) for r in groups['split']['rows']]
        title = (
            '收入扩张，毛利率却在回落'
            if a > 0 > b
            else (
                '收入收缩，毛利率也在回落'
                if a < 0 and b < 0
                else '毛利率回升，能抵消收入收缩吗？' if a < 0 < b else title
            )
        )
        dek = '毛利' + move(num('d_gp')) + '。'
        if a * b < 0:
            dek += (
                '按两期平均毛利率计算的规模影响为'
                + amount(a)
                + '，毛利率变化抵消了其中的'
                + f'{abs(b/a)*100:.1f}%'
                + ('，并扭转了方向。' if abs(b) > abs(a) else '。')
            )
        else:
            dek += groups['split']['answer']
        if 'mix' in groups:
            mix = groups['mix']
            name, rate = min(mix['rows'], key=lambda r: D(r[1]))
            dek += name + '的毛利率在该组最低，仅为' + f'{D(rate):.2f}%。'
        stats[1] = ('营业毛利', 'gp', 'd_gp')
    if kind == 'reinvestment':
        title = (
            '经营现金'
            + ('缩水' if num('d_cfo') < 0 else '回升' if num('d_cfo') > 0 else '持平')
            + '，购建后还剩多少？'
        )
        dek = (
            '合并净利润' + move(num('d_net_profit')) + '，经营现金却' + move(num('d_cfo')) + '。'
            if 'd_net_profit' in v and num('d_net_profit') * num('d_cfo') < 0
            else '经营现金' + move(num('d_cfo')) + '。'
        )
        dek += '购建付现' + move(num('d_cash_capex')) + '，两项合看，购建后余量' + move(num('net')) + '。'
        stats[0] = ('购建付现', 'cash_capex', 'd_cash_capex')
    if kind == 'quality' and num('d_parent_net') * num('d_adjusted_parent') < 0:
        title = '归母与扣非，为什么走向两边？'
        dek = (
            '归母净利润'
            + move(num('d_parent_net'))
            + '，扣非利润却'
            + move(num('d_adjusted_parent'))
            + '。两者之间的差额改变了增长方向。经营现金同期'
            + move(num('d_cfo'))
            + '。'
        )
        stats[0] = ('扣非归母', 'adjusted_parent', 'd_adjusted_parent')
    if kind == 'conversion':
        title = story['lead']['rows'][story['lead']['driver']][0] + '，怎样改变了利润兑现？'
        dek = (
            '合并净利'
            + move(num('d_net_profit'))
            + '，经营现金'
            + move(num('d_cfo'))
            + '。'
            + story['lead']['answer']
        )
    hinge = None
    if 'sales' in groups and 'd_gp' in v:
        line, x, y = groups['sales']['rows'][0]
        rest = num('d_rev') - (D(x) - D(y))
        if rest * num('d_rev') < 0:
            hinge = ('sales', 'rev', line, D(x) - D(y), rest)
            title = line + '的变化，遮住了什么？'
            dek = (
                line
                + '同比'
                + move(D(x) - D(y))
                + '。把这一项固定在上期，合并收入将'
                + move(rest)
                + '。实际营业毛利'
                + move(num('d_gp'))
                + '。'
            )
    driver = cash_driver(groups.get('working', {}).get('rows', []), num('d_cfo'))
    if driver and num('d_cfo') * (num('d_cfo') - D(driver[1])) < 0:
        label, x = driver
        hinge = ('working', 'cfo', label, D(x), num('d_cfo') - D(x))
        title = '拿掉' + label + '调节变化，现金还会' + ('增长' if num('d_cfo') > 0 else '下降') + '吗？'
        dek = (
            '经营现金'
            + move(num('d_cfo'))
            + '。仅把'
            + label
            + '调节固定在上期，经营现金将'
            + move(num('d_cfo') - D(x))
            + '。这一变化足以扭转方向，不能据净额判断收款质量。'
        )
    if hinge and hinge[0] == 'working':
        if num('d_rev') < 0 < num('d_cfo'):
            title = '收入收缩，现金回升靠的是' + label + '吗？'
        elif num('d_parent_net') < 0 < num('d_cfo'):
            title = '利润下滑，' + label + '撑住了多少现金？'
        elif num('d_cfo') < 0 < num('d_parent_net'):
            title = '利润增长，' + label + '如何拖累现金？'
        dek = '收入' + move(num('d_rev')) + '，归母净利润' + move(num('d_parent_net')) + '。' + dek
    if num('cfo') < 0 and 'd_cfo' in v and num('cfo') - num('d_cfo') > 0:
        dek += '经营现金从净流入转为净流出，本期连购建之前也没有经营结余。'
    story['panels'] = panels
    story['cover'] = dict(title=title, dek=dek, stats=stats)
    if hinge:
        axis, metric, label, effect, rest = hinge
        year = int(story['period'][:4])
        end = story['period'][4:]
        window = str(year + int(end == 'FY')) + ('H1' if end in ('Q1', 'FY') else 'FY')
        prior = str(int(window[:4]) - 1) + window[4:]
        phrase = label + ('调节' if axis == 'working' else '')
        when = window[:4] + ('年半年报' if window.endswith('H1') else '年年报')
        test = (
            when
            + '披露后，按同口径上年同期重算。若扣除'
            + phrase
            + '的变动后，'
            + ('经营现金' if metric == 'cfo' else '营业收入')
            + '的同比方向与扣除前一致，或任一变动为零，则该项再次扭转方向的判断不成立。缺少分项时不判定。'
        )
        story['cover']['test'] = dict(
            axis=axis,
            metric=metric,
            label=label,
            effect=str(effect),
            without=str(rest),
            window=window,
            prior=prior,
            operator='SAME_SIGN_OR_ZERO',
            text=test,
        )
    story['discussion'] = []

    def argue(chapter, title, body, watch, keys):
        sources = sorted({page for p in panels if p['chapter'] == chapter for page in p['pages']})
        story['discussion'].append(
            dict(chapter=chapter, title=title, body=body, watch=watch, keys=keys, pages=sources)
        )

    if (
        'related' in groups
        and any('铁路' in row[0] for row in groups['related']['rows'])
        and any('使用费收入' in x['source']['axis'] for x in panels if x['kind'] == 'related')
    ):
        panel = max(
            [x for x in panels if x['kind'] == 'related'], key=lambda p: sum(D(x[1]) for x in p['rows'])
        )
        a = sum(D(x[1]) - D(x[2]) for x in panel['rows'])
        msg = (
            '金额相当于同期合并收入变动绝对额的' + f"{abs(a/num('d_rev'))*100:.1f}%" + '。'
            if num('d_rev')
            else ''
        )
        argue(
            1,
            '客流之外，还有一笔使用费',
            panel['source']['axis']
            + '中，图列关联方合计'
            + move(a)
            + '。'
            + msg
            + '这些交易有独立的付费主体。将集团收入除以客流量会混入其他服务，不能得到实际票价。金额相当只用于衡量大小，交易额没有逐笔核到合并抵销。',
            panel['test'],
            ['d_rev'],
        )
    if 'mix' in groups:
        p = groups['mix']
        r = max(p['source']['rows'], key=lambda x: D(x['amounts'][0]))
        a, b = map(D, r['amounts'])
        argue(
            1,
            '规模最大的业务，利润有多敏感？',
            r['label']
            + '本期收入'
            + amount(a)
            + '，扣除列报成本后毛利为'
            + amount(a - b)
            + '。收入不变时，毛利率每下降一个百分点，对应毛利少'
            + amount(a / 100)
            + '。这是单因素敏感度，不能直接作为下一期预测。',
            p['test'],
            ['rev', 'gp'],
        )
    if 'reclass' in groups:
        diff = num('d_rev') - num('d_cogs') - num('d_admin')
        argue(
            2,
            '把摊销放回同一个口径',
            '收入扣除营业成本和管理费用后的增量为'
            + amount(diff)
            + '。与同期营业利润增量'
            + amount(num('d_operating_profit'))
            + '相比，单看管理费用容易忽视财务费用等其他项目。',
            '若管理费用继续下降而两项合计占收入比重回升，费用效率改善的解释就不成立。',
            ['d_rev', 'd_cogs', 'd_admin', 'd_operating_profit'],
        )
    if (
        any('原材料' in x['text'] for x in story['findings'] if x['kind'] == 'cash_reason')
        and 'd_purchase_cash' in v
    ):
        argue(
            3,
            '原材料和采购总额能相互验证吗？',
            '合并表中购买商品、接受劳务付现'
            + move(num('d_purchase_cash'))
            + '。公司解释涉及原材料付款。总项还包括其他商品和劳务，不能由总项判定原材料分项的方向。',
            '若要检验公司解释，须取得同口径原材料结算额和应付款明细。',
            ['d_purchase_cash'],
        )
    if (
        'd_investment_income' in v
        and 'd_pretax' in v
        and abs(num('d_investment_income')) > abs(num('d_pretax')) / 5
    ):
        argue(
            2,
            '把投资收益固定在上期，利润还会同向吗？',
            '投资收益同比'
            + move(num('d_investment_income'))
            + '。若这一项维持上期水平，其余不变，税前利润将'
            + move(num('d_pretax') - num('d_investment_income'))
            + '。权益法收益和投资现金收款时点可能不同。',
            '下期同时核对投资收益与收到的投资回报，不能把账面收益直接计作回款。',
            ['d_investment_income', 'd_pretax'],
        )
    if driver:
        p = groups['working']
        key, value = driver
        x = D(value)
        d = num('d_cfo') - x
        argue(
            3,
            '单独拿掉' + key + '的变化',
            '仅把'
            + key
            + '调节固定在上年同期，经营现金将'
            + move(d)
            + '。'
            + (
                '方向随之改变，利润变化无法单独解释现金表现。'
                if d * num('d_cfo') < 0
                else '这一项影响了幅度，单独剔除仍不足以改变方向。' if d else '现金增量恰好消失。'
            ),
            '下次现金流补充资料公布时，以同口径上年同期为基准，若经营现金增量与扣除'
            + key + '调节变化后的增量异号，则方向依赖这一项。任一为零时不作反转判断。',
            ['d_cfo'],
        )
    if 'sales' in groups:
        p = max(
            (x for x in panels if x['kind'] == 'sales'),
            key=lambda x: abs(D(x['rows'][0][1]) - D(x['rows'][0][2])),
        )
        label, a, b = p['rows'][0]
        effect = D(a) - D(b)
        rest = num('d_rev') - effect
        argue(
            1,
            '扣除' + label + '，收入方向还成立吗？',
            '合并收入'
            + move(num('d_rev'))
            + '。若只把'
            + label
            + '固定在上年同期，其他业务保持实际值，合并收入将'
            + move(rest)
            + '。'
            + (
                '方向反转，不能把这一项的变化外推给全部业务。'
                if rest * num('d_rev') < 0
                else '单项变化不足以解释其余业务的表现。'
            ),
            p['test'],
            ['d_rev'],
        )
    if 'cash' in groups:
        gap = num('cash_close') - num('cash_open')
        cash_key = 'group_surplus' if 'group_surplus' in v else 'surplus'
        ops = num(cash_key)
        text = '经营现金扣购建后为' + amount(ops) + '，实际现金余额' + move(gap) + '。'
        if 'dividend_interest' in ledger['facts']:
            raw = ledger['facts']['dividend_interest']['yuan']
            v['dividend_interest'] = dict(terms=[['dividend_interest', 1]], denominator=None, result=raw)
            text += '仅分配股利、利润及偿付利息就付出' + amount(D(raw)) + '。不能把合计付现视为本期股东分红。'
        argue(
            4,
            '从经营余量走到期末现金',
            text + '把购建之外的投资收支和筹资放回去，才能看清现金为何变化。',
            groups['cash']['test'],
            [cash_key, 'cash_open', 'cash_close']
            + (['dividend_interest'] if 'dividend_interest' in v else []),
        )
