"""Research exhibits built from validated, comparable sector observations.

A disclosed amount, an accounting contrast, and a causal explanation are not
interchangeable. No ticker lookup, industry priors, simulated data or plugs.
"""
from decimal import Decimal as D, localcontext
from fractions import Fraction as F
from html import escape as esc

# No ratio of a potentially signed, unstable profit/P&L or of premium volumes.
NORMALIZE = {
    'gross': ('每百元营业收入留下的毛利', '收入规模', '毛利率', '产品售价、结构与单位成本需分别由经营附注验证。'),
    'delivery': ('每百元合并收入留下的毛利', '合并收入规模', '合并毛利率', '不同批次交付和非开发业务会改变合并毛利率；不能当作签约房价。'),
    'interest': ('每百元利息收入留下的净利息收入', '利息收入规模', '净额占收息比', '分母是利息收入，不是平均生息资产。这不是净息差，不能推断贷款定价。'),
    'service': ('每百元保险服务收入扣服务费用后的差额', '服务收入规模', '服务差额率', '不含分出再保险和投资财务损益，不是承保利润率，不能用签单保费替代分母。'),
}
def rational(x):
    return F(D(str(x)))


def dec(x, places=2):
    # Exact fractions until display. Round once, never show signed rounded zero.
    x = F(x)
    with localcontext() as ctx:
        ctx.prec = max(48, len(str(abs(x.numerator))) + places + 4)
        n = (D(x.numerator) / D(x.denominator)).quantize(D(1).scaleb(-places))
    return f'{n if n else abs(n):,.{places}f}'


def amount(x):
    x = F(x)
    places = 2 if not x or abs(x) >= 500000 else 6
    return dec(x / 100000000, places)


def branch(t):
    """Return quantitative, testable statements or nothing when unverifiable."""
    if not all(k in t for k in ('current', 'prior', 'effects', 'change')):
        return None
    cur, old = ([rational(i) for i in t[k]['yuan']] for k in ('current','prior'))
    e = tuple(rational(i) for i in t['effects'])
    change = rational(t['change'])
    sign=t['sign']
    if (sign not in (-1,1) or len(cur)!=3 or len(old)!=3 or len(e)!=2
            or any(row[0]+sign*row[1]!=row[2] for row in (cur,old))
            or e!=(cur[0]-old[0],sign*(cur[1]-old[1]))
            or sum(e)!=change or cur[2]-old[2]!=change):
        raise ValueError('RESEARCH_DRIVER_DRIFT')
    kind = ('flat' if not any(e) else 'cancel' if change == 0 else
            'offset' if e[0] * e[1] < 0 else 'one' if 0 in e else 'aligned')
    normalized = None
    if t['id'] in NORMALIZE and old[0] > 0 and cur[0] > 0:
        rate0, rate1 = old[2]/old[0], cur[2]/cur[0]
        # Symmetric midpoint (Shapley over two orderings) is exact, including
        # loss-making periods. No residual booked to the preferred factor.
        volume = (cur[0]-old[0]) * (rate1+rate0)/2
        conversion = (rate1-rate0) * (cur[0]+old[0])/2
        if volume + conversion != change:
            raise ValueError('RESEARCH_RATIO_BRIDGE_DRIFT')
        normalized = (rate0, rate1, volume, conversion)
    return dict(kind=kind, effects=e, change=change, cur=cur, old=old, normalized=normalized)


def cash_chain(tests):
    """Connect profit realization and reinvestment only at an identical CFO node."""
    data = {t['id']:t for t in tests}
    c, i = data.get('cash'), data.get('investment')
    if not c or not i or not branch(c) or not branch(i):
        return None
    for k in ('prior','current'):
        if c['keys'][1] != i['keys'][0] or rational(c[k]['yuan'][1]) != rational(i[k]['yuan'][0]) or c[k]['pages'][1] != i[k]['pages'][0]:
            return None
    rows = lambda k: [rational(c[k]['yuan'][0]), -rational(c[k]['yuan'][2]), -rational(i[k]['yuan'][1])]
    parts = [x-y for x,y in zip(rows('current'),rows('prior'))]
    total = rational(i['change'])
    if sum(parts) != total:
        raise ValueError('RESEARCH_CASH_CHAIN_DRIFT')
    return parts,total


STYLE = """
.rproof{--rp-ink:#19333c;--rp-muted:#516870;--rp-line:#cdd7d1;color:var(--rp-ink);background:#fffefa;border:1px solid var(--rp-line);padding:clamp(16px,3vw,34px);border-radius:5px;font:15px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums;min-width:0}
.rproof *{box-sizing:border-box}.rproof h3,.rproof h4,.rproof p{margin:0}
.rproof .rk{font:650 11px/1.5 system-ui,sans-serif;letter-spacing:.1em;color:#176955}
.rproof h3{font:bold clamp(21px,2.6vw,29px)/1.45 Georgia,"Noto Serif CJK SC",serif;margin:4px 0 13px}
.rproof h4{font-size:15px}.rproof .cap{font-size:13px;color:var(--rp-muted)}
.rproof .ev{border-top:1px solid var(--rp-line);padding-top:14px;margin-top:15px}
.rproof .rrow{display:grid;align-items:center;grid-template-columns:minmax(76px,1.15fr) minmax(64px,1.55fr) minmax(56px,.85fr);gap:8px;margin:5px 0;font-size:13px}
.rproof .rrow b{font:600 14px/1.3 system-ui,sans-serif;text-align:right}
.rproof .rtrack{display:block;position:relative;height:19px;background:linear-gradient(to right,transparent calc(50% - .5px),#99aaa7 50%,transparent calc(50% + 1px))}
.rproof .rfill{display:block;position:absolute;top:5px;height:9px;background:#217962}
.rproof .rfill.neg{background:#ae5852}.rproof .rtotal{border-top:1px dotted #b0beb9;padding-top:4px}
.rproof .rsummary{margin-top:10px}.rproof .rcall{padding:10px 13px;border-left:3px solid #6b9485;background:#eff4ee;margin:10px 0}
.rproof summary{cursor:pointer;color:#185d51;font-size:13px;font-weight:650}.rproof details p{font-size:13px;margin:5px 0;overflow-wrap:anywhere}
.rproof .eperiods{display:flex;align-items:baseline;gap:15px;flex-wrap:wrap;margin:7px 0}.rproof .eperiods b{font:600 19px/1.25 Georgia,serif}
@media(max-width:540px){.rproof{padding:15px}.rproof .rrow{grid-template-columns:minmax(72px,1.1fr) minmax(50px,.85fr) minmax(56px,.85fr);font-size:12px}.rproof .rrow b{font-size:13px}.rproof h3{font-size:21px}}
@media(prefers-color-scheme:dark){
.rproof{--rp-ink:#e4ebe9;--rp-muted:#a7b7b7;--rp-line:#40575b;--rp-cost:#e58784;--rp-profit:#5cc6a2;background:#142327}
.rproof .rk,.rproof summary{color:#5cc6a2}.rproof .rcall{background:#1a2b30}
.rproof .rfill{background:var(--rp-profit)}.rproof .rfill.neg{background:var(--rp-cost)}
}
"""


def bars(labels, values):
    top = max([abs(x) for x in values]+[F(0)]) or 1
    out=[]
    for index,(label,v) in enumerate(zip(labels,values)):
        width=abs(v)/top*50
        left=50-width if v<0 else F(50)
        sign='−' if v<0 else '+' if v else ''
        out.append(f'<div class="rrow{" rtotal" if index==len(values)-1 else ""}"><span>{esc(label)}</span>'
                   f'<span aria-hidden="true" class="rtrack"><i class="rfill{" neg" if v<0 else ""}" style="left:{float(left):.8f}%;width:{float(width):.8f}%"></i></span>'
                   f'<b>{sign}{amount(abs(v))}</b></div>')
    return ''.join(out)


def waterfall(labels, changes):
    """Contribution walk from zero to the net change, not a funding-flow diagram."""
    edges=[F(0)]
    for v in changes:
        edges.append(edges[-1]+v)
    lo, hi=min(edges),max(edges)
    span=hi-lo or F(1)
    starts=edges[:-1]+[F(0)]
    ends=edges[1:]+[edges[-1]]
    out=[]
    for j,(label,start,end) in enumerate(zip(labels,starts,ends)):
        amt=end-start
        x,y=float(100*(min(start,end)-lo)/span),float(100*abs(amt)/span)
        zero=float(-100*lo/span)
        color='var(--rp-ink)' if j==len(labels)-1 else 'var(--rp-cost,#ae5852)' if amt<0 else 'var(--rp-profit,#217962)'
        out.append(f'<div class="rrow{" rtotal" if j==len(labels)-1 else ""}"><span>{esc(label)}</span>'
                   f'<span class="rtrack" aria-hidden="true" style="background:none;border-bottom:1px dotted #e0e8e3">'
                   f'<i style="position:absolute;left:{zero:.7f}%;height:100%;border-left:1px solid #99aaa7"></i>'
                   f'<i class="rfill" style="left:{x:.7f}%;width:{y:.7f}%;background:{color}"></i></span>'
                   f'<b>{("−" if amt<0 else "+" if amt else "")+amount(abs(amt))}</b></div>')
    return ''.join(out)


def sources(t):
    lines=[]
    for k, label in [('prior','上年同期'),('current','本期')]:
        cells=t[k]
        lines.append(f'<p>{label}（元）：'+ '；'.join(f'{esc(l)} {esc(str(v))}（原件 p.{p}）' for l,v,p in zip(t['labels'][:2],cells['yuan'][:2],cells['pages'][:2]))+'</p>')
    return ''.join(lines)


def exhibit(t, now, before):
    x=branch(t)
    if not x: return ''
    a,b,total = map(esc,t['labels']); e=x['effects']; change=x['change']
    large = 0 if abs(e[0])>=abs(e[1]) else 1
    labels=[a,b]
    if x['kind']=='offset':
        head=f'{labels[large]}的变动占上风，另一项向相反方向抵消。'
        cap=f'反向项抵消较大贡献的 {dec(abs(e[1-large]/e[large])*100,1)}%。这个比例不是利润增速。'
    elif x['kind']=='cancel':
        head='两项变动恰好抵消，合计未变。';cap='只看合计会漏掉两项方向相反的变化。'
    elif x['kind']=='flat':
        head='两项金额均持平。';cap='不能从这两项推断本期出现了新的驱动。'
    elif x['kind']=='one':
        head=f'只有{labels[large]}发生变化。';cap='另一项金额不变，对净变动的算术贡献为零。'
    else:
        head='两项变动同向'+('抬高' if change>0 else '压低')+total+'。'
        cap='这是两项对差额的有符号影响，不是对企业经营好坏的评分。'
    out=[f'<div class="rproof"><span class="rk">变动归因 · {esc(before)} → {esc(now)}</span><h3>{head}</h3>',
         f'<p class="cap">单位：亿元。正号抬高「{total}」，负号压低它；从零累计，合计单列。</p>',
         waterfall([*t['labels'][:2],'净变动'],e),f'<p class="rsummary">{cap}</p>']
    if x['normalized']:
        r0,r1,vol,eff=x['normalized']
        name,vl,ef,limit=NORMALIZE[t['id']]
        opposite=vol*eff<0
        out += [f'<div class="ev"><span class="rk">规模还是单位经济性</span><h4>{name}（元）</h4>',
                f'<div class="eperiods"><span>{esc(before)} <b>{dec(100*r0)}</b></span><span>→</span><span>{esc(now)} <b>{dec(100*r1)}</b></span></div>',
                f'<p class="cap">与上图是同一净变动的另一种拆法，不可相加。下图单位：亿元。</p>',
                bars([vl,ef,'净变动'],[vol,eff,change]),
                f'<p class="rsummary">{"规模和单位差额朝相反方向变化，合计掩盖了这组背离。" if opposite else "把规模变化与每元收入所留差额分开，才能检验增长是否只是放大了原有规模。"}{limit}</p></div>']
    # This break-even value is an identity test, never an estimate or guidance.
    threshold=(x['old'][2]-x['cur'][0])/t['sign']
    nonnegative=t['id'] in ('gross','delivery','service','interest','investment')
    if not nonnegative or threshold>=0:
        difference=x['cur'][1]-threshold
        relation='高于' if difference>0 else '低于' if difference<0 else '等于'
        out += [f'<details class="ev"><summary>反向检验：维持上年同期结果需要什么条件？</summary>'
                f'<p>若固定本期{a}，要使{total}与上年同期相等，{b}须为 {amount(threshold)} 亿元。'
                f'本期实际{relation}该值'+(f' {amount(abs(difference))} 亿元。' if difference else '。')+
                '这是反推的等值条件，不是业绩预测，也不证明经营活动可以独立调整其中一项。</p></details>']
    out += [f'<div class="rcall"><b>下一份披露看什么</b><p>{esc(t["next_check"])}</p></div>',
            '<details><summary>展开复算依据与判断边界</summary>'+sources(t)+f'<p>{esc(t["boundary"])}</p>']
    if x['normalized']:
        out.append('<p>率＝差额÷第一项。规模效应＝第一项变动×两期平均率；单位效应＝率差×两期平均第一项。两项以未舍入分数相加，严格等于净变动；图中显示值分别舍入。</p>')
    out+=['</details></div>']
    return ''.join(out)


def chain_exhibit(tests, now, before):
    proof=cash_chain(tests)
    if proof is None:return ''
    parts,total=proof
    ts={t['id']:t for t in tests}
    if parts[0]>0 and total<0:
        finding='利润增加了，但兑现差额与购建支出的合计影响超过新增利润，购建后现金反而减少。'
    elif parts[0]<0 and total>0:
        finding='利润减少了，购建后现金却增加。兑现差额与购建支出的合计影响弥补了利润下滑。'
    elif total==0:
        finding='购建后现金净变化为零。先检查中间各段是否发生方向相反的变化。'
    else:
        largest=max(range(3),key=lambda i:abs(parts[i]))
        label=['合并净利润变动','利润向经营现金的兑现差额','购建付现变动'][largest]
        finding='按绝对金额，'+label+'是三段中影响最大的一项。'
    return (f'<div class="rproof"><span class="rk">跨表追踪 · {esc(before)} → {esc(now)}</span>'
            '<h3>利润变化，最终留下多少购建后的现金？</h3>'
            '<p class="cap">单位：亿元。从零开始，逐步叠加三段贡献，末行为购建后余量的同比净变动；末行不再加一次。</p>'+
            waterfall(['合并净利润变化','现金兑现差额变化','购建付现变化的影响','购建后余量变化'],parts)+
            '<p class="rcall">'+finding+'</p><p class="rsummary">现金兑现差额指经营现金净额减合并净利润。它吸收了非现金项目和经营占款等影响，不等于应收账款。购建后余量也不等于可分红金额。</p>'
            '<details><summary>来源与恒等式</summary>'+sources(ts['cash'])+sources(ts['investment'])+
            '<p>余量变动＝合并净利润变动＋（经营现金净额−合并净利润）的变动−购建长期资产付现变动。仅在两个问题使用同一笔合并经营现金时计算。</p></details></div>')


def revenue_exhibit(proof, *, compact=False, historical=False):
    if not proof:
        return ''
    if proof['status'] != 'EXACT':
        return '<p>营业收入分项缺少两期可比证据或未逐元闭合，省略收入变动桥。</p>'
    *rows, total = proof['rows']
    for field in ('current', 'prior'):
        if sum(rational(r[field]) for r in rows) != rational(total[field]):
            raise ValueError('BANK_LEVEL_DRIFT')
    for r in rows+[total]:
        if rational(r['current']) - rational(r['prior']) != rational(r['change']):
            raise ValueError('BANK_CHANGE_DRIFT')
    effects = [rational(r['change']) for r in rows]
    net = rational(total['change'])
    ex = net - effects[0]
    text = ('剔除净利息增量后，收入变动方向相反。' if net*ex < 0 else
            '净利息与其他项目须分开检验，不能由营收推断息差。')
    driver = max(rows,key=lambda r:abs(rational(r["change"])))
    rest = net - rational(driver["change"])
    watch = (f"固定{esc(driver['label'])}后，营业收入同比变动 {amount(rest)} 亿元。"
             + ("方向反转。" if net*rest<0 else "单项固定不构成方向反转。")
             + "下期分别对照净利息与非息收入，检验最大贡献是否换向或被其他项赶超。")
    offset = '' if compact and driver is rows[0] else f'固定净利息收入，其余分项合计变动 {amount(ex)} 亿元。'
    if historical:
        watch = "下期若净利息继续增加而营收转降，核查投资处置、估值和手续费能否解释缺口。"
    evidence = ''.join(f"<p>{esc(r['label'])}　上期 {esc(r['prior'])}（p.{r['pages'][1]}） → 本期 {esc(r['current'])}（p.{r['pages'][0]}）</p>" for r in rows+[total])
    return ('<section class="rproof"><h3>净利息能解释营业收入的变化吗？</h3>'
            f"<p>营业收入从 {amount(rational(total['prior']))} 变为 {amount(rational(total['current']))} 亿元。{text}</p>"
            '<p class="cap">合并口径 · 同比变动额（亿元） · 从零累计</p>'+
            waterfall([r['label'] for r in rows]+['营业收入变动'], effects)+
            f'<p class="rcall">{offset}{watch}</p>'
            '<details><summary>披露原值（元）与推导</summary>'+evidence+
            '<p>两期分项各自加总至营业收入。各行贡献为本期减上期。净利息收入已扣利息支出。</p></details></section>')


def folio(tests, name, now, before, revenue=None):
    cells=[exhibit(t,now,before) for t in tests]
    if not any(cells):return ''
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>'+esc(name)+' · 证据图册</title><style>'+STYLE+
            'body{max-width:890px;margin:2em auto;background:#f7f7f1;padding:0 1em}h1{color:#19333c}section{margin:2em 0}@media(prefers-color-scheme:dark){body{background:#0f1a1d;color:#e4ebe9}h1{color:inherit}}</style>'
            '<h1>'+esc(name)+' · 两期变动的证据图册</h1><p>'+esc(now)+' 对 '+esc(before)+'。分析底稿，不代替完整研究或授予正式出版资格。</p>'+
            ''.join('<section><h2>'+esc(t['question'])+'</h2>'+c+'</section>' for t,c in zip(tests,cells) if c)+
            revenue_exhibit(revenue)+chain_exhibit(tests,now,before)+'</html>')

