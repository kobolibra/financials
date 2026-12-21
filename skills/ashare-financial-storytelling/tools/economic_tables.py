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
    return panels
