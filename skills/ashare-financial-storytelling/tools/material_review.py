"""Independent acceptance of predicates and material disclosures.
No authoring imports. Text offsets refer to the original physical page."""

from decimal import Decimal as D
import re


def need(ok, error):
    if not ok:
        raise ValueError(error)


def falsified(test, net, contribution):
    """Evaluate the continuation hypothesis in a future comparable window."""
    if net is None or contribution is None:
        return None
    sign = 1 if test['net_direction'] == '增加' else -1
    threshold = D(test['threshold_yuan'])
    return sign * D(net) > 0 and (
        D(contribution) <= threshold if test['operator'] == 'LE' else D(contribution) >= threshold
    )


def predicate(story, brief, values):
    lead = story['lead']
    thesis = brief['theses'][0]
    t = thesis['next_disclosure_test']
    i = lead['driver']
    baseline = 'line_' + str(i)
    label, terms = lead['rows'][i]
    n = values[baseline]
    # Compute the metric from signed source deltas, not from the headline ID.
    calc = next(c for c in thesis['calculations'] if c['id'] == baseline)
    expected = sorted((k + s, D(a) * b) for k, a in terms for s, b in (('', 1), ('_prior', -1)))
    need(
        t['baseline_calc'] == baseline
        and t['metric_terms'] == terms
        and sorted((k, D(a)) for k, a in calc['terms']) == expected
        and D(calc['expected_yuan']) == D(t['baseline_yuan']) == n
        and t['metric'] == label + '对同比变动的贡献',
        'FALSIFIER_METRIC',
    )
    now = story['period']
    suffixes = ['Q1', 'H1', '9M', 'FY']
    next_index = (suffixes.index(now[4:]) + 1) % 4
    if lead['mode'] == 'conversion' and next_index % 2 == 0:
        next_index += 1
    suffix = suffixes[next_index]
    year = int(now[:4]) + int(now.endswith('FY'))
    need(
        story['future'] == t['period'] == str(year) + suffix
        and t['comparison'] == str(year - 1) + suffix
        and t['period_alignment'] == 'NEXT_YTD_VS_PRIOR_YEAR_SAME_INTERVAL',
        'FALSIFIER_WINDOW',
    )
    sign = 1 if values['net'] > 0 else -1
    need(
        t['net_direction'] == ('增加' if sign > 0 else '减少')
        and D(t['threshold_yuan']) == 0
        and t['operator'] == ('LE' if n > 0 else 'GE')
        and falsified(t, sign, -sign)
        and falsified(t, sign, 0)
        and not falsified(t, -sign, 0)
        and not falsified(t, sign, sign),
        'FALSIFIER_PREDICATE',
    )
    window = ('第一季度', '半年报', '前三季度', '年报')[next_index]
    need(
        str(year) + '年' + window in t['falsifies_when']
        and label + '同比贡献' + ('不大于零' if n > 0 else '不小于零') in t['falsifies_when']
        and lead['name'] + '仍' + t['net_direction'] in t['falsifies_when'],
        'FALSIFIER_RENDER',
    )
    return dict(
        baseline=baseline,
        yuan=str(n),
        next_window=t['period'],
        comparator=t['comparison'],
        at_zero=falsified(t, sign, 0),
        same_direction=falsified(t, sign, sign),
    )


def check_cash_columns(records, body, page, summary, period):
    """Read cents from each named line, independently of the ledger pairs."""
    labels = (
        '经营活动现金流入小计',
        '购买商品、接受劳务支付的现金',
        '支付给职工及为职工支付的现金',
        '支付的各项税费',
        '支付其他与经营活动有关的现金',
        '经营活动现金流出小计',
        '经营活动产生的现金流量净额',
    )
    need(len(records) == len(labels), 'CASH_BRIDGE_MISSING')
    pairs = []
    for r, label in zip(records, labels):
        matches = re.findall(re.escape(label) + r'(-?[\d,]+\.\d{2})(-?[\d,]+\.\d{2})(?!\d)', page)
        need(
            len(matches) == 1
            and r['row'] == label
            and r['printed'] == label + ''.join(matches[0])
            and r['scope'] == '合并'
            and r['unit'] == '元'
            and r['column'] == '本期、比较期（与调整后经营净额勾稽）'
            and r['comparison_period'] == str(int(period[:4]) - 1) + period[4:],
            'CASH_BRIDGE_COLUMN',
        )
        pair = tuple(D(v.replace(',', '')) for v in matches[0])
        need(pair == (D(r['current_yuan']), D(r['comparison_yuan'])), 'CASH_BRIDGE_CELL')
        pairs.append(pair)
    now, original, adjusted = map(D, summary)
    need(original != adjusted and pairs[-1] == (now, adjusted), 'CASH_BRIDGE_VERSION')
    for inflow, purchase, staff, tax, other, outflow, net in zip(*pairs):
        need(inflow - net == outflow == purchase + staff + tax + other, 'CASH_BRIDGE_SUM')
    changes = [a - b for a, b in pairs]
    effects = [
        ('购货及劳务', -changes[1]),
        ('税费', -changes[3]),
        ('职工及其他', -changes[2] - changes[4]),
        ('经营流入', changes[0]),
        ('合计', now - adjusted),
    ]
    need(
        all(label + f'{n/10**8:,.4f}亿元' in body for label, n in effects)
        and '不能据此识别各分项的重述金额或业务原因' in body,
        'CASH_BRIDGE_SIGN',
    )


def check_notes(doc, notes, story, brief, values, cash_page=None):
    pages = [re.sub(r'\s+', '', page.get_text()) for page in doc]
    items = story['findings']
    records = notes['records']
    for r in records:
        text = pages[r['page'] - 1]
        need(
            r['sha256'] == story['sha256']
            and r['period'] == story['period']
            and text[r['start'] : r['end']] == r['printed']
            and r['printed']
            and r['version'] == '本次披露原文'
            and not r['scope'].startswith('母公司'),
            'NOTE_SOURCE',
        )
        if r['kind'] == 'cost_reason':
            need(not re.search(r'分析性程序|审计程序|审计应对|细节测试', r['printed'])
                 and re.search(r'主要(?:系|是|由于|原因)', r['printed']), 'AUDIT_PROCEDURE_AS_REASON')
        if r['kind'] == 'presentation':
            need(re.search(r'[由从]管理费用(?:重分类[至到]|调整至)(?:主营业务|营业)成本', r['printed']),
                 'PRESENTATION_ENDPOINTS')
        if r['kind'] == 'fair_ytd':
            before = text[: r['start']]
            need(
                '年初至报告期末' in before
                and r['unit'] == '元'
                and r['column'] == '年初至报告期末金额'
                and re.search(r'非金融企业持有金融资产.{1,98}损益-?[\d,]+\.\d\d$', before),
                'NOTE_YTD_COLUMN',
            )
    bodies = {r['kind']: r['text'] for r in items}
    need(
        brief['theses'][0]['observations'] == [items[i] for i in story['lead']['observations']],
        'OBSERVATION_DRIFT',
    )
    for item in items:
        used = [records[i] for i in item['evidence']]
        need(all(r['page'] in item['pages'] for r in used), 'NOTE_PAGE')
        if item['kind'] in ('cost_reason', 'presentation', 'cash_reason', 'funding_reason'):
            need(
                item['status'] == '公司解释'
                and item['text'] == '公司称“' + used[0]['printed'] + '” 这段说明不能单独确定因果和贡献金额。',
                'NARRATIVE_CAUSATION',
            )
        if item['kind'] == 'exception':
            (r,) = used
            need(
                r['kind'] == 'fair_ytd'
                and item['status'] == '披露'
                and f"{D(r['printed'].replace(',',''))/10**8:,.4f}亿元" in item['text']
                and '本期单项金额' in item['text']
                and '不能把本期项目当作净影响的同比贡献' in item['text']
                and not re.search('同比增加|同比减少|同比贡献为', item['text']),
                'LEVEL_AS_CHANGE',
            )
    for page in pages:
        if '年初至报告期末金额' in page and '非金融企业持有金融资产' in page and 'exception' in values:
            need('exception' in bodies, 'MISSING_EXCEPTION')
        if re.search(r'经营活动产生的现金流量净额_年初至报告期末[-.\d%]+主要', page):
            need('cash_reason' in bodies and 'direct' in bodies, 'MISSING_CASH_REASON')
        if re.search(r'[由从]管理费用(?:重分类[至到]|调整至)(?:主营业务|营业)成本', page):
            need('presentation' in bodies, 'MISSING_PRESENTATION')
        if '产销量情况分析表' in page and re.search(r'销售量.{1,150}公斤[\d,]+\.\d\d', page):
            need('volume' in bodies, 'MISSING_VOLUME')
        if re.search(r'销量[\d.]+万台、(?:营业收入|营收)[\d.]+亿元', page):
            need('operations' in bodies, 'MISSING_OPERATIONS')

    def check(k, n):
        need(f'{n/10**8:,.4f}亿元' in bodies.get(k, ''), 'NOTE_ARITHMETIC ' + k)

    for r in records:
        if r['kind'] == 'investing':
            numbers = [D(x.replace(',', '')) for x in re.findall(r'-?[0-9,]+\.\d{2}', r['printed'])]
            if (
                len(numbers) > 1
                and sum(numbers[:-1]) == numbers[-1]
                and values.get('invest_outflow') == numbers[-1] + values['cash_capex']
            ):
                need(
                    'investing' in bodies
                    and all(
                        x in bodies['investing'] for x in re.findall(r'-?[0-9,]+\.\d{2}', r['printed'])[:-1]
                    ),
                    'MISSING_INVESTMENT',
                )
        if r['kind'] == 'product':
            need('product' in bodies, 'MISSING_PRODUCT')
    if 'volume' in bodies:
        first = next(r for r in records if r['kind'] == 'volume')
        cells = re.findall(r'-?[0-9,]+\.\d{2}', first['printed'])
        unit = re.search(r'(百万平方米|万平方米|平方米|万吨|千吨|万台|万辆|公斤|吨|千升|台|辆|件)(?=\d)', first['printed'])
        need(unit and first['unit'] == unit[1] + '、%' and cells[1] + unit[1] in bodies['volume'],
             'VOLUME_UNIT')
        need(cells[1] in bodies['volume'] and cells[4] + '%' in bodies['volume'], 'VOLUME_COLUMN')
    if 'product' in bodies and '本期收入' in bodies['product']:
        product_rows = [
            (r['row'], [D(x.replace(',', '')) for x in re.findall(r'-?[0-9,]+\.\d{2}', r['printed'])])
            for r in records
            if r['kind'] == 'product'
        ]
        label, (a, b) = max(product_rows, key=lambda row: row[1][0])
        need(label in bodies['product'], 'PRODUCT_LABEL')
        for x in (a, b, a - b):
            check('product', x)
        rv = sum(row[1][0] for row in product_rows)
        cv = sum(row[1][1] for row in product_rows)
        if (rv, cv) != (values['rev'], values['cogs']):
            (other,) = [r for r in records if r['kind'] == 'business_pair' and r['row'] == '其他业务']
            extras = [D(x.replace(',', '')) for x in re.findall(r'-?[0-9,]+\.\d{2}', other['printed'])]
            need(rv + extras[0] == values['rev'] and cv + extras[1] == values['cogs'], 'PRODUCT_CLOSURE')
    if 'wc_change' in values:
        check('cash_quality', values['d_cfo'] - values['wc_change'])
    if 'gross' in bodies:
        prior_rev = values['rev'] - values['d_rev']
        old_margin = (values['gp'] - values['d_gp']) / prior_rev
        check('gross', old_margin * values['d_rev'])
        check('gross', values['d_gp'] - old_margin * values['d_rev'])
    if 'comparable' in bodies:
        check('comparable', values['d_admin'] + values['d_cogs'])
    if 'investing' in bodies:
        check('investing', values['invest_outflow'] - values['cash_capex'])
    bridge = [r for r in records if r['kind'] == 'cash_columns']
    if cash_page and 'cash_reason' in bodies:
        printed = pages[cash_page - 1]
        if bridge or (
            '经营活动现金流入小计' in printed
            and '经营活动现金流出小计' in printed
            and '支付给职工及为职工支付的现金' in printed
            and '购买商品、接受劳务支付的现金' in printed
            and '支付的各项税费' in printed
            and '支付其他与经营活动有关的现金' in printed
        ):
            need(all(r['page'] == cash_page for r in bridge), 'CASH_BRIDGE_PAGE')
            (summary,) = [
                c['amounts']
                for c in story['comparisons']
                if c['key'] == 'cfo' and c['period'] == 'cumulative'
            ]
            check_cash_columns(bridge, bodies.get('direct', ''), printed, summary, story['period'])
    else:
        need(not bridge, 'CASH_BRIDGE_VERSION')
    if 'direct' in bodies:
        check('direct', values['tax_paid'] + values['purchase_cash'])
        if not bridge:
            for k, label in [('tax_paid', '税费付现'), ('purchase_cash', '购货付现'),
                             ('employee_cash', '职工付现'), ('sales_cash', '销售收现')]:
                if 'd_' + k in values:
                    contribution = values['d_' + k] * (1 if k == 'sales_cash' else -1)
                    need(label + f'{contribution / 10**8:,.4f}亿元' in bodies['direct'], 'DIRECT_SIGN')
    if 'funding_gap' in bodies:
        check('funding_gap', values['borrow_cash'] - values['debt_repay'])
    kinds = {item['kind'] for item in brief['theses'][0]['observations']}
    allowed = {
        'quality': {'exception'},
        'gross': {'volume', 'segment_change'},
        'liquidity': {'investing'},
        'conversion': {'direct', 'cash_quality'},
        'reinvestment': {'cash_quality'},
    }
    supported = bool(kinds & allowed.get(story['lead']['mode'], set()))
    need(story['lead']['grade'] == ('SUPPORTED' if supported else 'NARROW'), 'UNSUPPORTED_GRADE')
    return dict(
        kinds=sorted(bodies),
        records=len(records),
        scope='SELECTED_ONLY',
        review=predicate(story, brief, values),
    )


def verify_captions(doc, ledger):
    """Read the unbroken name next to a printed amount, independent of row clustering."""
    rows = ledger.get('segments') or (ledger.get('revenue_partition') or {}).get('rows', [])
    for r in rows:
        fact = ledger['facts'][r['rev']]
        printed = fact['source_cells'][0]['printed']
        text = re.sub(r'\s+', '', doc[fact['page'] - 1].get_text())
        # The note may contain multiple occurrences. Inspect the amount's
        # left-hand label against all exact corroborating captions.
        label = r['label']
        need(fact['source_row_label'] == label or label in fact['source_row_label'], 'PARTITION_LABEL')
        for other in ledger['facts'].values():
            full = other.get('source_row_label', '')
            if (
                full
                and label != full
                and label in full
                and other.get('yuan') == fact['yuan']
                and full + printed in text
                and other.get('period') == fact['period']
            ):
                raise ValueError('TRUNCATED_SOURCE_LABEL')
        if label + printed not in text and len(label) <= 4:
            need(
                label in text
                and not re.search(re.escape(label) + r'[\u4e00-\u9fff]{1,5}' + re.escape(printed), text),
                'AMBIGUOUS_SOURCE_LABEL',
            )
