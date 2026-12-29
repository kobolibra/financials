"""Compile the full reading index and inline the small inspection tool for offline use."""
import argparse
from collections import Counter
from html import escape
import json
from pathlib import Path
import re
from string import Template

from evidence import compile_row
from evidence_spread import STYLE as SPREAD_STYLE, exhibit, chain_exhibit

ROOT = Path(__file__).resolve().parent
PERIODS = {'Q1': '一季度', 'H1': '上半年', '9M': '前三季度', 'FY': '全年'}
PUBLISHED = ROOT.parent / 'public' / 'catalog.json'


def published_routes(path=PUBLISHED):
    """Issuer routes of the catalog already released; a rebuild may add routes, never drop or move one."""
    if not path.is_file():
        raise ValueError('PUBLISHED_CATALOG_MISSING')
    data = json.loads(path.read_text())
    if not data.get('issuers') or len(data['issuers']) != data.get('published_issuer_count'):
        raise ValueError('PUBLISHED_CATALOG_EMPTY_OR_INCOMPLETE')
    return {(r['code'], r['href']) for r in data['issuers'] + data.get('period_reports', [])}


def period_label(period):
    return period[:4] + '年' + PERIODS[period[4:]]


def entry(row, update):
    e = escape
    period = row['period']
    label = row['signal_label'].replace(period, '').replace(period_label(period), '').strip()
    signal = f'<small class="signal">{e(label)}　<strong>{e(row["signal"])}</strong></small>' if label and row['signal'].strip() else ''
    words = [row[k] for k in ('name', 'code', 'industry', 'sub', 'story', 'deck', 'signal_label')]
    words.extend([period, period_label(period), row['code'] + '.' + row['exchange']])
    if period.endswith('9M'):
        words.extend([period[:4] + 'Q3', '三季报'])
    words.append({'H1': '半年报 中报', 'FY': '年报', 'Q1': '一季报', '9M': '三季度累计'}[period[4:]])
    words.extend(row['topics'])
    link = 'update-card' if update else 'company'
    return f'''<article data-sector="{e(row['industry'])}" data-code="{row['code']}" data-period="{period}" data-search="{e(' '.join(words))}">
<a class="{link}" href="{e(row['href'])}" data-industry="{e(row['industry'])}">
<div class="issuer"><b>{e(row['name'])}</b><small>{row['code']}.{e(row['exchange'])}　{e(row['industry'])}</small></div>
<div class="story"><small>{period_label(period)} · {e(row['sub'])}</small><h3>{e(row['story'])}</h3>{signal}</div>
<span class="arrow" aria-hidden="true">↗</span></a>
<button type="button" class="inspect" data-route="{e(row['href'])}" aria-label="拆解{e(row['name'])}{period_label(period)}">图解</button></article>'''


def build(catalog, analyse=compile_row, released=None):
    issuers = catalog['issuers']
    count = len(issuers)
    codes = {c['code']: c for c in issuers}
    released = published_routes() if released is None else released
    if (not released or count != len(codes) or not released <= {(c['code'], c['href']) for c in issuers + catalog.get('period_reports', [])}
            or catalog['published_issuer_count'] != count
            or catalog.get('unified_directory') is not True):
        raise ValueError('Issuer list drift')
    sectors = Counter(r['industry'] for r in issuers)
    rows, data, unique, charts = [], {}, set(), []
    for raw in issuers + catalog.get('period_reports', []):
        row = {'period': catalog['edition'], **raw}
        code, period, href = (row[k] for k in ('code', 'period', 'href'))
        if (not re.fullmatch('[0-9]{6}', code) or not re.fullmatch('20[0-9]{2}(Q1|H1|9M|FY)', period)
                or not re.fullmatch('/[a-zA-Z0-9_/-]+[.]html', href) or href.startswith('//')
                or href in data or (code, period) in unique):
            raise ValueError('Invalid or duplicate catalog entry ' + href)
        update = len(rows) >= count
        if update and (row.get('parent_href') != codes[code]['href']
                       or any(row[k] != codes[code][k] for k in ('name', 'industry', 'exchange'))):
            raise ValueError('Invalid period parent ' + href)
        unique.add((code, period))
        tests = analyse(row)
        row['topics'] = [t['question'] + ' ' + ' '.join(t['labels']) for t in tests]
        rows.append((row, update))
        data[href] = dict(name=row['name'], code=code, sector=row['industry'], period=period_label(period),
                          prior=period_label(str(int(period[:4])-1) + period[4:]),
                          story=row['story'], deck=row['deck'], note=row['note'], tests=tests)
        rec = data[href]
        for t in tests:
            fragment = exhibit(t, rec['period'], rec['prior'])
            if fragment:
                charts.append(f'<template data-report="{escape(href)}" data-lens="{escape(t["id"])}">{fragment}</template>')
        chain = chain_exhibit(tests, rec['period'], rec['prior'])
        if chain:
            charts.append(f'<template data-report="{escape(href)}" data-lens="cash-chain">{chain}</template>')
    filters = ''.join(f'<button class="filter" type="button" data-filter="{escape(s)}" aria-pressed="false">{escape(s)}</button>'
                      for s in sectors)
    options = ''.join(f'<option value="{p}">{period_label(p)}</option>'
                      for p in sorted({p for _, p in unique}, key=lambda p: (p[:4], list(PERIODS).index(p[4:])), reverse=True))
    order = sorted(rows, key=lambda r: (list(codes).index(r[0]['code']), -int(r[0]['period'][:4]),
                                         -list(PERIODS).index(r[0]['period'][4:])))
    groups = []
    for code in codes:
        reports = [entry(*r) for r in order if r[0]['code'] == code]
        groups.append(f'<div class="series" data-issuer="{code}">' + ''.join(reports) + '</div>')
    select = ''.join(f'<option value="{r["href"]}">{escape(r["name"])} · {period_label(r["period"])}</option>' for r, _ in order)
    main = catalog.get('featured_report', issuers[0]['href'])
    lead = data[main]
    return Template((ROOT / 'portal.html').read_text()).substitute(
        css=(ROOT / 'portal.css').read_text() + SPREAD_STYLE + (ROOT / 'theme.css').read_text(), exhibits=''.join(charts), js=(ROOT / 'portal.js').read_text() + (ROOT / 'report_reader.js').read_text(),
        count=count, reports=len(rows), sectors=len(sectors), options=options, filters=filters, select=select,
        feature=main, headline=escape(lead['story']), deck=escape(lead['deck']), name=escape(lead['name']),
        cards='\n'.join(groups),
        data=json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'unified_site')
    out = parser.parse_args().out
    raw = (ROOT / 'research_catalog.json').read_text()
    page = build(json.loads(raw))
    out.mkdir(parents=True, exist_ok=True)
    (out / 'index.html').write_text(page)
    (out / 'catalog.json').write_text(raw)
