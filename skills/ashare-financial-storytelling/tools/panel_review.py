"""Review the second reading path against physical pages and browser marks."""

from decimal import Decimal as D
import re


def require(ok, why):
    if not ok:
        raise ValueError(why)


def reconcile(p, v, pages, story):
    rows = [(r[0], *map(D, r[1:])) for r in p['rows']]
    kind = p['kind']

    def change(k):
        return v[k] - v[k + '_prior']

    def paired(k):
        return v[k], v[k + '_prior']

    def check(expected):
        require(sorted(r[1:] for r in rows) == sorted(expected), 'EXHIBIT_ARITHMETIC ' + kind)

    src = p['source']
    if src and kind=='mix' and 'columns' in src:
        # Grid and currency declaration have already been replayed in review().
        expected=[]
        for r in src['rows']:
            a,b=map(D,r['amounts'])
            expected.append((r['label'],100*(a-b)/a))
        require(sorted(rows)==sorted(expected),'GRID_MARGIN_DRIFT')
        return
    if src:
        require(
            src['sha'] == story['sha256']
            and src['period'] == story['period']
            and src['unit'] == '元'
            and src['kind'] == kind
            and src['anchor'] in pages[src['header'] - 1]
            and '单位：元' in ''.join(pages[max(0, src['header'] - 2) : src['header']])
            and not re.search(r'单位[：:](千|万|百万)元', pages[src['header'] - 1]),
            'AXIS_HEADER',
        )
        expected = []
        for r in src['rows']:
            text = pages[r['page'] - 1]
            raw = r['raw']
            require(
                r['page'] >= src['header']
                and text[r['start'] :].startswith(raw)
                and raw.startswith(r['label']),
                'AXIS_SOURCE',
            )
            if 'zero_margin' in r:
                literal = r['zero_margin']
                require(
                    literal in text
                    and literal.startswith(r['label'])
                    and literal.endswith(r['printed'][0] * 2 + '0.00')
                    and '毛利为零' in p['answer'],
                    'ZERO_MARGIN',
                )
            a, b = [D(x.replace(',', '')) for x in r['printed']]
            require([a, b] == list(map(D, r['amounts'])), 'AXIS_CELL')
            nums = re.findall(r'-?[\d,]+\.\d{2}', raw)
            require([nums[0], nums[2 if kind in ('sales', 'stock') else 1]] == r['printed'], 'AXIS_COLUMN')
            if kind == 'mix':
                require(len(nums) == 3 and abs(D(nums[-1]) - (1 - b / a) * 100) < D('.011'), 'AXIS_MARGIN')
                expected.append((r['label'], 100 * (a - b) / a))
            else:
                require(kind in ('related', 'stock', 'sales', 'partial'), 'AXIS_UNIT')
                if kind == 'related':
                    require(r['label'] + src['axis'] + ''.join(r['printed']) == raw, 'AXIS_PARTY')
                expected.append((r['label'], a, b))
        require(sorted(rows) == sorted(expected), 'AXIS_DRIFT')
        totals = [sum(D(r['amounts'][i]) for r in src['rows']) for i in range(2)]
        if kind == 'partial':
            require(
                '现金流量表补充资料' in pages[src['header'] - 1]
                and all(r['page'] in (src['header'], src['header'] + 1)
                        and ('经营活动产生的现金流量净额' + ''.join(f'{x:,.2f}' for x in paired('cfo')))
                        in pages[r['page'] - 1][r['start']:] for r in src['rows']),
                'UNBOUND_ADJUSTMENTS',
            )
        if kind == 'stock':
            require(totals == list(paired('inventory')), 'STOCK_CLOSURE')
        if kind == 'mix':
            require(
                '合计' + ''.join(f'{x:,.2f}' for x in totals) in pages[src['header'] - 1]
                or '小计' + ''.join(f'{x:,.2f}' for x in totals) in pages[src['header'] - 1],
                'MIX_CLOSURE',
            )
        if kind == 'sales':
            require(
                totals == list(paired('rev'))
                or ('合计' + f'{totals[0]:,.2f}100.00{totals[1]:,.2f}') in pages[src['header'] - 1],
                'SALES_CLOSURE',
            )
    elif kind == 'split':
        a, b = paired('rev')
        c, d = paired('cogs')
        scale = ((a-b) * (2*a*b-b*c-a*d) / (2*a*b)).quantize(D('0.01'))
        net = (a - c) - (b - d)
        check([(scale,), (net - scale,), (net,)])
    elif kind == 'reclass':
        a, b = change('cogs'), change('admin')
        check([(a,), (b,), (a + b,)])
    elif kind == 'quality':
        a, b = change('parent_net'), change('adjusted_parent')
        check([(b,), (a - b,), (a,)])
    elif kind == 'realization':
        keys = [k for block in p['blocks'].values() for k in block]
        require(
            len(set(keys)) == len(keys) and set(keys) == set(p['keys']) - {'net_profit', 'cfo'},
            'CASH_COMPONENTS',
        )
        require(
            rows[0][1] == v['net_profit'] and rows[-1][1] == v['cfo'] == sum(r[1] for r in rows[:-1]),
            'CASH_TIE',
        )
        require(all(sum(v[k] for k in p['blocks'][label]) == x for label, x in rows[1:-1]), 'CASH_GROUP')
    elif kind == 'cash':
        check(
            [(v[k],) for k in ['cfo', 'cfi', 'cff', 'cash_fx'] if k in v]
            + [(v['cash_close'] - v['cash_open'],)]
        )
        require(sum(r[1] for r in rows[:-1]) == rows[-1][1], 'CASH_EXHIBIT_CLOSURE')
    elif kind == 'cover':
        check(
            [
                paired('cfo'),
                paired('cash_capex'),
                tuple(a - b for a, b in zip(paired('cfo'), paired('cash_capex'))),
            ]
        )
    elif kind == 'margin':
        rates = [
            tuple(100 * v[k + s] / v['rev' + s] for s in ('', '_prior'))
            for k in ['operating_profit', 'pretax', 'net_profit']
        ]
        if len(rows) == 4:
            rates.append(tuple(100 * (v['rev' + s] - v['cogs' + s]) / v['rev' + s] for s in ('', '_prior')))
        check(rates)
    elif kind == 'quarter':
        pairs = {
            r['label'] + ('单季' if r['period'] == 'quarter' else '累计'): D(r['change'])
            for r in story['comparisons']
        }
        require(all(pairs[label] == x for label, x in rows), 'QUARTER_VERSION')
    elif kind == 'payments':
        net = [D(r['current_yuan']) - D(r['comparison_yuan']) for r in p['cash_cells']]
        check([(net[0],), (-net[1],), (-net[2] - net[4],), (-net[3],), (net[-1],)])
    elif kind in ('cost', 'working', 'debt'):
        names = {
            '销售费用': 'selling',
            '管理费用': 'admin',
            '研发费用': 'rd_expense',
            '财务费用': 'finance',
            '税金及附加': 'tax_surcharge',
            '存货': 'inventory_release',
            '经营性应收': 'operating_ar_change',
            '经营性应付': 'operating_ap_change',
            '长期借款': 'long_debt',
            '短期借款': 'short_debt',
            '租赁负债': 'lease',
            '一年内到期的非流动负债': 'current_debt',
        }
        for label, *xs in rows:
            k = names[label]
            require(
                tuple(xs) == (paired(k) if kind == 'debt' else (change(k) * (-1 if kind == 'cost' else 1),)),
                'PANEL_SIGN',
            )
    else:
        raise ValueError('UNKNOWN_PANEL')


def review(doc, v, notes, brief, story, manifest):
    panels = story['panels']
    require(
        brief['evidence_panels'] == panels
        and brief['cover'] == story['cover']
        and brief['research_sections'] == story['discussion'],
        'RESEARCH_DRIFT',
    )
    require(
        manifest['figures'] == ['effects', 'chain'] + [f'panel-{i}' for i in range(len(panels))],
        'PANEL_MANIFEST',
    )
    require(
        [p['source'] for p in panels if p['source']]
        == sorted(notes['axes'], key=lambda x: x['kind'] in ('stock', 'partial')),
        'MISSING_AXIS',
    )
    pages = [re.sub(r'\s+', '', pg.get_text()) for pg in doc]
    grids=[p['source'] for p in panels if p['kind']=='mix' and 'columns' in p['source']]
    if grids:
        check_ledger=dict(issuer=dict(filing_sha256=story['sha256'],fiscal_period=story['period']),
                          facts={k:dict(yuan=str(v[k]),page=len(doc)+1) for k in ('rev','cogs')})
        for g in grids:
            # Re-read exactly the evidence page, including the unit before the ruled table.
            from table_evidence import ruled, money_header
            from economic_tables import mix_grid
            page=doc[g['header']-1]
            replay=[m for prefix,table in ruled(page) if table[0]=={k:v for k,v in g['head'].items() if k!='continuation'}
                    for m in mix_grid(table,money_header(prefix),check_ledger)]
            require(g in replay,'MIX_REPLAY_DRIFT')
    for p in panels:
        if p['kind'] == 'payments':
            require(
                p['cash_cells'] == [r for r in notes['records'] if r['kind'] == 'cash_columns'],
                'CASH_PANEL_BASIS',
            )
        reconcile(p, v, pages, story)
    kinds = {p['kind'] for p in panels}
    require('cash' in kinds, 'MISSING_CASH')
    if 'adjusted_parent_prior' in v and story['lead']['mode'] != 'quality':
        require('quality' in kinds, 'MISSING_QUALITY')
    if (
        'd_gp' in story['values']
        and v['rev_prior'] > 0
        and v['rev'] > 0
        and not any(x['kind'] == 'presentation' for x in story['findings'])
    ):
        require('split' in kinds, 'MISSING_SCALE')
    test = story['cover'].get('test')
    net_cash = v['cfo'] - v['cfo_prior']
    legs = [(label, v[k] - v[k + '_prior']) for label, k in
            [('经营性应付', 'operating_ap_change'), ('经营性应收', 'operating_ar_change'),
             ('存货', 'inventory_release')] if k in v and k + '_prior' in v]
    if legs:
        evidence = [p for p in panels if p['kind'] == 'working']
        require(len(evidence) == 1 and sorted((a, D(x)) for a, x in evidence[0]['rows']) == sorted(legs),
                'MISSING_WORKING_LEG')
        if any(net_cash * (net_cash - x) < 0 for _, x in legs):
            require(test and test['axis'] == 'working', 'MISSING_CASH_REVERSAL')
    if test:
        axis = test['axis']
        key = {'working': 'cfo', 'sales': 'rev'}[axis]
        group = next(p for p in reversed(panels) if p['kind'] == axis)
        if axis == 'working':
            candidates = [row for row in group['rows'] if D(row[1]) * net_cash > 0]
            require(candidates, 'NO_SAME_DIRECTION_DRIVER')
            name, *xs = max(candidates, key=lambda row: abs(D(row[1])))
        else:
            name, *xs = group['rows'][0]
        effect = D(xs[0]) - (D(xs[1]) if len(xs) == 2 else 0)
        net = v[key] - v[key + '_prior']
        year = int(story['period'][:4]) + (story['period'].endswith('FY'))
        suffix = 'FY' if story['period'][4:] in ('H1', '9M') else 'H1'
        require(
            test['metric'] == key
            and test['label'] == name
            and name in story['cover']['title']
            and test['window'] == str(year) + suffix
            and test['prior'] == str(year - 1) + suffix
            and D(test['effect']) == effect
            and D(test['without']) == net - effect
            and net * (net - effect) < 0
            and test['operator'] == 'SAME_SIGN_OR_ZERO'
            and name in test['text'],
            'COVER_PREDICATE',
        )
    return len(panels)


def view(page, story):
    require(
        page.locator('h1').inner_text() == story['cover']['title']
        and page.locator('.dek').inner_text() == story['cover']['dek'],
        'COVER_DRIFT',
    )
    require(
        page.locator('.essay p').all_inner_texts()
        == [x['body'] for x in sorted(story['discussion'], key=lambda x: x['chapter'])],
        'ESSAY_DRIFT',
    )
    hinge = story['cover'].get('test')
    if hinge:
        rows = page.locator('.scenario').evaluate_all(
            'es=>es.map(e=>[e.lastChild.innerText,parseFloat(e.querySelector("i").style.left),parseFloat(e.querySelector("i").style.width)])'
        )
        x, y = D(hinge['effect']) + D(hinge['without']), D(hinge['without'])
        peak = max(abs(x), abs(y))
        require(len(rows) == 2, 'SCENARIO_MISSING')
        for (text, left, width), n in zip(rows, (x, y)):
            scale = 10**8 if abs(n) >= 500000 else 10000 if abs(n) >= 100 else 1
            require(
                text[-1] == {1: '元', 10000: '万', 10**8: '亿'}[scale]
                and D(text[:-1].replace(',', '')) == (n / scale).quantize(D('.01'))
                and abs(width - float(abs(n) * 49 / peak)) < 0.001
                and abs(left + (width if n < 0 else 0) - 50) < 0.001,
                'SCENARIO_DRIFT',
            )
    rendered = page.locator('figure.panel').evaluate_all(
        """els=>els.map(el=>[el.id,el.querySelector('h3').innerText,el.querySelector('.answer').innerText,
        [...el.querySelectorAll('.measure')].map(r=>{
          const t=r.querySelector('.track'),rect=t.getBoundingClientRect();
          return [r.firstChild.textContent,[...r.querySelectorAll('b')].map(e=>e.innerText),
          [...t.querySelectorAll('i')].map(e=>[parseFloat(e.style.left),parseFloat(e.style.width)||0]),
          rect.width>0&&[...r.querySelectorAll('span,b')].every(e=>e.scrollWidth<=e.clientWidth+2||getComputedStyle(e).display=='inline')];
        })])"""
    )
    require(len(rendered) == len(story['panels']), 'PANEL_COUNT')
    for i, ((ident, title, answer, rows), p) in enumerate(zip(rendered, story['panels'])):
        require(
            (ident, title, answer) == (f'panel-{i}', p['question'], p['answer'])
            and len(rows) == len(p['rows']),
            'PANEL_TEXT',
        )
        vals = [D(x) for r in p['rows'] for x in r[1:]]
        low, high = min(0, *vals), max(0, *vals)
        span = high - low or 1
        for (name, digits, marks, fit), row in zip(rows, p['rows']):
            require(
                fit and row[0] == name and len(digits) == len(marks) == len(row) - 1, 'PANEL_LAYOUT ' + name
            )
            for raw, digit, (left, width) in zip(row[:0:-1], digits, marks):
                x = D(raw)
                if p['kind'] in ('margin', 'mix'):
                    scale, unit = 1, '%'
                elif not x or abs(x) >= 500000:
                    scale, unit = 10**8, '亿'
                elif abs(x) >= 100:
                    scale, unit = 10000, '万'
                else:
                    scale, unit = 1, '元'
                require(
                    digit[-1] == unit and D(digit[:-1].replace(',', '')) == (x / scale).quantize(D('.01')),
                    'PANEL_VALUE',
                )
                dot = p['kind'] == 'margin'
                require(
                    abs(left - float(2 + 96 * ((x if dot else min(0, x)) - low) / span)) < 0.001
                    and abs(width - (0 if dot else float(96 * abs(x) / span))) < 0.001,
                    'PANEL_SCALE',
                )
