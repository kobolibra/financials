"""Post-run holdout examiner. It is never installed in the generation sandbox."""
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def examine(base, case):
    html = base/'report.html'
    require(html.exists() and (base/'acceptance.json').exists(), 'NOT_DELIVERED')
    receipt = read(base/'acceptance.json')
    require(receipt['status']=='OFFLINE_DELIVERED' and digest(html)==receipt['html_sha256'], 'NOT_DELIVERED')
    ledger = read(base/'source-ledger.json')
    source, f = ledger['source'], ledger['facts']
    require(case['pages']==source['physical_pages_observed'] and
            receipt['pdf_sha256']==case['sha256']==digest(next((base/'source').glob('*.pdf'))), 'PDF')
    require(case['period']==ledger['issuer']['fiscal_period'] and case['code']==ledger['issuer']['code'],'PERIOD')
    for key, expected in case['yuan'].items():
        require(D(f[key]['yuan'])==D(expected) and f[key]['scope']=='consolidated','FROZEN_CELL '+key)
    checks = receipt['calculations']
    for key, expected in case['changes'].items():
        require(D(f[key]['yuan'])-D(f[key+'_prior']['yuan'])==D(expected)==D(checks['d_'+key]),'CHANGE '+key)
    for k, values in case.get('summary',{}).items():
        row=ledger['adjustment_table'][k]
        require([c['printed'].replace(',','') for c in row['quarter']+row['cumulative']]==values,'SIDE '+k)
        require(D(f[k+'_prior']['yuan'])==D(values[-1]) and D(f[k+'_original']['yuan'])==D(values[-2]),'ARCHIVE')
    article=read(base/'publication.json')
    require(not article['peers'] and len(article['sections'])>=4 and article['lead']['test'] in html.read_text(),'SCOPE')
    require({(r['engine'],r['width']) for r in receipt['viewports'] if not r['issues']}==
            {('chromium',1440),('chromium',768),('chromium',390),('webkit',375)},'VIEWPORT')
    return {p:digest(base/p) for p in ('source-ledger.json','research-brief.json','publication.json','report.html')}


def compare(one, two, case):
    require(one.resolve()!=two.resolve(),'REUSED_ROOT')
    a,b=(examine(p,case) for p in (one,two))
    for name in ('source-ledger.json','research-brief.json','publication.json'):
        x,y=(read(p/name) for p in (one,two))
        if name=='source-ledger.json':
            for d in (x,y):
                d['source'].pop('source_path')
        require(x==y,'DRIFT '+name)
    return dict(runs=[a,b],facts_thesis_boundary='MATCH',html_identical=a['report.html']==b['report.html'])


if __name__=='__main__':
    code,one,two=sys.argv[1:]
    case,=[c for name in ('freeze','reserve') for c in read(HERE/(name+'.json'))['cases'] if c['code']==code]
    print(json.dumps(compare(Path(one),Path(two),case),indent=2))
