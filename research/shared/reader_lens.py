"""Optional opening exhibit: author chooses the question and disclosed rows, never the numbers."""
from decimal import Decimal
from html import escape as h
from re import fullmatch

CSS = """
.opening .metrics strong{white-space:nowrap;font-size:clamp(22px,2.1vw,32px);letter-spacing:-.025em}.opening .metrics>div{min-width:0}
@media(max-width:620px){.opening .metrics strong{font-size:clamp(17px,4.9vw,24px)}}
.primary-evidence{border-block:1px solid #c2d2cf;margin:18px 0 10px;padding:18px 0 12px}.primary-evidence>h3{margin:0 0 10px;font-size:16px;color:#174e54}
.primary-set{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:12px 24px}.primary-set table{table-layout:fixed;font-variant-numeric:tabular-nums}
.primary-set caption{text-align:left;color:#4c6167;font-size:12px}.primary-set :is(th,td){text-align:right;padding:8px 4px;font-size:14px}.primary-set :is(th,td):first-child{text-align:left;width:40%}.primary-set th{font-weight:500}.primary-set td:nth-last-child(2){font-weight:700}
.primary-reference{font:600 13px/1.6 system-ui;color:#5e6b73;margin:18px 0 0}
@media(max-width:600px){.primary-set :is(th,td){font-size:12px}.primary-set :is(th,td):first-child{width:38%}}
.reader-lens{margin:38px 0 45px;padding:24px 0 18px;border-top:2px solid #273d48;border-bottom:1px solid #d2dce0}
.reader-lens header{display:block;padding:0;border:0;color:#355469;font:700 11px/1.6 system-ui;letter-spacing:.12em}
.reader-lens h2{margin:.3em 0 .15em;font-size:clamp(23px,3.3vw,34px)}
.reader-lens .basis,.reader-lens .lens-note{font-size:13px;line-height:1.6;color:#475861}
.reader-lens .lens-grid{display:grid;grid-template-columns:minmax(9em,1.4fr) minmax(9em,1.1fr) minmax(6em,1fr) minmax(4em,.55fr);align-items:center;column-gap:12px;padding:8px 0;border-bottom:1px solid #e6ecee}
.reader-lens .lens-name{font-size:15px;line-height:1.45}.lens-grid small{font-size:13px;font-variant-numeric:tabular-nums;color:#475861}.lens-grid strong{text-align:right;font-variant-numeric:tabular-nums;font-size:17px}
.lens-plot{position:relative;display:block;height:17px;background:linear-gradient(90deg,transparent 49.7%,#829099 49.7%,#829099 50.3%,transparent 50.3%)}
.lens-plot i{position:absolute;top:5px;display:block;height:7px;background:#286776}.lens-plot i.neg{background:#956342}
.reader-lens .lens-note{margin:12px 0 0}.reader-lens a{text-decoration:underline;text-underline-offset:3px}
@media(max-width:620px){.reader-lens .lens-grid{grid-template-columns:minmax(0,1fr) minmax(4.5em,.44fr) minmax(3.5em,.26fr);gap:2px 10px}
.lens-grid .lens-name{grid-column:1;grid-row:1}.lens-grid small{grid-column:1;grid-row:2;font-size:12px}.lens-grid .lens-plot{grid-column:2;grid-row:1/3}.lens-grid strong{grid-column:3;grid-row:1/3;font-size:15px}}
"""

def values(ledger, spec):
    if not isinstance(spec, dict) or set(spec) != {"headline", "boundary", "keys"}:
        raise ValueError("LENS_SPEC")
    keys = spec["keys"]
    if not isinstance(keys, list) or not 2 <= len(keys) <= 5 or len(set(keys)) != len(keys):
        raise ValueError("LENS_ROWS")
    if not all(isinstance(spec[k], str) and spec[k].strip() for k in ("headline", "boundary")):
        raise ValueError("LENS_COPY")
    period = ledger["issuer"]["fiscal_period"]
    if not fullmatch(r"\d{4}(Q1|H1|9M|FY)", period): raise ValueError("LENS_PERIOD")
    prior = str(int(period[:4])-1) + period[4:]
    rows=[]
    for key in keys:
        pair = [ledger["facts"].get(key+s,{}) for s in ("", "_prior")]
        if any(f.get("classification") != "DISCLOSED" or f.get("scope") != "consolidated"
               or f.get("unit") != "元" or f.get("type") != "flow" or f.get("period") != expected
               or not f.get("source_cells") or type(f.get("page")) is not int
               for f,expected in zip(pair, (period,prior))):
            raise ValueError("LENS_NOT_COMPARABLE " + key)
        now, old = [Decimal(f["yuan"])/Decimal(10**8) for f in pair]
        rows.append((key, pair[0]["label"], old, now, sorted({f["page"] for f in pair})))
    return rows

def format_amount(value, signed=False):
    if value and abs(value) < Decimal(".005"):
        return ("−" if value < 0 else "+" if signed else "")+"<0.01"
    return f"{value:{'+' if signed and value else ''},.2f}".replace("-","−")

def compact_metric(text):
    import re
    match = re.fullmatch(r"([+-]?[0-9,]+\.[0-9]+)\s*(亿元)",text)
    if not match:
        return text
    n=Decimal(match[1].replace(",",""))
    if n and abs(n)<Decimal(".005"):
        return text
    return ("+" if match[1].startswith("+") else "")+f"{n:,.2f}"+match[2]

def primary_evidence(fig, spec, url):
    """Render only replayed source cells, fail if author-named table/column no longer exists."""
    field = {"author":"author_panels","operating":"operating_tables"}[spec["source"]]
    grids = [g for g in fig.get(field,[]) if spec["match"] in g["title"]]
    if not grids:
        raise ValueError("PRIMARY_SOURCE_TABLE_NOT_FOUND")
    out = []
    for g in grids:
        cols=spec["columns"]
        if cols[0] != g["labels"][0] or not set(cols)<=set(g["labels"]) or not g.get("pages"):
            raise ValueError("PRIMARY_SOURCE_COLUMNS_OR_PAGES")
        ix=[g["labels"].index(c) for c in cols]
        names = "".join('<th scope="col">'+h(c)+'</th>' for c in cols)
        rows = "".join('<tr><th scope="row">'+h(r[ix[0]])+'</th>'+"".join('<td>'+h(r[j])+'</td>' for j in ix[1:])+'</tr>' for r in g['rows'])
        pp = "、".join('<a href="'+h(url,quote=True)+'#page='+str(pg)+'">p.'+str(pg)+'</a>' if url else 'p.'+str(pg) for pg in g["pages"])
        out.append('<table><caption>'+h(g["title"].split(" · ")[0])+'　'+pp+'</caption><thead><tr>'+names+'</tr></thead><tbody>'+rows+'</tbody></table>')
    return '<section class="primary-evidence"><h3>'+h(spec["label"])+'</h3><div class="primary-set">'+''.join(out)+'</div></section><h3 class="primary-reference">补充视图｜'+h(spec["reference"])+'</h3>'

def render(ledger, spec):
    rows = values(ledger,spec)
    maxabs=max((abs(now-old) for _,_,old,now,_ in rows),default=0) or 1
    period=ledger["issuer"]["fiscal_period"]
    suffix={"Q1":"一季度","H1":"上半年","9M":"前三季度","FY":"全年"}[period[4:]]
    body=[]
    pages=set()
    for key,label,old,now,pp in rows:
        pages.update(pp)
        delta=now-old
        pct=abs(delta)*50/maxabs
        bar=f'<i class="{"neg" if delta<0 else "pos"}" style="{"right" if delta<0 else "left"}:50%;width:{pct:.4f}%"></i>'
        body.append(f'<div class="lens-grid" data-key="{h(key,quote=True)}"><span class="lens-name">{h(label)}</span><small>{h(format_amount(old))} → {h(format_amount(now))}</small><span class="lens-plot" aria-hidden="true">{bar}</span><strong>{h(format_amount(delta, True))}</strong></div>')
    url=ledger["source"].get("official_announcement")
    pp="、".join(f'<a href="{h(url,quote=True)}#page={p}">p.{p}</a>' if url else f'p.{p}' for p in sorted(pages))
    return ('<section class="reader-lens" id="reader-lens" aria-labelledby="lens-title"><header>本期主线 / 同比金额</header>'
            f'<h2 id="lens-title">{h(spec["headline"])}</h2><p class="basis">合并口径 · 人民币亿元　｜　{int(period[:4])-1}年{suffix} → {period[:4]}年{suffix}　｜　右列为同比变动，同一幅度标尺。</p>'
            +''.join(body)+f'<p class="lens-note">{h(spec["boundary"])}　来源：{pp}。</p></section>')
