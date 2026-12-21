"""Post-run checks. Never put this directory on the authoring import path."""
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import pymupdf

HERE = Path(__file__).resolve().parent
FILES = ('source-ledger.json', 'disclosures.json', 'research-brief.json',
         'publication.json', 'editorial-manifest.json', 'report.html', 'acceptance.json')


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def cases():
    for name in ('freeze', 'reserve', 'interim', 'transfer', 'additional'):
        batch = read(HERE / (name + '.json'))
        yield from batch.get('cases', [batch])


def center(rect):
    x0, y0, x1, y1 = rect
    return pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)


def receipt(root):
    sha = digest(root / 'filing.pdf')
    folder, = (root / 'work/out').glob('*/*')
    hashes = {k: digest(folder / k) for k in FILES if (folder / k).is_file()}
    result = dict(sha256=sha, hashes=hashes)
    if 'acceptance.json' not in hashes:
        errors = re.findall(r'^\w*Error: .+', (root / 'log').read_text(), re.M)
        return dict(result, outcome='BLOCKED', error=errors[-1] if errors else 'NO_RECEIPT')
    a = read(folder / 'acceptance.json')
    require(a['status'] == 'OFFLINE_DELIVERED' and a['html_sha256'] == hashes['report.html']
            and a['pdf_sha256'] == sha and len(hashes) == len(FILES), 'INCOMPLETE')
    story = read(folder / 'publication.json')
    return dict(result, outcome=a['research'], figures=a.get('visible_analytical_figures'),
                headline=story.get('cover', {}).get('title'), disclosures=a.get('disclosures', {}).get('kinds'))


def examine(root):
    r = receipt(root)
    require(r['outcome'] in {'SUPPORTED', 'NARROW'}, 'NOT_DELIVERED')
    expected, = [c for c in cases() if c['sha256'] == r['sha256']]
    code = expected['code']
    d = root / 'work/out' / code / expected['period']
    a = read(d / 'acceptance.json')
    l = read(d / 'source-ledger.json')
    p = read(d / 'publication.json')
    require(l['source']['original_bytes_sha256'] == r['sha256'] == p['sha256'], 'PDF_SHA')
    require({(b['engine'], b['width']) for b in a['viewports'] if not b['issues']}
            == {('chromium', 1440), ('chromium', 768), ('chromium', 390), ('webkit', 375)}, 'BROWSER')
    html = (d / 'report.html').read_text()
    require('<details id="chain" open>' in html and '<figure id="effects">' in html
            and html.count('<figure class="panel"') == len(p['panels']) == r['figures'] - 2
            and all((d / ('panel-%d.png' % i)).is_file() for i in range(len(p['panels']))), 'FIGURES')
    anchors = {
        '600004': ('4059603065.04', '1742475354.79', '1735597434.27'),
        '603027': ('2571900544.38', '443009031.58', '338290747.63'),
        '600012': ('3226579693.76', '1721737923.35', '1529480546.92'),
        '002557': ('6573688586.48', '70447310.36', '1038904494.15'),
    }
    keys = ['rev', 'cfo', 'cfo_prior']
    targets = anchors.get(code) or [expected[k] for k in keys]
    facts = l['facts']
    values = {k: D(f['yuan']) for k, f in facts.items()}
    scenario = {'600004': (120, '528976763.59'), '603027': (158, '201076128.72'),
                '603345': (205, '556117511.70')}
    if code in scenario or code == '600315':
        keys.extend(['operating_ap_change', 'operating_ap_change_prior'])
    if code == '600315':
        keys.extend(['operating_ar_change', 'operating_ar_change_prior'])
    with pymupdf.open(root / 'filing.pdf') as doc:
        require(len(doc) == expected['pages'], 'PAGES')
        for k in keys:
            fact = facts[k]
            page = doc[fact['page'] - 1]
            cell, = fact['source_cells']
            box = pymupdf.Rect(cell['bbox'])
            chars = (ch for block in page.get_text('rawdict', flags=0)['blocks']
                     for line in block.get('lines', []) for span in line['spans']
                     for ch in span['chars'])
            text = ''.join(ch['c'] for ch in chars if center(ch['bbox']) in box)
            text = re.sub(r'[,\s]', '', text)
            require(fact['scope'] == 'consolidated' and fact['unit'] == '元'
                    and D(text) == values[k], 'PDF_CELL ' + k)
    require([values[k] for k in keys[:3]] == list(map(D, targets)), 'FROZEN_AMOUNTS')
    delta = values['cfo'] - values['cfo_prior']
    result = dict(code=code, cash_change=str(delta), outcome=r['outcome'])
    if code in scenario:
        page, effect = scenario[code]
        ap = values['operating_ap_change'] - values['operating_ap_change_prior']
        test = p['cover']['test']
        require(ap == D(effect) and facts['operating_ap_change']['page'] == page
                and delta * (delta - ap) < 0 and test['metric'] == 'cfo'
                and D(test['without']) == delta - ap and D(test['effect']) == ap
                and test['operator'] == 'SAME_SIGN_OR_ZERO', 'AP_REVERSAL')
        result.update(payables=str(ap), without=str(delta-ap))
    if code == '600315':
        require(not any(q['kind'] == 'reclass' for q in p['panels']), 'UNSUPPORTED_RECLASS')
        for k in ('operating_ar_change', 'operating_ap_change'):
            require(values[k] < values[k + '_prior'] and facts[k]['page'] == 125, 'WORKING')
            result[k] = str(values[k] - values[k + '_prior'])
    if code == '002557':
        sales, = [q for q in p['panels'] if q['kind'] == 'sales']
        require(sales['rows'] == [['经销和其他渠道', '4570492829.00', '5668966756.34'],
                                  ['直营', '2003195757.48', '1462397323.03']], 'CHANNEL_ROWS')
        require(values['rev'] - values['rev_prior'] == D('-1098473927.34') + D('540798434.45'),
                'CHANNEL_NET')
        require(delta - values['cash_capex'] + values['cash_capex_prior'] == D('-906295981.23'),
                'SURPLUS')
        if 'test' not in p['cover']:
            require(p['lead']['target'] == 'surplus' and D(a['calculations']['d_surplus']) == D('-906295981.23'),
                    'CASH_LEAD')
            result['coverage'] = 'NARROW_MISSING_CHANNEL_PREDICATE'
            return result
    if code in ('002557', '600012'):
        effect = D('-1098473927.34' if code == '002557' else '-533015042.75')
        t = p['cover']['test']
        require(t['metric'] == 'rev' and D(t['effect']) == effect
                and D(t['without']) == values['rev'] - values['rev_prior'] - effect > 0, 'SALES')
    return result


if __name__ == '__main__':
    left, right = map(Path, sys.argv[1:])
    require(left.resolve() != right.resolve() and receipt(left) == receipt(right), 'DRIFT')
    result = examine(left)
    require(result == examine(right), 'DIFFERENT_CONCLUSION')
    print(json.dumps(result, ensure_ascii=False))
