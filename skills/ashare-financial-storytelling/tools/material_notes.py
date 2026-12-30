"""Filing-only disclosure reader. Addresses are physical pages and offsets in
the whitespace-free PDF text, never text from a brief or another period."""

from decimal import Decimal as D
import re

NUMBER = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}'
TOPICS = {
    'operations': '经营情况的讨论|经营情况讨论|主要原因|变动原因说明',
    'exception': '非经常性损益项目',
    'partition': '商品类型|主营业务分产品|营业收入和营业成本情况|分部信息',
    'conversion': '经营性应收项目|经营性应付项目|现金流量表补充资料',
    'investment': '支付的其他与投资活动|在建工程项目|购建固定资产',
    'funding': '筹资活动产生的各项负债|供应商融资安排|支付的其他与筹资活动|借款分类',
}


def compact(page):
    return re.sub(r'\s+', '', page.get_text())


def money(text):
    return D(text.replace(',', ''))


def statement_bridge(facts, page_text):
    """Within one printed table only. Never certify an individual restatement."""
    keys = ('op_inflow', 'purchase_cash', 'employee_cash', 'tax_paid', 'other_op_out', 'op_outflow', 'cfo')
    anchor = facts.get('cfo_prior', {})
    if anchor.get('disclosure_version') != 'restated':
        return []
    pairs = []
    for key in keys:
        cells = []
        for suffix, column in (('', '本期/期末'), ('_prior', '上期/期初')):
            f = facts.get(key + suffix, {})
            if (
                f.get('page') != anchor['page']
                or f.get('measure_basis') != 'cf:' + key
                or f.get('source_column') != column
                or f.get('source_sha256') != anchor['source_sha256']
                or f.get('scope') != 'consolidated'
                or f.get('unit') != '元'
                or f.get('currency') != 'CNY'
                or f.get('period') != facts['cfo' + suffix]['period']
                or f.get('disclosure_version') == 'original_before_restatement'
            ):
                return []
            cells.append(f['source_cells'][0]['printed'])
        label = facts[key]['source_row_label']
        printed = label + ''.join(cells)
        if page_text.count(printed) != 1:
            return []
        pairs.append((label, printed, *map(money, cells)))
    for flows in zip(*(r[2:] for r in pairs)):
        if sum(flows[1:5]) != flows[5] or flows[0] - flows[5] != flows[6]:
            return []
    return pairs


def extract(doc, ledger):
    issuer = ledger['issuer']
    facts = ledger['facts']
    pages = [compact(page) for page in doc]
    leads = {k: [i for i, t in enumerate(pages, 1) if re.search(rx, t)] for k, rx in TOPICS.items()}
    rows = []
    period = issuer['fiscal_period']
    original = issuer['filing_sha256']
    parent_notes = False
    for page, text in enumerate(pages, 1):
        if (
            re.search(
                r'(?:[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)])母公司财务报表主要项目', text
            )
            and page > len(pages) * 0.5
        ):
            parent_notes = True

        def record(kind, match, label, column, unit='原文', scope='管理层披露', group=0):
            start, end = match.span(group)
            rows.append(
                dict(
                    kind=kind,
                    page=page,
                    start=start,
                    end=end,
                    row=label,
                    column=column,
                    unit=unit,
                    scope=scope,
                    period=period,
                    version='本次披露原文',
                    sha256=original,
                    printed=text[start:end],
                )
            )

        # Text is attributed even if its direction agrees with the statements.
        if page < len(pages) * 0.48 or len(pages) < 30:
            for kind, pattern in (
                (
                    'cash_reason',
                    r'经营活动产生的现金流量净额变动原因说明[：:](?:[1一]、[^。]{4,150}。|[^。；]{0,32}主要[^。；]{4,115}[。；])|经营活动产生的现金流量净额(?:_年初至报告期末|变动原因说明)?[：:\d.+%\-]*主要[^。；]{4,115}[。；]',
                ),
                ('presentation', r'(?:管理费用变动原因说明[：:]|主要系|将|把|^)[^。；]{0,90}?(?:由|从)管理费用(?:重分类至|重分类到|调整至)(?:主营业务成本|营业成本)[^。；]{0,64}[。；]'),
                ('cost_reason', r'(?:毛利率|营业成本)[^。]{0,40}主要(?:系|是|由于|原因)[^。]{3,85}。'),
                ('funding_reason', r'筹资活动产生的现金流量净额变动原因说明[：:][^。]{3,100}。'),
            ):
                for m in re.finditer(pattern, text):
                    if kind == 'cost_reason' and re.search(r'分析性程序|审计程序|审计应对|细节测试', m[0]):
                        continue
                    record(kind, m, '经营说明', '公司解释')
            for m in re.finditer(
                r'([\u4e00-\u9fff]{2,14})(?:作为|实现|累计实现|全线)[^。；]{0,42}?(?:销量|发送旅客|销售量)\d[\d,.]*万(?:台|辆|人次|吨)[^。；]{0,49}(?=[；。，])',
                text,
            ):
                record('operations', m, m[1], '经营披露，按原文单位')
            previous = pages[page - 2][-180:] if page > 1 else ''
            carried = (
                '产销量情况分析表' in previous
                and '销售量' in previous
                and '库存量' in previous
                and '产销量情况说明' not in previous
            )
            if ('产销量情况分析表' in text and '销售量' in text) or carried:
                for m in re.finditer(
                    r'([\u4e00-\u9fff]{2,10}?)(百万平方米|万平方米|平方米|万吨|千吨|万台|万辆|公斤|吨|千升|台|辆|件)('
                    + NUMBER
                    + ')('
                    + NUMBER
                    + ')('
                    + NUMBER
                    + r')(-?\d+\.\d{2})(-?\d+\.\d{2})(-?\d+\.\d{2})',
                    text,
                ):
                    if carried and '产销量情况说明' in text[: m.start()]:
                        continue
                    record('volume', m, m[1], '生产、销售、库存及各自增减率', m[2] + '、%')
                    if carried:
                        rows[-1]['header_page'] = page - 1
        if '非经常性损益项目' in text and '单位：元' in text:
            start = text.index('非经常性损益项目')
            if '年初至报告期末' in text[start : start + 115]:
                for m in re.finditer(
                    r'(非金融企业持有金融资产[^\d]{4,105})(' + NUMBER + ')(' + NUMBER + ')', text
                ):
                    record('fair_ytd', m, m[1], '年初至报告期末金额', '元', '合并非经常损益', 3)
        # Exclude parent-company notes. Require group ties before using any
        # operating split. Duplicate "other" lines must stay in their own groups.
        if parent_notes or re.search('母公司财务报表|公司财务报表主要项目注释', text):
            continue
        if '单位：元' in text and '收入成本收入成本' in text:
            for m in re.finditer('(主营业务|其他业务|合计)' + ('(' + NUMBER + ')') * 4, text):
                if m[1] != '合计':
                    record('business_pair', m, m[1], '本期收入、成本及上期收入、成本', '元', '附注明细待勾稽')
                if m[1] == '合计' and all(
                    k in facts and D(facts[k]['yuan']) == money(m[i])
                    for i, k in enumerate(('rev', 'cogs', 'rev_prior', 'cogs_prior'), 2)
                ):
                    record('partition_total', m, m[1], '本期收入、成本及上期收入、成本', '元', '合并')
        if '商品类型' in text and '营业收入营业成本' in text and '单位：元' in text:
            pos = text.index('商品类型') + len('商品类型')
            if text[pos:].startswith('主营业务收入'):
                pos += len('主营业务收入')
            while m := re.compile(r'([\u4e00-\u9fff、及/]{1,18})(' + NUMBER + ')(' + NUMBER + ')').match(
                text, pos
            ):
                if m[1] in ('合计', '小计', '其他业务收入其他'):
                    break
                record('product', m, m[1], '本期收入、营业成本', '元', '合同分类待勾稽')
                pos = m.end()
        for m in re.finditer(
            r'支付的其他与投资活动有关的现金(?!说明|□适用√不适用)[^款金]{0,32}?单位：元.{0,36}?本期发生额上期发生额(.{1,185}?)合计('
            + NUMBER
            + ')',
            text,
        ):
            record(
                'investing',
                m,
                '支付的其他与投资活动有关的现金',
                '本期、上期按原表，空白不补零',
                '元',
                '附注明细待勾稽',
            )
        for m in re.finditer(
            r'(不涉及现金收支的供应商融资安排|租赁负债支付的现金|偿还租赁负债支付的金额)('
            + NUMBER
            + ')('
            + NUMBER
            + ')',
            text,
        ):
            if '单位：元' in text or (
                '现金流量表补充资料' in pages[max(0, page - 2)] and '单位：元' in pages[max(0, page - 2)]
            ):
                record('finance', m, m[1], '本期与上期', '元', '附注列示')
    # Reject unanchored rows of parent and unlabelled tables rather than
    # assigning them a group period by proximity to a nearby statement.
    tied = {r['page'] for r in rows if r['kind'] == 'partition_total'}
    rows = [r for r in rows if r['kind'] not in ('business_pair', 'product') or r['page'] in tied]
    anchor = facts.get('cfo_prior', {})
    if anchor.get('disclosure_version') == 'restated' and any(r['kind'] == 'cash_reason' for r in rows):
        page = anchor['page']
        text = pages[page - 1]
        for label, printed, current, prior in statement_bridge(facts, text):
            record(
                'cash_columns',
                re.search(re.escape(printed), text),
                label,
                '本期、比较期（与调整后经营净额勾稽）',
                '元',
                '合并',
            )
            rows[-1].update(
                current_yuan=str(current), comparison_yuan=str(prior), comparison_period=anchor['period']
            )
    return dict(index=leads, records=rows)


def by_kind(notes, kind):
    return [r for r in notes['records'] if r['kind'] == kind]


def reconciled_investment(notes, facts):
    # A hit on the note heading alone is not evidence. Adjacent numeric
    # columns could be a comparative, never add them as separate uses.
    if not {'cash_capex', 'invest_outflow'} <= facts.keys():
        return []
    matched = []
    for row in by_kind(notes, 'investing'):
        raw = row['printed'].partition('上期发生额')[2]
        if not raw or re.search(r'\.\d{2}-?\d', raw):
            continue
        amounts = list(map(money, re.findall(NUMBER, raw)))
        if (
            len(amounts) > 1
            and sum(amounts[:-1]) == amounts[-1]
            and D(facts['cash_capex']['yuan']) + amounts[-1] == D(facts['invest_outflow']['yuan'])
        ):
            matched.append(row)
    return matched if len(matched) == 1 else []


def parts(notes, facts):
    """Current products have to close independently, never backsolve prior levels."""
    products = by_kind(notes, 'product')
    totals = by_kind(notes, 'partition_total')
    if not products or len(totals) != 1 or any(r['page'] != totals[0]['page'] for r in products):
        return []
    pairs = [(r['row'], *map(money, re.findall(NUMBER, r['printed']))) for r in products]
    if any(len(row) != 3 for row in pairs):
        return []
    if all(sum(row[i] for row in pairs) == D(facts[k]['yuan']) for i, k in [(1, 'rev'), (2, 'cogs')]):
        return pairs
    # The parent subtotal is admissible only if its sibling closes both
    # periods. Products must independently add to that same current subtotal.
    siblings = [r for r in by_kind(notes, 'business_pair') if r['page'] == totals[0]['page']]
    data = {r['row']: list(map(money, re.findall(NUMBER, r['printed']))) for r in siblings}
    if len(siblings) == len(data) == 2 and all(
        sum(v[i] for v in data.values()) == D(facts[k]['yuan'])
        for i, k in enumerate(('rev', 'cogs', 'rev_prior', 'cogs_prior'))
    ):
        if all(sum(row[i + 1] for row in pairs) == data['主营业务'][i] for i in range(2)):
            return pairs
    return []


def amount(n):
    return f'{D(n)/10**8:,.4f}亿元'


def findings(notes, values, facts):
    """Distinguish disclosures, arithmetic and possible interpretations."""
    items = []

    def num(key):
        return D(values[key]['result'])

    def add(kind, status, body, sources, keys=()):
        if not sources and not keys:
            return
        pages = sorted({r['page'] for r in sources} | {facts[k]['page'] for k in keys})
        items.append(
            dict(
                kind=kind,
                status=status,
                text=body,
                pages=pages,
                evidence=[notes['records'].index(r) for r in sources],
                keys=list(keys),
            )
        )

    def rows(kind):
        return by_kind(notes, kind)

    for r in rows('fair_ytd'):
        if 'exception' in values:
            add(
                'exception',
                '披露',
                '金融资产和负债公允价值变动及处置等累计列示'
                + amount(money(r['printed']))
                + '。这是本期单项金额，归母减扣非的本期净额为'
                + amount(num('exception'))
                + '。缺同口径上期单项明细，不能把本期项目当作净影响的同比贡献。',
                [r],
                ['parent_net', 'adjusted_parent'],
            )
    for k in ['cash_reason', 'cost_reason', 'presentation', 'funding_reason']:
        if rows(k):
            add(
                k,
                '公司解释',
                '公司称“' + rows(k)[0]['printed'] + '” 这段说明不能单独确定因果和贡献金额。',
                rows(k)[:1],
            )
    if rows('cash_columns'):
        evidence = rows('cash_columns')
        inflow, purchase, staff, tax, other, outflow, net = [
            D(r['current_yuan']) - D(r['comparison_yuan']) for r in evidence
        ]
        add(
            'direct',
            '复算',
            '本期购货和劳务、税费两项合计付现'
            + amount(num('purchase_cash') + num('tax_paid'))
            + '。合并现金表两列均闭合，比较列与调整后净额相符。按对净额的影响计，购货及劳务'
            + amount(-purchase)
            + '，税费'
            + amount(-tax)
            + '，职工及其他'
            + amount(-staff - other)
            + '，经营流入'
            + amount(inflow)
            + '，合计'
            + amount(net)
            + '。这是表内贡献，不能据此识别各分项的重述金额或业务原因。',
            evidence,
            ['cfo', 'cfo_prior'],
        )
    elif rows('cash_reason') and 'tax_paid' in values and 'purchase_cash' in values:
        legs = [('sales_cash', '销售收现', 1), ('employee_cash', '职工付现', -1),
                ('purchase_cash', '购货付现', -1), ('tax_paid', '税费付现', -1)]
        available = [(k, label, sign) for k, label, sign in legs if 'd_' + k in values]
        detail = '，'.join(label + amount(sign * num('d_' + k)) for k, label, sign in available)
        add(
            'direct',
            '复算',
            '本期购货和劳务、税费两项合计付现'
            + amount(num('purchase_cash') + num('tax_paid'))
            + ('。按对经营现金同比变化的贡献计算，' + detail
               + '。这里只列可比收支，不能与间接法调节相加。付款分类不足以单独验证具体用途。'
               if detail else '。分项缺可比数，不推算同比贡献。'),
            [],
            ['purchase_cash', 'tax_paid', 'cfo'] + [key for k, _, _ in available for key in (k, k + '_prior')],
        )
    if rows('operations'):

        def observed(r):
            # Keep the operating measure, not surrounding slogans or pricing claims.
            raw = r['printed'].split('齐升')[-1]
            raw = re.sub('作为[^。；]*?累计实现', '累计实现', raw)
            return re.split('，(?:细分|持续|在行业|[0-9]+cc)', raw)[0]

        add(
            'operations',
            '经营披露',
            '公司披露'
            + '；'.join(observed(r) for r in rows('operations')[:4])
            + '。各品类披露范围不同，销量与营收不能单独辨认提价、组合变化或产品成本。',
            rows('operations')[:4],
        )
    if rows('volume'):
        r = rows('volume')[0]
        cells = re.findall(NUMBER, r['printed'])
        if len(cells) == 6:
            add(
                'volume',
                '经营披露',
                r['row']
                + '销售量'
                + cells[1]
                + r['unit'].split('、')[0]
                + '，同比变动'
                + cells[4]
                + '%。数量方向可与收入对读，不能由集团收入倒算单一产品价格。',
                [r],
            )
    if rows('product'):
        pairs = parts(notes, facts)
        if pairs:
            name, rev, cost = max(pairs, key=lambda x: x[1])
            add(
                'product',
                '复算',
                name
                + '本期收入'
                + amount(rev)
                + '、成本'
                + amount(cost)
                + '，毛利'
                + amount(rev - cost)
                + '。未核两期同维度完整金额，不反推上期产品毛利。',
                rows('product') + rows('partition_total') + rows('business_pair'),
            )
        else:
            add(
                'product',
                '披露',
                '合同分类有本期分项。未证明两期各自与合并收入和成本同时闭合，不分配成本或倒推同比毛利。',
                rows('product'),
            )
    if rows('presentation') and 'd_admin' in values and 'd_cogs' in values:
        add(
            'comparable',
            '复算',
            '列报位置变化使单项同比失去解释力。营业成本与管理费用合看，变动'
            + amount(num('d_admin') + num('d_cogs'))
            + '。管理费用单项变化不能直接视为经营效率变化。',
            rows('presentation')[:1],
            ['cogs', 'cogs_prior', 'admin', 'admin_prior'],
        )
    if 'd_gp' in values and not rows('presentation') and num('rev') - num('d_rev') > 0:
        base_margin = (num('gp') - num('d_gp')) / (num('rev') - num('d_rev'))
        scale = num('d_rev') * base_margin
        rate = num('rev') * (num('gp') / num('rev') - base_margin)
        add(
            'gross',
            '复算',
            '按上期毛利率固定，收入规模变化对应毛利变动'
            + amount(scale)
            + '。按本期收入计，毛利率变化对应'
            + amount(rate)
            + '。'
            + ('规模影响更大。' if abs(scale) > abs(rate) else '毛利率影响不小于规模影响。')
            + '规模包含量、价和组合，不等于销量效应。',
            [],
            ['rev', 'rev_prior', 'cogs', 'cogs_prior'],
        )
    if 'wc_change' in values:
        ar = num('d_operating_ar_change')
        inv = num('d_inventory_release')
        ap = num('d_operating_ap_change')
        add(
            'cash_quality',
            '复算',
            '存货和经营性应收调节合计变化'
            + amount(ar + inv)
            + '，经营性应付调节变化'
            + amount(ap)
            + '。若三项贡献都保持上期水平，其余不变，经营现金变动为'
            + amount(num('d_cfo') - ar - inv - ap)
            + '。'
            + (
                '方向反转，利润变动本身不足以解释现金方向。'
                if (num('d_cfo') - ar - inv - ap) * num('d_cfo') < 0
                else '三项之外仍有利润和非现金调节的影响。'
            ),
            [],
            [
                k + s
                for k in ('inventory_release', 'operating_ar_change', 'operating_ap_change', 'cfo')
                for s in ('', '_prior')
            ],
        )
    for r in reconciled_investment(notes, facts):
        lst = list(map(money, re.findall(NUMBER, r['printed'])))
        add(
            'investing',
            '复算',
            re.sub(
                r'([0-9]\.\d{2})(?=[^0-9])',
                r'\1元、',
                r['printed'].split('上期发生额')[-1].split('合计')[0],
            )
            + '元'
            + '。附注明细合计'
            + amount(lst[-1])
            + '，与购建付现'
            + amount(num('cash_capex'))
            + '合计等于投资流出。投资净流出不能全部解释为扩产，资金期限和可动用性需另核。',
            [r],
            ['invest_outflow', 'cash_capex'],
        )
    for r in rows('finance')[:2]:
        add(
            'funding',
            '披露',
            r['row']
            + '本期列示'
            + amount(money(re.findall(NUMBER, r['printed'])[0]))
            + '。该金额不再从经营现金扣减，非现金安排也不能作为新增现金。',
            [r],
        )
    if 'borrow_cash' in values and 'debt_repay' in values:
        add(
            'funding_gap',
            '复算',
            '本期取得借款减偿还债务为'
            + amount(num('borrow_cash') - num('debt_repay'))
            + '。该差额不含利息、分红或其他融资，不代表全部筹资净额。',
            [],
            ['borrow_cash', 'debt_repay'],
        )
    # Two-period contribution is legal only for a single complete dimension.
    segments = notes.get('comparable_segments', [])
    if segments:
        changes = [(s['label'], num('d_' + s['rev']) - num('d_' + s['cost'])) for s in segments]
        major = max(changes, key=lambda p: abs(p[1]))
        add(
            'segment_change',
            '复算',
            major[0]
            + '毛利同比变动'
            + amount(major[1])
            + '，是同维度绝对变化最大的一项。各项分别按两期收入减各自成本复算。',
            [],
            [s[k] + suffix for s in segments for k in ('rev', 'cost') for suffix in ('', '_prior')],
        )
    return items


def comparable(ledger, book):
    seg = ledger.get('segments') or []
    if (
        len(seg) < 2
        or len({r['dimension'] for r in seg}) != 1
        or len({r['label'] for r in seg}) != len(seg)
        or len({r[k] for r in seg for k in ('rev', 'cost')}) != len(seg) * 2
    ):
        return []
    for key, group in [('rev', 'rev'), ('cost', 'cogs')]:
        pairs = [book.pair(r[key]) for r in seg]
        if not all(pairs) or not book.pair(group):
            return []
        if any(sum(pair[i] for pair in pairs) != book.pair(group)[i] for i in (0, 1)):
            return []
        if any(not ledger['facts'][r[key] + s].get('source_cells') for r in seg for s in ('', '_prior')):
            return []
    return seg


def profit_notes(ledger, *, include_pages=False, evidence=None):
    """Use paired rows reconciled independently to both group totals."""
    import fin_intake as fi
    import hashlib
    from comparison_basis import require_pair
    source = ledger['source']
    path = (fi.ROOT / source['source_path']).resolve()
    path.relative_to(fi.ROOT.resolve())
    if hashlib.sha256(path.read_bytes()).hexdigest() != source['original_bytes_sha256']:
        raise ValueError('PROFIT_NOTE_SOURCE_DRIFT')
    from economic_evidence import loss_table, delta, fixed
    tables = {'所得税费用表': 'income_tax', '其他收益': 'other_income', '资产减值损失': 'asset_impairment'}
    hits = {}
    tax = []
    tax_pages = []
    with fi.pymupdf().open(path) as doc:
        credit=loss_table(doc,ledger)
        if credit:
            hits['credit_impairment']=[credit]
            if evidence is not None:
                evidence.add('credit_impairment')
        for page, obj in enumerate(doc, 1):
            body = compact(obj)
            if '母公司财务报表主要项目' in body:
                break
            for title, key in tables.items():
                header = title + r'单位[：:]元(?:项目|产生其他收益的来源)本期发生额上期发生额'
                for match in re.finditer(header, body):
                    rows = []
                    pos = match.end()
                    while m := re.compile(r'([一-龥、]+)('+NUMBER+r')('+NUMBER+r')').match(body,pos):
                        pos = m.end()
                        if m[1]=='合计':
                            break
                        rows.append((m[1], money(m[2]), money(m[3])))
                    if not rows or len(set(x[0] for x in rows)) != len(rows):
                        continue
                    if key=='income_tax' and [r[0] for r in rows]!=['当期所得税费用','递延所得税费用']:
                        continue
                    facts = ledger['facts']
                    if key not in facts or key+'_prior' not in facts:
                        continue
                    cells = [facts[key+s] for s in ('','_prior')]
                    if any(c['scope']!='consolidated' or c['source_sha256']!=source['original_bytes_sha256']
                           or c['unit']!='元' for c in cells):
                        continue
                    totals = [D(c['yuan']) for c in cells]
                    if [sum(r[i] for r in rows) for i in (1,2)] != totals:
                        continue
                    if m and [money(m[2]),money(m[3])] != totals:
                        raise ValueError('NOTE_TOTAL_CONFLICT '+key)
                    require_pair(ledger,key,key+'_prior')
                    if key=='income_tax':
                        current,deferred=(a-b for _,a,b in rows)
                        def movement(amount):
                            if not amount:
                                return '持平'
                            return ('增加' if amount>0 else '减少')+f'{abs(amount)/10000:,.2f}万元'
                        tax_pages.append(page)
                        tax.append('当期所得税费用'+movement(current)+'，递延所得税费用'+movement(deferred)+'。税费合计'+movement(current+deferred)+'。')
                    from economic_evidence import amount
                    detail = '，'.join(label+amount(a-b) for label,a,b in rows)
                    boundary = '递延税项变动不能外推为经营收现或长期税率变化。' if key=='income_tax' else ''
                    if key=='income_tax' and all('net_profit'+s in facts for s in ('','_prior')):
                        net=delta(ledger,'net_profit')
                        boundary+='固定递延税费在上期水平，合并净利'+fixed(net,-deferred)+'。下期对照税前利润、当期税费与暂时性差异。'
                    if key=='other_income' and any('补助' in name for name,_,_ in rows):
                        boundary='补助计入其他收益，不能解释客户需求。订单须核对履约与验收时点，不能直接当作已确认收入。'
                    hits.setdefault(key,[]).append(f'第{page}页{title}，按原表符号同比变动为{detail}，合计{amount(totals[0]-totals[1])}。'+boundary)
    result = [v[0] for v in hits.values() if len(v)==1], tax[0] if len(tax)==1 else None
    return (*result, tax_pages if len(tax)==1 else []) if include_pages else result
