"""Offline-only article layout. All amounts come from audited source expressions."""

from decimal import Decimal as D
from html import escape as h
import re

from dossier_profit_chain import build
from income_flow_v3 import render
from income_flow_audit import check
from reading_layout import STYLE as READING, panel

STYLE = """
*{box-sizing:border-box}
body{margin:0;color:#183747;background:#f6f6f1;font:17px/1.85 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1230px;margin:auto;padding:42px 36px 80px}
header,footer{display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;font-size:14px;letter-spacing:1px;border-top:3px solid #153747;padding-top:12px}
h1,h2,h3{line-height:1.35;letter-spacing:-.035em;margin:0}
h1{font-size:clamp(30px,4vw,46px);margin-top:30px;font-family:"Songti SC",serif}
h2{font-size:25px} h3{font-size:19px}
.dek{font-size:21px;margin:14px 0 24px}
figure,details{margin:18px 0;background:white;padding:26px;border:1px solid #dce4e4;border-radius:6px}
.caption,small,summary{color:#4a6770;font-size:14px;line-height:1.65}
.key{color:#176955;font-weight:700;letter-spacing:1.2px;font-size:14px}
.axis,.bar{display:grid;grid-template-columns:170px 1fr 126px;align-items:center;gap:10px;font-size:16px}
.axis{font-size:14px;color:#516574;padding:10px 0 4px}
.axis span:nth-child(2){display:flex;justify-content:space-between}
.bar{min-height:45px;border-top:1px solid #edf0ee}
.bar svg{display:block;width:100%;height:28px}
.bar b,.axis span:last-child{text-align:right}
.net{border-top:2px solid #234556;font-weight:700;font-size:18px}
.observation{padding:4px 0 0;font-size:16px}
[data-finding] b{color:#166253}
[data-finding] small{white-space:normal}
.insight{margin-top:14px;padding:14px 18px;background:#eef5f2;border-left:4px solid #288572;font-size:16px}
.insight p{margin:3px 0} .caption{margin:12px 0 0}
section{border-top:1px solid #bacdca;margin-top:30px;padding:24px 0 0;display:grid;grid-template-columns:230px minmax(0,1fr);gap:26px}
section p{margin:0 0 15px} section .key{display:block;margin-bottom:7px}
strong{font-weight:650} .evidence{margin-top:3px;overflow-wrap:anywhere;font-size:14px;color:#4a6770}
summary{cursor:pointer;font-weight:650}
table{width:100%;border-collapse:collapse;margin:12px 0;font-size:14px;text-align:right}
td,th{padding:8px 6px;border-bottom:1px solid #d8e0e1;overflow-wrap:anywhere}
td:first-child,th:first-child{text-align:left}
.flow svg{width:100%;height:auto;display:block}
.phone{display:none}
footer{margin-top:25px;letter-spacing:0;overflow-wrap:anywhere}
@media(max-width:840px){section{display:block}h2{margin-bottom:16px}main{padding:24px 18px}.desktop{display:none}.phone{display:block}.flow{max-width:450px;margin:auto}}
@media(max-width:600px){body{font-size:16px}figure,details{padding:14px}.axis,.bar{grid-template-columns:1fr auto;gap:0;font-size:15px}.axis span:nth-child(2){display:none}.bar{padding-top:5px}.bar svg{grid-column:1/3;grid-row:2;height:23px}.dek{font-size:18px}.insight{padding:10px}.net{font-size:16px}
thead{display:none}tr{display:block;padding:9px 0;border-bottom:1px solid #aac2be}td{border:0;display:flex;justify-content:space-between;gap:12px;padding:1px 2px}td:before{content:attr(data-title);flex-shrink:0;color:#59727d}td:first-child{font-weight:650;text-align:right}}
"""


def display(n, signed=False, ratio=False):
    n = D(n)
    scale, unit = (1, '%') if ratio else (100000000, '亿')
    if n and not ratio and abs(n) < 500000:
        scale, unit = (10000, '万') if abs(n) >= 100 else (1, '元')
    return ('+' if signed and n > 0 else '') + f'{n/scale:,.2f}' + unit


def table(head, rows):
    return (
        '<table><thead><tr>'
        + ''.join('<th>' + h(k) + '</th>' for k in head)
        + '</tr></thead><tbody>'
        + ''.join(
            '<tr>' + ''.join(f'<td data-title="{h(k)}">{h(str(v))}</td>' for k, v in zip(head, row)) + '</tr>'
            for row in rows
        )
        + '</tbody></table>'
    )


def page(ledger, story, compact=False):
    f, v, lead = ledger['facts'], story['values'], story['lead']
    period = story['period']
    title = period[:4] + '年' + {'9M': '前三季度', 'H1': '上半年', 'Q1': '第一季度', 'FY': '全年'}[period[4:]]

    def pages(keys):
        return '、'.join(str(n) for n in sorted({f[k]['page'] for k in keys}))

    def number(key):
        a = v[key]
        text = display(
            a['result'],
            key.startswith(('d_', 'line_')) or key in ('net', 'below_gp', 'without_ar', 'trading'),
            a['denominator'],
        )
        return f'<strong data-value="{key}">{text}</strong>'

    def prose(text):
        return re.sub(r'\{(\w+)\}', lambda m: number(m[1]), h(text))

    name = h(story['name'])
    style = (
        STYLE
        + READING
        + ('@media(min-width:841px){main{max-width:1390px}#chain{padding:12px}}' if compact else '')
    )
    body = [
        f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{name} · {title}</title><style>{style}</style><main>',
        f'<header><span class="mast">FINANCIALS IN VISUALS</span><span>{title}　/　合并报表研究</span></header>',
    ]
    cover = story['cover']
    stats = ''.join(
        f'<div><small>{h(label)}</small><b>{number(k)}</b><small>同比变动 {number(d)}</small></div>'
        for label, k, d in cover['stats']
    )
    body.append(
        f"""<div class="hero"><div><div class="kicker">{name}　/　{story['issuer']}</div>
        <h1>{h(cover['title'])}</h1><p class="dek">{h(cover['dek'])}</p></div><aside class="stats">{stats}</aside></div>
        <nav><a href="#effects">核心判断</a><a href="#chain">利润全图</a><a href="#s1">业务结构</a><a href="#s2">利润质量</a><a href="#s3">现金兑现</a><a href="#s4">资金安排</a><a href="#predicate">跟踪条件</a><a href="#source">源表</a></nav>"""
    )
    if lead['grade'] == 'NARROW':
        body.append('<p class="caption">证据范围有限，仅就已核实的收支与利润关系作判断。</p>')
    labels = [row[0] for row in lead['rows']]
    keys = ['line_' + str(i) for i in range(len(labels))]
    i, j = lead['driver'], lead['challenger']
    hinge = cover.get('test')
    body.append('<figure id="effects">')
    if hinge:
        label = hinge['label']
        key = hinge['metric']
        name_of_metric = '经营现金' if key == 'cfo' else '营业收入'
        values = [D(v['d_' + key]['result']), D(hinge['without'])]
        scale = max(map(abs, values))
        source = next(p for p in reversed(story['panels']) if p['kind'] == hinge['axis'])
        folios = sorted(set(source['pages']) | {f[key]['page']})
        body.append('<h3>图 01　' + name_of_metric + '同比变化的两种情形</h3>')
        for caption, x in zip(['实际变动', '固定' + label + '后'], values):
            w = abs(x) * 49 / scale
            offset = 50 - w if x < 0 else 50
            body.append(
                f'<div class="scenario"><span>{h(caption)}</span><div class="track" style="--zero:50%"><i class="{"down" if x<0 else ""}" style="left:{offset}%;width:{w}%"></i></div><b>{display(x,True)}</b></div>'
            )
        body.append(
            f'<p class="caption">仅把{h(label)}固定在上年同期，其余保持本期原值。两种情形相差 {display(abs(values[0]-values[1]))}，不可相加。原件第 {"、".join(map(str,folios))} 页。</p>'
        )
    body.append(
        '<h3>'
        + ('同期对照　' if hinge else '图 01　')
        + h(lead['name'])
        + '的同比变化由什么构成？</h3><div class="axis"><span>对净变动的贡献</span><span><i>减少</i><i>0</i><i>增加</i></span><span>人民币</span></div>'
    )
    peak = max(abs(D(v[k]['result'])) for k in keys + ['net'])
    for k, label in zip(keys + ['net'], labels + ['净变动']):
        n = D(v[k]['result'])
        width = abs(n) * D(490) / peak
        x = 500 - width if n < 0 else 500
        color = '#1e4151' if k == 'net' else '#ba5247' if n < 0 else '#19836b'
        body.append(
            f'<div class="bar {"net" if k=="net" else ""}" data-line="{k}"><span>{h(label)}</span>'
            f'<svg viewBox="0 0 1000 28" preserveAspectRatio="none" aria-label="{h(label)}">'
            f'<path d="M500 0V28" stroke="#82979d" stroke-width="2"/><rect x="{x}" width="{width}" y="5" height="18" fill="{color}"/></svg><b>{number(k)}</b></div>'
        )
    # Place discriminating observations next to the rival, before the ledger.
    observations = lead['observations']

    def finding(i):
        item = story['findings'][i]
        ref = '、'.join(map(str, item['pages']))
        return (
            f'<p data-finding="{i}"><b>{h(item["status"])}　</b>'
            f'<span>{h(item["text"])}</span> <small>原件第 {ref} 页</small></p>'
        )

    if observations:
        body.append('<div class="observation">' + finding(observations[0]) + '</div>')
    basis = '调整后上年同期' if story['comparisons'] else '上年同期'
    body.append(
        '<div class="insight"><p><b>反证　</b>'
        + h(lead['rival'])
        + '</p><p>'
        + h(lead['limit'])
        + '</p></div>'
    )
    body.append(
        '<p class="caption">比较基准为'
        + basis
        + '。支出按对结果的影响列示。原件第 '
        + pages([a for k in keys for a, _ in v[k]['terms']])
        + ' 页，按元复算后四舍五入显示。</p></figure>'
    )
    formulas = []
    for k, label in zip(keys, labels):
        terms = v[k]['terms']
        a, b = [
            sum(
                D(f[t]['yuan']) * s * (1 if side == 0 else -1)
                for t, s in terms
                if t.endswith('_prior') == bool(side)
            )
            for side in (0, 1)
        ]
        formulas.append([label, display(b), display(a), display(a - b, True), pages(t for t, _ in terms)])
    body.append(
        '<details><summary>展开贡献明细及比较期金额（按影响方向）</summary>'
        + table(['项目', '上年同期', '本期', '变动', '原页'], formulas)
        + '</details>'
    )
    if story['comparisons']:
        body.append(
            '<figure id="versions"><h3>单季与累计分列，比较只取调整后</h3><p class="caption">原件第 '
            + str(story['comparisons'][0]['page'])
            + ' 页。调整前列只供核对，不参与同比。</p>'
            + table(
                ['口径', '本期', '上年调整前', '上年调整后', '同比变动'],
                [
                    [
                        r['label'] + (' · 单季' if r['period'] == 'quarter' else ' · 累计'),
                        *[display(x) for x in r['amounts']],
                        display(r['change'], True),
                    ]
                    for r in story['comparisons']
                ],
            )
            + '</figure>'
        )
    chain_position = len(body)
    slots = {
        'operations': 1,
        'volume': 1,
        'gross': 1,
        'product': 1,
        'presentation': 1,
        'cost_reason': 1,
        'comparable': 1,
        'exception': 2,
        'cash_reason': 3,
        'cash_quality': 3,
        'direct': 3,
    }
    for i, (heading, *paragraphs) in enumerate(story['sections'], 1):
        body.append(f'<section><h2 id="s{i}"><span class="key">0{i}</span>{h(heading)}</h2><div>')
        for a in story['discussion']:
            if a['chapter'] == i:
                refs = [k for key in a['keys'] for k, _ in v[key]['terms']]
                body.append(
                    f'''<div class="essay"><h3>{h(a["title"])}</h3><p>{h(a["body"])}</p><small>下一期　{h(a["watch"])}　·　本节原件第 {"、".join(map(str,sorted(set(a['pages'])|{f[k]['page'] for k in refs})))} 页</small></div>'''
                )
        for j, p in enumerate(story['panels']):
            if p['chapter'] == i:
                body.append(panel(p, j, display, table))
        body.append('<details open><summary>本节账目与披露依据</summary>')
        for para in paragraphs:
            refs = [k for key in re.findall(r'\{(\w+)\}', para) for k, _ in v[key]['terms']]
            body.append(
                '<p>'
                + prose(para)
                + ('</p><p class="evidence">原件第 ' + pages(refs) + ' 页' if refs else '')
                + '</p>'
            )
        for j, item in enumerate(story['findings']):
            if slots.get(item['kind'], 4) == i and (not observations or j != observations[0]):
                body.append(finding(j))
        body.append('</details></div></section>')
    body.append(
        '<section><h2>下一次怎样验证</h2><div><p>'
        + (
            '<b>标题判断　</b>' + h(cover['test']['text']) + '</p><p><b>贡献桥　</b>'
            if 'test' in cover
            else ''
        )
        + '<span id="predicate">'
        + h(lead['test'])
        + '</span>'
        + '</p><p>后续累计期与各自上年同期比较。仅使用本份披露，未作同行排名、估值或经营因果推断。</p></div></section>'
    )
    try:
        bundle = build(ledger)
    except (ValueError, KeyError, ArithmeticError):
        # The formal compiler already has a closed signed alternative. Do not
        # let an early positive-only preview block that legal research route.
        from mechanism_exhibits import industrial_profit_overview
        from source_publication import cited, signed_bridge_checkpoints
        signed = industrial_profit_overview(ledger)
        if not signed or signed['family'] != 'signed_bridge':
            raise
        signed_bridge_checkpoints(ledger, signed)
        bundle = None
    used = set(bundle['facts']) | set(bundle['comparatives']['facts']) if bundle is not None else set(cited(signed))
    for a in v.values():
        used.update(k for k, _ in a['terms'])
        if a['denominator']:
            used.add(a['denominator'])
    graphs = []
    for mobile in (False, True):
        if bundle is not None:
            svg = render(bundle, mobile=mobile)
            check(svg, bundle)
        else:
            from source_publication import chart
            from source_publication_audit import check_vector_source
            svg = chart(ledger, dict(signed, adaptive_layout='BRIDGE_LABEL_CLEARANCE_V1'), mobile)
            check_vector_source(svg, ledger)
        graphs.append('<div class="flow ' + ('phone' if mobile else 'desktop') + '">' + svg + '</div>')
    body.insert(
        chain_position,
        '<details id="chain" open><summary>图 02　营业收入如何变成归母净利润？</summary>'
        + ''.join(graphs)
        + '<small>会计关系，非现金流向。原件第 '
        + pages(bundle['facts'] if bundle is not None else sorted(cited(signed)))
        + ' 页。</small></details>',
    )
    # These exhibits extend, never replace, the original article and its figures.
    # Include only cells eligible for the same independent PDF reread.
    from sector_analysis import analyse
    from research_capabilities import assess
    from evidence_spread import STYLE as SPREAD_STYLE, exhibit, chain_exhibit
    tests = analyse(ledger, assess(ledger)['blockers'])
    previous = str(int(period[:4])-1) + period[4:]
    usable, exhibits = [], []
    for t in tests:
        if 'prior' not in t:
            continue
        keys = {key+s for key in t['keys'] for s in ('','_prior')}
        if not all(f.get(k,{}).get('source_cells') and f[k]['source_cells'][0].get('bbox') for k in keys):
            continue
        fragment = exhibit(t,period,previous)
        if fragment:
            usable.append(t)
            used.update(keys)
            exhibits.append('<details><summary>'+h(t['question'])+'</summary>'+fragment+'</details>')
    if exhibits:
        body[0]=body[0].replace('</style>',SPREAD_STYLE+'</style>')
        body.append('<section id="economic-tests"><h2>再检验：哪些变动被合计掩盖？</h2>'+
                    chain_exhibit(usable,period,previous)+''.join(exhibits)+'</section>')
    rows = []
    for k in sorted(used, key=lambda k: (f[k]['page'], f[k]['source_cells'][0]['bbox'][1], k)):
        a = f[k]
        rows.append(
            [
                a['label'],
                a['period'],
                a['source_column'],
                a['source_cells'][0]['printed'],
                a['yuan'],
                a['page'],
            ]
        )
    body.append(
        '<details id="source"><summary>逐格核对 · 原表列示与入账符号</summary>'
        + table(['科目', '期间', '列', '原表', '人民币元', '原页'], rows)
        + '</details>'
    )
    body.append('<footer>原件 SHA-256　' + story['sha256'] + '</footer></main></html>')
    return ''.join(body), sorted(used)
