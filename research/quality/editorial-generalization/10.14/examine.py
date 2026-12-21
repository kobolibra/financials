"""Read the pre-registered raw PDF line and compare the two isolated outputs."""
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import pymupdf

HERE = Path(__file__).resolve().parent
FILES = ('source-ledger.json', 'research-brief.json', 'disclosures.json', 'publication.json',
         'report.html', 'editorial-manifest.json', 'acceptance.json')


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def examine(root):
    pdf = root / 'filing.pdf'
    sha = digest(pdf)
    case, = [r for name in ('freeze', 'reserve', 'annual', 'transfer', 'final')
             for r in read(HERE / (name+'.json')) if r[4] == sha]
    code, period, _, count, _, summary, note, now, old, ap, prior, _ = case
    out = root / 'work/out' / code / period
    result = dict(code=code, sha256=sha, period=period,
                  hashes={n:digest(out/n) for n in FILES if (out/n).exists()})
    if not (out/'acceptance.json').exists():
        failures = re.findall(r'^(?:\w+Error:|AUTO_IDENTITY_RESIDUAL:).*', (root/'log').read_text(), re.M)
        need(failures, 'UNFINISHED')
        return dict(result, outcome='BLOCKED', reason=failures[0])
    a = read(out/'acceptance.json')
    p = read(out/'publication.json')
    need(a['status']=='OFFLINE_DELIVERED' and a['pdf_sha256']==sha and a['html_sha256']==digest(out/'report.html')
         and len(result['hashes'])==len(FILES), 'INCOMPLETE')
    need({(b['engine'],b['width']) for b in a['viewports'] if not b['issues']} ==
         {('chromium',1440),('chromium',768),('chromium',390),('webkit',375)}, 'SCREEN')
    with pymupdf.open(pdf) as doc:
        need(len(doc)==count, 'PAGE_COUNT')
        def page(n):
            return re.sub(r'[\s,]', '', doc[n-1].get_text())
        need('经营活动产生的现金流量净额'+now+old in page(summary), 'SUMMARY_COLUMNS')
        text = page(note)
        need(ap+prior in text.split('经营性应付项目的增加',1)[1][:72], 'NOTE_COLUMNS')
    facts = read(out/'source-ledger.json')['facts']
    need([D(facts[k]['yuan']) for k in ('cfo','cfo_prior')]==[D(now),D(old)], 'CASH_AMOUNT')
    change, effect = D(now)-D(old), D(ap)-D(prior)
    result.update(outcome=a['research'], cash_change=str(change), payable_effect=str(effect),
                  fixed_payables=str(change-effect), title=p['cover']['title'],
                  figures=a['visible_analytical_figures'])
    if 'operating_ap_change' in facts:
        need([D(facts[k]['yuan']) for k in ('operating_ap_change','operating_ap_change_prior')]
             ==[D(ap),D(prior)], 'PAYABLES')
    else:
        partial = [r for q in p['panels'] if q['kind']=='partial' for r in q['rows'] if '应付' in r[0]]
        if not partial or list(map(D,partial[0][1:])) != [D(ap),D(prior)]:
            result['outcome']='INSUFFICIENT_NOTE'
    if code in ('600563','603605'):
        current, previous = ('-182223447.86','-713441057.74') if code=='600563' else ('-376080012.31','60820256.09')
        need(current+previous in text.split('经营性应收项目的减少',1)[1][:72], 'RECEIVABLES')
        effect = D(current)-D(previous)
        result['fixed_receivables']=str(change-effect)
    if code in ('600563','603605','600009'):
        t=p['cover'].get('test',{})
        need(t.get('metric')=='cfo' and D(t['effect'])==effect and D(t['without'])==change-effect
             and (change-effect)*change < 0 and t['operator']=='SAME_SIGN_OR_ZERO', 'REVERSAL')
    if code=='600660' and '169.18百万平方米' not in (out/'report.html').read_text():
        result['outcome']='REJECT_VOLUME_UNIT'
    return result


def pair(left,right):
    need(left.resolve()!=right.resolve(),'ROOT')
    r=examine(left)
    need(r==examine(right),'DRIFT')
    return r


if __name__=='__main__':
    result=pair(*map(Path,sys.argv[1:]))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    need(result['outcome']=='SUPPORTED','NOT_FULL_DELIVERY')
