"""Read independent axes of operations. Retain literal rows and header witnesses."""

from collections import defaultdict
from decimal import Decimal as D
import re

M = r'-?[\d,]+\.\d{2}'
NAME = r'[\u4e00-\u9fffA-Za-z、/]{2,24}'


def read_tables(doc, ledger):
    f = ledger['facts']
    if ledger['issuer'].get('restatement_review_required'):
        return []

    def n(k):
        return D(f[k]['yuan']) if k in f else None

    texts = [re.sub(r'[ \t\r\u3000]+', '', p.get_text()) for p in doc]
    panels = []
    for i, t in enumerate(texts):
        flat = t.replace('\n', '')
        if i > len(texts) // 2 and '母公司财务报表主要项目' in flat:
            break

        def rows(rx, part, idx=(2, 3)):
            result = []
            for m in re.finditer(rx, part, re.M):
                raw = m[0].replace('\n', '')
                if flat.count(raw) != 1 and m[1] not in ('合计', '小计'):
                    continue
                a, b = (m[j] for j in idx)
                result.append(
                    dict(
                        label=m[1],
                        page=i + 1,
                        start=flat.index(raw),
                        raw=raw,
                        printed=[a, b],
                        amounts=[str(D(x.replace(',', ''))) for x in (a, b)],
                    )
                )
            return result

        def add(kind, axis, rs, header, anchor):
            if len(rs) < 2 or len(rs) > 12 or len(set(x['label'] for x in rs)) != len(rs):
                return
            if any(x['kind'] == kind and x['axis'] == axis for x in panels):
                return
            panels.append(
                dict(
                    kind=kind,
                    axis=axis,
                    header=header + 1,
                    anchor=anchor,
                    rows=rs,
                    period=ledger['issuer']['fiscal_period'],
                    sha=ledger['issuer']['filing_sha256'],
                    unit='元',
                )
            )

        def sums(rs):
            return tuple(sum(D(r['amounts'][k]) for r in rs) for k in (0, 1))

        if (
            i < len(texts) * 0.45
            and not re.search('单位[：:](千|万|百万)元', flat)
            and '单位：元' in ''.join(texts[max(0, i - 1) : i + 1])
        ):
            for m in re.finditer(r'主营业务分(地区|销售模式|行业|产品)情况\n', t):
                part = t[m.end() :].split('主营业务分')[0]
                if '营业收入\n营业成本' not in part:
                    continue
                rs = rows(rf'^({NAME})\n({M})\n({M})\n(-?\d+\.\d\d)%?$', part)
                if not rs or rs[-1]['label'] not in ('合计', '小计'):
                    continue
                if sums(rs[:-1]) != tuple(map(D, rs[-1]['amounts'])):
                    continue
                if any(a <= 0 or a < b for a, b in [map(D, r['amounts']) for r in rs]):
                    continue
                if sums(rs[:-1])[0] > n('rev'):
                    continue
                add('mix', m[1], rs[:-1], i, '主营业务分' + m[1] + '情况')
            # Two exact revenue columns. Parent and child lines never enter the same sum.
            for m in re.finditer(r'^(分销售模式|分产品|分地区|营业收入项目)$', t, re.M):
                part = re.split(r'\n(?:分产品|分地区|分销售模式|合计|（\d）)', t[m.end() :])[0]
                rs = rows(rf'^({NAME})\n({M})\n-?\d+\.\d\d%?\n({M})\n-?\d+\.\d\d%?$', part)
                if sums(rs) == (n('rev'), n('rev_prior')):
                    add('sales', m[1], rs, i, m[1])
                elif rs and '合计' in t[m.end() :] and '主营业务收入' in flat:
                    total = rows(rf'^(合计)\n({M})\n100\.00%?\n({M})\n100\.00%?$', t[m.end() :])
                    if (
                        total
                        and sums(rs) == sums(total[:1])
                        and all(a <= n(k) for a, k in zip(sums(rs), ('rev', 'rev_prior')))
                    ):
                        add('sales', '主营业务', rs, i, m[1])
        if not ledger.get('cash_reconciliation_keys') and '经营活动产生的现金流量净额' in flat:
            # A continuation inherits only the immediately preceding verified header.
            header = i if '本期金额上期金额' in flat else i - 1
            intro = texts[header].replace('\n', '') if header >= 0 else ''
            if ('现金流量表补充资料' in intro and '本期金额上期金额' in intro and '单位：元' in intro
                    and not re.search('单位[：:](千|万|百万)元|母公司现金流量表', intro + flat)):
                end = rows(rf'^(经营活动产生的现金流量净额)\n({M})\n({M})$', t)
                if len(end) == 1 and sums(end) == (n('cfo'), n('cfo_prior')):
                    before = t.split('经营活动产生的现金流量净额')[0]
                    rs = rows(
                        rf'^(经营性应收项目的减少|经营性应付项目的增加|存货的减少)（[^（）]{{3,25}}）\n({M})\n({M})$',
                        before,
                    )
                    add('partial', '营运资金调节', rs, header, '本期金额上期金额')
        if '存货分类' in flat and '期末余额期初余额' in flat and '单位：元' in flat:
            rs = rows(rf'^({NAME})\n({M})\n\2\n({M})\n\3$', t.split('存货分类')[-1])
            if (
                rs
                and rs[-1]['label'] == '合计'
                and sums(rs[:-1]) == sums(rs[-1:]) == (n('inventory'), n('inventory_prior'))
            ):
                add('stock', '存货账面价值', rs[:-1], i, '存货分类')
        if (
            '关联交易内容本期发生额上期发生额' in flat
            and '出售商品/提供劳务情况表' in flat
            and '单位：元' in flat
        ):
            groups = defaultdict(list)
            for j in range(i, min(len(texts), i + 4)):
                block = texts[j].split('出售商品/提供劳务情况表')[-1].split('关联受托管理')[0]
                if j != i and re.search('关联租赁|母公司财务报表', block):
                    break
                for m in re.finditer(rf'^({NAME}公司)\n({NAME}收入)\n({M})\n({M})$', block, re.M):
                    raw = m[0].replace('\n', '')
                    groups[m[2]].append(
                        dict(
                            page=j + 1,
                            label=m[1],
                            raw=raw,
                            start=texts[j].replace('\n', '').index(raw),
                            printed=[m[3], m[4]],
                            amounts=[str(D(x.replace(',', ''))) for x in (m[3], m[4])],
                        )
                    )
            for axis, rs in groups.items():
                rs = sorted(rs, key=lambda r: -D(r['amounts'][0]))[:3]
                if sums(rs)[0] > n('rev') / 10:
                    add('related', axis, rs, i, '关联交易内容本期发生额上期发生额')
    for table in panels:
        if table['kind'] != 'sales':
            continue
        for row in table['rows']:
            # Same label, same revenue, cost printed as the identical amount,
            # and an explicit zero margin. No inference about previous costs.
            text = texts[row['page'] - 1]
            a = re.escape(row['printed'][0])
            match = re.search(r'^' + re.escape(row['label']) + rf'(?:/成本)?\n{a}\n{a}\n0\.00%?$', text, re.M)
            if match and '营业成本' in text[: match.start()] and '毛利' in text[: match.start()]:
                row['zero_margin'] = match[0].replace('\n', '')
    if ledger['issuer'].get('operating_evidence_version'):
        for grid in operating_mix(doc, ledger):
            if 1 < len(grid['rows']) <= 12 and not any(
                    t['kind']=='mix' and t['axis']==grid['axis'] for t in panels):
                panels.append(grid)
    return panels


def mix_header(rows):
    """Identify columns by their headers, including the printed change in points."""
    header = list(rows[0]['text'])
    # A wrapped YoY heading may be split by a horizontal rule. Only join
    # matching vertical lanes and keep the original cells for replay.
    head = rows[0]
    if len(rows)>1 and any('比上' in x and not x.endswith('增减') for x in header):
        lower=rows[1]
        seen=set()
        for j,part in enumerate(lower['text']):
            if not part:
                continue
            box=lower['boxes'][j]
            lanes=[i for i,b in enumerate(head['boxes']) if b and box and b[::2]==box[::2]]
            if len(lanes)!=1 or lanes[0] in seen:
                raise ValueError('MIX_WRAPPED_HEADER_DRIFT')
            i=lanes[0]
            if not re.fullmatch(r'(?:营业收入|营业成本|毛利率)比上年同期增减',header[i]+part):
                raise ValueError('MIX_WRAPPED_HEADER_DRIFT')
            seen.add(i)
            header[i]+=part
        if any('比上' in x and not x.endswith('增减') for x in header):
            raise ValueError('MIX_WRAPPED_HEADER_DRIFT')
        head=dict(head, continuation=lower)
        rows=[head,*rows[2:]]
    columns = {}
    for j, label in enumerate(header):
        for key, pattern in [
            ('rev', r'(?:营业|主营业务)?收入'),
            ('cost', r'(?:营业|主营业务)?成本'),
            ('rate', r'毛利率(?:[（(]%[）)])?'),
            ('points', r'毛利率(?:比上年同期|同比|比上年)增减(?:[（(]%[）)])?'),
            ('growth', r'(?:营业)?收入(?:比上年同期|同比|比上年)增减(?:[（(]%[）)])?'),
        ]:
            if re.fullmatch(pattern, label):
                if key in columns:
                    raise ValueError('MIX_DUPLICATE_COLUMN')
                columns[key] = j
    return head,rows[1:],columns


def mix_grid(rows, unit, ledger):
    head,body,columns=mix_header(rows)
    rows=[head,*body]
    if not {'rev', 'cost', 'rate'} <= columns.keys() or not unit:
        return []
    scale = D(unit['scale'])
    groups = defaultdict(list)
    axis = None
    for row in rows[1:]:
        cells = row['text']
        if any('单位：' in c or '单位:' in c or '母公司' in c for c in cells):
            raise ValueError('MIX_SCOPE_CHANGE')
        heading = re.fullmatch(
            r'(?:主营业务)?(?:按|分)(行业|产品|服务|地区|区域|销售模式|渠道)(?:或服务)?(?:情况)?', ''.join(cells)
        )
        if heading and sum(map(bool,cells))==1:
            axis = heading[1]
            if axis in groups:
                raise ValueError('MIX_DUPLICATE_AXIS')
        elif axis and any(cells):
            groups[axis].append(row)

    def facts(k):
        return D(ledger['facts'][k]['yuan'])

    limits = [facts('rev'), facts('cogs')]
    result = []
    for axis, group in groups.items():
        entries = []
        for row in group:
            label = ''.join(row['text'][:min(columns.values())])
            strings = {}
            for k,idx in columns.items():
                box = (head.get('boxes') or [])[idx] if head.get('boxes') else None
                if not box:
                    strings[k] = row['text'][idx]
                    continue
                center = (box[0]+box[2])/2
                matches = [i for i,b in enumerate(row['boxes']) if b and b[0]<center<b[2]]
                if len(matches)!=1:
                    raise ValueError('MIX_AMBIGUOUS_LANE')
                b=row['boxes'][matches[0]]
                if any(b[0] < (other[0]+other[2])/2 < b[2]
                       for j in columns.values() if j!=idx and (other:=head['boxes'][j])):
                    raise ValueError('MIX_MERGED_AMOUNT')
                strings[k]=row['text'][matches[0]]
            if not label or any(
                not re.fullmatch(r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?', strings[k])
                for k in ('rev', 'cost')
            ):
                break
            money = [strings[k] for k in ('rev', 'cost')]
            a, b = [D(x.replace(',', '')) * scale for x in money]
            rate = strings['rate']
            if not a or not re.fullmatch(r'-?\d+(?:\.\d+)?%', rate):
                break
            display = D(rate[:-1])
            if abs((a - b) * 100 / a - display) > D(5).scaleb(display.as_tuple().exponent - 1):
                raise ValueError('MIX_MARGIN_CONFLICT')
            for k in ('points', 'growth'):
                if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?%', strings.get(k, '')):
                    strings.pop(k, None)
            entries.append(
                dict(
                    label=label,
                    page=row['page'],
                    amounts=[str(a), str(b)],
                    printed=money,
                    grid=row,
                    cells=strings,
                )
            )
        else:
            total = entries.pop() if entries and entries[-1]['label'] in ('合计', '小计') else None
            if not entries or any(r['label'] in ('小计', '合计') for r in entries):
                continue
            sums = [sum(D(x['amounts'][i]) for x in entries) for i in range(2)]
            if (
                len(set(x['label'] for x in entries)) != len(entries)
                or any(x > y for x, y in zip(sums, limits))
                or (total and sums != list(map(D, total['amounts'])))
                or (sums[0] == limits[0] and sums[1] != limits[1])
            ):
                raise ValueError('MIX_CLOSURE')
            result.append(
                dict(
                    kind='mix',
                    axis=axis,
                    rows=entries,
                    unit='元',
                    declaration=unit,
                    header=rows[0]['page'],
                    columns=columns,
                    head=rows[0],
                    total=total,
                    complete=sums == limits,
                    scope='consolidated' if sums == limits else 'partial',
                    period=ledger['issuer']['fiscal_period'],
                    sha=ledger['issuer']['filing_sha256'],
                )
            )
    return result


def operating_mix(doc, ledger):
    from table_evidence import ruled, money_header
    from fin_intake import squash

    issuer = ledger['issuer']
    if issuer.get('restatement_review_required') or not {'rev', 'cogs'} <= ledger['facts'].keys():
        return []
    mixes = []
    for i in range(min(len(doc), ledger['facts']['rev']['page'] - 1)):
        page = doc[i]
        text = squash(page.get_text())
        if (
            '毛利率' not in text
            or '成本' not in text
            or not re.search('分产品|分地区|分行业|按产品|按地区|分渠道', text)
        ):
            continue
        for prefix, rows in ruled(page):
            if '母公司' in prefix[-60:]:
                continue
            unit = money_header(prefix)
            if not unit or not re.search('同比|比上', ''.join(rows[0]['text'])):
                continue
            if re.search(r'20\d\d年', prefix) and issuer['fiscal_period'][:4] + '年' not in prefix:
                continue
            try:
                grids=mix_grid(rows,unit,ledger)
            except ValueError as error:
                if str(error) not in {"MIX_WRAPPED_HEADER_DRIFT","MIX_AMBIGUOUS_LANE","MIX_MERGED_AMOUNT","MIX_DUPLICATE_COLUMN"}:
                    raise
                issue=dict(page=i+1,code=str(error),omitted="operating_mix")
                if issue not in ledger.setdefault("optional_issues",[]):
                    ledger["optional_issues"].append(issue)
                continue
            for grid in grids:
                if any(m['axis'] == grid['axis'] for m in mixes):
                    raise ValueError('MIX_AMBIGUOUS_TABLE')
                mixes.append(grid)
    return mixes


def operating_context(doc, ledger):
    """Use management's own clauses only. No earnings estimate for named initiatives."""
    from fin_intake import squash

    traces = []
    for no in range(1, ledger['facts']['rev']['page']):
        text = squash(doc[no - 1].get_text())
        for sentence in re.split('[。；]', text):
            parts = sentence.split('，')
            if not re.search('公司|本集团', sentence) or len(parts) < 2:
                continue
            for i, part in enumerate(parts):
                if not re.search('公司.*(?:拓展|布局|开发|交付|产品获得)', part) or re.search(
                    '预计|拟|截至|[％%]', part
                ):
                    continue
                nearby = '，'.join(parts[i : i + 3])
                if not re.search('客户开发|客户验证|批量交付|产线爬坡|产品布局', nearby):
                    continue
                start = nearby.find('公司')
                if start > 0 and nearby[start - 1] not in '，、时外':
                    continue
                clause = nearby[start:]
                if len(clause) > 96 or re.search(r'\d|子公司|参股公司', clause):
                    continue
                traces.append(dict(page=no, raw=clause, start=text.index(clause)))
    return traces[:3]
