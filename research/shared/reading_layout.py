"""Shared report typography and scaled quantitative exhibits. No issuer parameters."""

from decimal import Decimal as D
from html import escape as h

STYLE = """
.scenario{display:grid;grid-template-columns:190px 1fr 120px;gap:10px;align-items:center;margin-top:12px}.scenario b{text-align:right}.scenario+.scenario{margin-top:3px}#effects .caption+h3{border-top:1px solid #d5deda;margin-top:20px;padding-top:16px;font-size:18px}
@media(max-width:680px){.scenario{grid-template-columns:1fr auto;gap:4px;font-size:15px}}
:root{--ink:#19333c;--sea:#137661;--muted:#536970;--copper:#905329;--line:#d5deda}
body{background:#fff;color:var(--ink);line-height:1.75}
main{padding-top:0;max-width:1260px}
header{border-top:0;border-bottom:1px solid var(--line);padding:17px 0;letter-spacing:.04em}
.mast{color:var(--sea);letter-spacing:.14em;font:600 14px Georgia}
.hero{background:#f6f1e7;box-shadow:0 0 0 100vmax #f6f1e7;clip-path:inset(0 -100vmax);display:grid;grid-template-columns:minmax(0,2.4fr) minmax(235px,1fr);gap:7%;padding:44px 4%;align-items:center}
.hero h1{font:700 clamp(34px,4.2vw,60px)/1.29 "Songti SC","Noto Serif CJK SC",serif;color:#282e2c;text-wrap:balance;letter-spacing:-.035em;margin:15px 0 18px}
.kicker{color:var(--copper);letter-spacing:.09em;font-weight:650;font-size:15px}
.dek{font-size:19px;line-height:1.85;margin:0}
.stats{border-left:1px solid #ad9c82;padding-left:30px}
.stats div+div{margin-top:16px}.stats b{font:700 33px/1.16 Georgia,serif;display:block;color:var(--copper)}
.stats small{display:block;color:#414d50}.stats strong{white-space:nowrap}
nav{display:flex;gap:14px 25px;flex-wrap:wrap;padding:16px 0;border-bottom:1px solid var(--line);font-size:14px}
a{color:#244853;text-decoration:none}a:hover{text-decoration:underline;color:var(--sea)}
figure,details{border:none;border-radius:0;margin:0;padding:22px 0}
details{border-bottom:1px solid var(--line);padding:13px 0}
#effects{padding:28px 0 6px}
#effects h3,.panel h3,#chain summary{font-size:23px;color:var(--ink)}
.axis{margin-top:8px}.bar{min-height:41px}.insight{background:#f2f6f4;padding:11px 19px;border-color:var(--sea)}
#chain{margin-top:26px;border-top:2px solid var(--ink)}
#chain summary{margin-bottom:12px}
section{display:block;border-top:2px solid var(--ink);margin-top:40px;padding-top:25px}
h2{font:700 clamp(26px,2.6vw,36px)/1.35 "Songti SC",serif}
section h2 .key{display:inline;margin-right:15px;font:italic 26px Georgia;color:#9a5c32}
.essay{max-width:820px;margin:22px auto 32px;font-size:18px}
.essay h3{font-size:21px;margin:24px 0 10px}.essay small{color:var(--sea)}
.panel{display:grid;grid-template-columns:minmax(0,32fr) minmax(0,65fr);gap:5%;align-items:start;border-top:1px solid var(--line);padding:32px 0}
.panel p{margin:10px 0 0;font-size:16px;line-height:1.8}
.panel figcaption small{display:block;margin-top:13px}
.panel .note{color:#455c63;font-size:15px;padding-top:9px}
.plot{background:#f6f8f7;padding:20px 23px 14px}
.scale,.measure{display:grid;grid-template-columns:29% minmax(0,1fr) 28%;gap:8px;align-items:center;font-size:15px}
.scale{font-size:13px;color:var(--muted);padding-bottom:7px}
.scale em,.twoval{display:flex;justify-content:space-between;font-style:normal}
.measure{position:relative;border-top:1px solid #dbe4e2;min-height:52px;padding:8px 0;line-height:1.45}
.measure>span:last-child,.scale>span:last-child{text-align:right}
.measure b{font-size:16px;font-weight:660;white-space:nowrap}
.measure b.old{color:#5a717a;font-weight:450}
.track{height:28px;position:relative;background:linear-gradient(#dbe4e2,#dbe4e2) center/100% 1px no-repeat}
.track i{position:absolute;display:block;height:13px;top:7px;background:#239878}
.track i.down{background:#bd6059}.track i.total{background:#263f47}
.track .ghost{background:#a1b2b8;top:3px;height:8px}.track .now{top:15px;height:8px}
.track:before{content:"";position:absolute;left:var(--zero);height:100%;border-left:1px solid #90a5a4}
.track.dots i{height:12px;width:12px;border-radius:50%;top:12px;transform:translateX(-50%);background:#147765;z-index:2}
.track.dots i.ghost{background:#fff;border:2px solid #647d85;z-index:3;top:3px}
.track.dots u{position:absolute;top:13px;height:2px;background:#637f83}
.measure.end{border-top:2px solid #49636a;font-weight:700}
.plot details{border-bottom:0;padding-bottom:0;font-size:14px}
.plot .caption{font-size:13px}
.footnote{font-size:14px;color:var(--muted);margin:10px 0}
section>div>details p{font-size:16px;margin:12px 0}.discussion{padding:14px 0}
@media(max-width:1050px){.panel{display:block}.plot{margin-top:15px}.hero{padding:30px 0;gap:26px}.panel figcaption{max-width:780px}.hero h1{font-size:39px}.stats b{font-size:27px}}
@media(max-width:700px){.hero{display:block}.hero h1{font-size:32px}.stats{border:none;border-top:1px solid #c2b59f;display:flex;justify-content:space-between;gap:6px;padding:14px 0 0;margin-top:16px}.stats div+div{margin:0}.stats b{font-size:19px}.stats small{font-size:13px}.dek,.essay{font-size:16px}.plot{padding:14px}.measure{grid-template-columns:minmax(0,1fr) auto;gap:4px}.track{grid-column:1/3;grid-row:2}.measure b{font-size:15px}.twoval{gap:12px}.scale{display:flex;justify-content:space-between}.scale em{gap:14px}.scale>span:first-child{display:none}nav{gap:8px 13px}.panel h3,#effects h3,#chain summary{font-size:20px}.panel{padding:22px 0}header{font-size:13px;padding:11px 0}.mast{font-size:13px}section{margin-top:23px}.bar{padding:7px 0}}
"""


def panel(p, i, display, table):
    kind = p['kind']
    rows = [(label, *map(D, r)) for label, *r in p['rows']]
    vals = [n for _, *ns in rows for n in ns]
    low = min(0, *vals)
    high = max(0, *vals)
    span = high - low or D(1)

    def pos(n):
        return (n - low) * 96 / span + 2

    zero = pos(0)
    pair = len(rows[0]) == 3
    dots = kind == 'margin'
    stock = kind in ('stock', 'debt')
    percent = dots or kind == 'mix'
    prior = '年初' if stock else '上年同期'
    now = '期末' if stock else '本期'
    units = '%' if percent else '人民币'
    heads = [prior, now] if pair else ['毛利率' if percent else '影响金额']

    def fmt(n):
        return display(n, signed=not pair and not percent, ratio=percent)

    def mark(n, style):
        left, width = min(zero, pos(n)), abs(pos(n) - zero)
        css = f'left:{pos(n)}%' if dots else f'left:{left}%;width:{width}%'
        return f'<i class="{style}" style="{css}"></i>'

    graph = []
    for j, (label, *ns) in enumerate(rows):
        end = j == len(rows) - 1 and kind in (
            'cash',
            'reclass',
            'quality',
            'split',
            'realization',
            'payments',
        )
        n = ns[0]
        old = ns[-1]
        stamps = ''
        if pair:
            stamps = mark(old, 'ghost')
            if dots:
                stamps += f'<u style="left:{min(pos(old),pos(n))}%;width:{abs(pos(old)-pos(n))}%"></u>'
        style = 'now' if pair else 'total' if end else 'down' if n < 0 else ''
        stamps += mark(n, style)
        digits = (f'<b class="old">{fmt(old)}</b>' if pair else '') + f'<b>{fmt(n)}</b>'
        graph.append(
            f'<div class="measure {"end" if end else ""}"><span>{h(label)}</span><div class="track {"dots" if dots else ""}" style="--zero:{zero}%">{stamps}</div><span class="{"twoval" if pair else ""}">{digits}</span></div>'
        )
    guide = '空心为上期，实心为本期' if dots else '上灰 · 下绿' if pair else '零点起算'
    caption = '、'.join(map(str, p['pages']))
    data = table(['项目', *heads], [[k, *[fmt(x) for x in reversed(r)]] for k, *r in rows])
    if p['source']:
        data += table(
            ['原行', '本期收入' if kind == 'mix' else now, '本期成本' if kind == 'mix' else prior, '物理页'],
            [[x['label'], *x['printed'], x['page']] for x in p['source']['rows']],
        )
    return f"""<figure class="panel" id="panel-{i}" data-kind="{kind}"><figcaption><span class="key">图 {i+3:02d}　/　{h((p['source'] or {}).get('axis','合并报表'))}</span>
    <h3>{h(p['question'])}</h3><p class="answer">{h(p['answer'])}</p><p class="note">{h(p['rival'])}</p></figcaption>
    <div class="plot"><div class="scale"><span>{units}</span><span>{guide}</span><span><em>{''.join('<span>'+x+'</span>' for x in heads)}</em></span></div>
    {''.join(graph)}<p class="caption">原件第 {caption} 页　·　同图同尺度 · 金额按元复算</p>
    <details><summary>复核数据与下期观察</summary>{data}<p>{h(p['test'])}</p></details></div></figure>"""
