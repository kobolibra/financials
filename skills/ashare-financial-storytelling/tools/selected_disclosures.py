"""Author-selected operational/summary disclosures independent of industry adapters.

The author points to original table/header/row coordinates, never values. This
supports missing-but-material company-specific KPIs without turning physical
counts, rates, or partial-period summaries into money-ledger facts.
"""
from decimal import Decimal as D
import re
from fin_intake import squash
from table_evidence import ruled
from statement_extract import header_unit
from author_evidence import number


def check(ok, label):
    if not ok:
        raise ValueError('DISCLOSURE_' + label)


def disclosure_grids(page):
    """Index only grids that can express the mandatory two distinct values.

    A parser version may also surface a physically unrelated two-column
    continuation fragment. It cannot satisfy a disclosure map (one label and
    two independent value columns). Such grids do not occupy an index in
    this mapping lane; all usable physical rows and their boxes are retained.
    """
    def eligible(row):
        boxes = [box for box in row["boxes"] if box and box[0] < box[2]]
        return len(boxes) >= 3 and all(a[2] <= b[0] for a, b in zip(boxes, boxes[1:]))

    return [(prefix, rows) for prefix, rows in ruled(page) if any(eligible(row) for row in rows)]


def read(doc, spec, issuer):
    check(set(spec) in ({'basis','id','title','kind','rows'},{'basis','id','title','kind','rows','identities'}) and
          spec['kind'] in {'cumulative_growth','partial_money','stock_money'} and
          re.fullmatch('[a-z_]+',spec['id']) and spec['rows'], 'SHAPE')
    year=issuer['fiscal_period'][:4]
    months={'Q1':3,'H1':6,'9M':9,'FY':12}[issuer['fiscal_period'][4:]]
    cache={}
    def ref(loc):
        p,g,r=loc
        check(all(type(i) is int for i in loc) and 1<=p<=len(doc) and g>=0 and r>=0,'REF')
        if p not in cache:cache[p]=disclosure_grids(doc[p-1])
        pre,rows=cache[p][g]
        check(r<len(rows),'ROW')
        return pre, rows[r], rows
    out=[];ids=set()
    for s in spec['rows']:
        check(set(s)=={'id','label','header','row','source_label','columns','unit','context','anchor'} and re.fullmatch('[a-z_]+',s['id']) and s['id'] not in ids,'ROW_SHAPE');ids.add(s['id'])
        pre,h,hr=ref(s['header']);_,r,rr=ref(s['row']);hp,hg,hi=s['header'];p,g,ri=s['row'];cols=s['columns']
        check(len(cols)==2 and len(set(cols))==2 and min(cols)>=1 and max(cols)<len(h['text'])==len(r['text']),'COLUMN')
        check(r['text'][0]==s['source_label'] and r['text'][0] and all(h['boxes'][i] and r['boxes'][i] and max(abs(h['boxes'][i][j]-r['boxes'][i][j]) for j in (0,2))<=2 for i in [0,*cols]),'COORDINATES')
        check((p==hp and g==hg and ri>hi) or (hp<p<=hp+3 and g==0),'CONTINUATION')
        if p>hp:
            report={'Q1':'第一季度','H1':'半年度','9M':'第三季度','FY':'年度'}[issuer['fiscal_period'][4:]]
            running=issuer['name']+year+'年'+report+'报告'
            for continued_page in range(hp+1,p+1):
                prefix,first,_=ref([continued_page,0,0])
                check(squash(prefix)==running and len(first['text'])==len(h['text']) and
                      all(a and b and max(abs(a[j]-b[j]) for j in (0,2))<=2 for a,b in zip(h['boxes'],first['boxes'])),'CONTINUATION_HEADER')
        check(s['context'] and all(1<=q<=len(doc) and squash(text) in squash(doc[q-1].get_text()) and len(squash(text))>=8 for q,text in s['context']), 'CONTEXT')
        context=''.join(squash(text) for _,text in s['context'])
        anchor=r
        if s['anchor'] is not None:
            a,ar,idx=s['anchor'];_,anchor,_=ref([a,ar,idx]);check((a,ar)==(p,g) and idx<ri and anchor['text'][0] and all(rr[j]['text'][0] and not re.match(r'^[0-9]+[、.]',rr[j]['text'][0]) for j in range(idx+1,ri+1)),'ANCHOR')
        a,b=[h['text'][i] for i in cols];x,y=[number(r['text'][i]) for i in cols]
        kind=spec['kind'];unit=s['unit']
        if kind=='cumulative_growth':
            check(year in a and f'1-{months}月' in a and '累计' in a and '同期' in b and ('累计' in b or '增长' in b),'FLOW_PERIOD')
            declared=re.findall(r'[（(]([^）)]+)[）)]',anchor['text'][0])
            check(unit in declared and '%' in b and '百分点' in context and '百分比' in context,'UNIT')
            level=f'{x:,f}' + ('%' if unit=='%' else '')
            change=f'{y:+f}'
            check(x>=0 and (unit!='%' or x<=100),'RATE_DOMAIN')
            visible=[s['label'],level,change];quote=f"{s['label']}为{level}，同比{change}{'个百分点' if unit=='%' else '%'}。"
        else:
            match=re.search(r'单位[：:](?:人民币)?(百万元|千元|万元|元)(?:币种[：:]人民币)?(?:审计类型[：:]未经审计)?$',pre)
            check(match and match[1]==unit and header_unit('单位：'+unit),'MONEY_UNIT')
            factor=header_unit('单位：'+unit)/10**8;x*=factor;y*=factor
            if kind=='partial_money':
                check(('本期' in a or a=='本报告期') and '年初至报告期末' in b and '本报告期' in context and '期间' in context,'PARTIAL_PERIOD')
                visible=[s['label'],f'{x:,.2f}',f'{y:,.2f}'];quote=f"{s['label']}本季度{x:,.2f}亿元，累计{y:,.2f}亿元。"
            else:
                from research_capabilities import periods
                def printed(date):
                    yy,mm,dd=map(int,date.split('-'));return f'{yy}年{mm}月{dd}日'
                dates=periods(issuer)
                check(a==printed(dates['stock_current']) and b==printed(dates['stock_prior']) and '合并资产负债表' in context,'STOCK_PERIOD')
                visible=[s['label'],f'{y:,.2f}',f'{x:,.2f}',f'{x-y:+,.2f}'];quote=f"{s['label']}由{y:,.2f}亿元变为{x:,.2f}亿元，较年初变动{x-y:+,.2f}亿元。"
        out.append(dict(id=s['id'],page=p,headers=h,row=r,anchor=anchor,selected=cols,raw_values=[r['text'][i] for i in cols],values=[str(x),str(y)],visible=visible,quote=quote))
    # An explicit accounting reconciliation across same-unit amounts is
    # replayed for both independently observed periods, not inferred from one.
    identities=spec.get('identities',[])
    check(not identities or spec['kind'] in {'partial_money','stock_money'},'IDENTITY_UNIT')
    indexed={x['id']:x['values'] for x in out}
    for ident in identities:
        check(len(ident)>=2 and len({k for k,_ in ident})==len(ident) and all(k in indexed and type(v) is int and v in (-1,1) for k,v in ident),'IDENTITY_MEMBERS')
        check(all(sum(D(indexed[k][i])*v for k,v in ident)==0 for i in (0,1)),'IDENTITY_DRIFT')
    return dict(basis='disclosure',id=spec['id'],title=spec['title'],kind=spec['kind'],rows=out,identities=identities)


def render(table, panels, quotes):
    kind=table['kind'];rows=table['rows'];units={x['visible'][1].endswith('%') for x in rows}
    if kind=='cumulative_growth':
        check(len(units)==1,'MIXED_GROWTH')
        labels=['项目','本期累计','同比（百分点）' if True in units else '同比（%）'];axis=[2]
    elif kind=='partial_money':labels=['项目','单季度','年初以来'];axis=[]
    else:labels=['项目','上年末','期末','变化'];axis=[3]
    p=dict(title=table['title'],labels=labels,rows=[x['visible'] for x in rows],pages=sorted({x['page'] for x in rows}),axis=axis,disclosure=True)
    check(table['title'] not in panels,'DUPLICATE_PANEL');panels[table['title']]=p
    for row in rows:
        key=row['id'];check(key not in quotes,'DUPLICATE_QUOTE');quotes[key]=row['quote']
