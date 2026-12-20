"""Holdout examiner. Run outside both code archives, after both attempts."""

from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import pymupdf

HERE = Path(__file__).resolve().parent


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def audit(root):
    pdf = root / 'filing.pdf'
    sha = digest(pdf)
    (case,) = [
        r
        for name in ('freeze', 'reserve')
        for r in read(HERE / (name + '.json'))['cases']
        if r['sha256'] == sha
    ]
    code = case['code']
    d = root / 'work/out' / code / case['period']
    need((d / 'report.html').is_file() and (d / 'acceptance.json').is_file(), 'NOT_DELIVERED')
    a = read(d / 'acceptance.json')
    l = read(d / 'source-ledger.json')
    article = read(d / 'publication.json')
    b = read(d / 'research-brief.json')['theses'][0]
    html = (d / 'report.html').read_text()
    need(
        sha == a['pdf_sha256'] == l['source']['original_bytes_sha256']
        and digest(d / 'report.html') == a['html_sha256']
        and a['status'] == 'OFFLINE_DELIVERED',
        'WRONG_BYTES',
    )
    need(
        {(r['engine'], r['width']) for r in a['viewports'] if not r['issues']}
        == {('chromium', 1440), ('chromium', 768), ('chromium', 390), ('webkit', 375)},
        'MISSING_BROWSER',
    )
    v = {k: D(f['yuan']) for k, f in l['facts'].items()}
    for k, n in case['yuan'].items():
        f = l['facts'][k]
        need(v[k] == D(n) and f['scope'] == 'consolidated' and f['unit'] == '元', 'WRONG_FACT ' + k)
    with pymupdf.open(pdf) as doc:
        need(len(doc) == case['pages'], 'PAGE_COUNT')
        for page, terms in case['anchors'].items():
            text = re.sub(r'\s+', '', doc[int(page) - 1].get_text())
            need(all(x in text for x in terms), 'PDF_ANCHOR ' + page)

    def delta(k):
        return v[k] - v[k + '_prior']

    def has(*terms):
        return all(x in html for x in terms)

    t = b['next_disclosure_test']
    observations = {r['kind'] for r in article['findings']}
    sources = l.get('segments') or (l.get('revenue_partition') or {}).get('rows', [])
    source_labels = {s['label'] for s in sources}
    if sources:
        need(sum(v[s['rev']] for s in sources) == v['rev'], 'OVERLAPPING_GROUPS')
        need(
            all(label in html.split('id="chain"')[1].split('</details>')[0] for label in source_labels),
            'SVG_CAPTION',
        )
    if code == '603866':
        need('面包及糕点' in source_labels, 'TRUNCATED_BAKERY_CAPTION')
        net = delta('rev') - delta('cogs')
        driver = delta('rev')
        need(net == D('-196450930.82') and delta('cfo') == D('-233661837.70'), 'ANNUAL_BRIDGE')
        scale = driver * (v['rev_prior'] - v['cogs_prior']) / v['rev_prior']
        full = (
            has(
                '295,213,069.67',
                '-10.95%',
                '折旧',
                '11.8911亿元',
                '不反推上期产品毛利',
                f'{scale/10**8:.4f}亿元',
                f'{(net-scale)/10**8:.4f}亿元',
            )
            and {'product', 'volume', 'gross', 'cash_quality'} <= observations
        )
        expected = ('2026Q1', '2025Q1', [['rev', 1]])
    elif code == '603697':
        net = delta('rev') - delta('cogs')
        driver = delta('rev')
        need(not ('肉制品' in source_labels and {'禽类制品', '畜类制品'} & source_labels), 'DOUBLE_COUNT')
        need(
            delta('cfo') == D('172460372.21')
            and delta('operating_ar_change') == D('126501477.24')
            and delta('inventory_release') == D('-51743180.23'),
            'CASH_EVIDENCE',
        )
        scale = driver * (v['rev_prior'] - v['cogs_prior']) / v['rev_prior']
        full = (
            has('26,868.24', '23.58%', f'{scale/10**8:.4f}亿元', f'{(net-scale)/10**8:.4f}亿元')
            and {'volume', 'gross', 'cash_quality'} <= observations
        )
        expected = ('2026Q1', '2025Q1', [['rev', 1]])
    else:
        net = delta('cfi') + delta('cfo')
        driver = delta('cfi')
        need(
            delta('cash_capex') == D('-110385701.02')
            and delta('cogs') + delta('admin') == D('342070692.80')
            and v['invest_outflow'] == v['cash_capex'] + D('7000100000'),
            'INTERIM_BRIDGE',
        )
        full = (
            has('重分类', '土地摊销', '3.4207亿元', '定期存款', '7,000,000,000.00', '不能全部解释为扩产')
            and {'investing', 'presentation', 'comparable'} <= observations
        )
        expected = ('20269M', '20259M', [['cfi', 1]])
    need(
        net == D(a['calculations']['net'])
        and driver == D(a['calculations']['line_0']) == D(t['baseline_yuan']),
        'NET_DRIVER',
    )
    need(
        t['baseline_calc'] == 'line_0'
        and t['operator'] == ('GE' if driver < 0 else 'LE')
        and t['threshold_yuan'] == '0'
        and t['falsifies_when'] in html
        and (t['period'], t['comparison'], t['metric_terms']) == expected,
        'FALSIFIER',
    )
    need(not article['peers'] and b['strongest_alternative'] in html and b['observations'], 'MISSING_RIVAL')
    keys = (
        'source-ledger.json',
        'disclosures.json',
        'research-brief.json',
        'publication.json',
        'report.html',
        'acceptance.json',
    )
    return dict(
        pdf_sha256=sha,
        files={k: digest(d / k) for k in keys},
        observed={k: str(v[k]) for k in case['yuan']},
        net=str(net),
        driver=str(driver),
        scope=a['disclosures'],
        verdict='DELIVERED' if full and a['research'] == 'SUPPORTED' else 'NARROW',
    )


def compare(one, two):
    need(one.resolve() != two.resolve(), 'SAME_ROOT')
    runs = [audit(p) for p in (one, two)]
    need(runs[0] == runs[1], 'DRIFT')
    return runs


if __name__ == '__main__':
    print(json.dumps(compare(*map(Path, sys.argv[1:])), indent=2, ensure_ascii=False))
