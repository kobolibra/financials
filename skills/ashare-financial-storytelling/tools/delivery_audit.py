"""Second reader. No imports of delivery_research or the HTML layout engine.
Use PDF word coordinates, independent arithmetic and browser-visible numbers.
"""

from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import pymupdf

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'research/shared'))


class LayoutError(ValueError):
    pass


SPLIT_ROW_PT = 10  # the extractor joins a wrapped item's two cell rows only within 10pt (merge_split_cells)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def read(p):
    return json.loads(p.read_bytes())


def squash(t):
    return re.sub(r'\s+', '', t)


def money(text):
    return D(text.replace(',', '').replace('−', '-').replace('（', '-').replace('(', '-').rstrip('）)'))


def read_cell(page, cell):
    box = pymupdf.Rect(cell['bbox'])
    tokens = [
        w for w in page.get_text('words') if not re.fullmatch(r'_{3,}', w[4]) and box.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))
    ]
    token = squash(''.join(w[4] for w in tokens))
    need(token == squash(cell['printed']), 'PDF_CELL_DRIFT ' + token)
    return money(token)


# Standalone headings, never a prose mention. The closest statement (including a
# parent-only / joint table) must still be the requested consolidated statement.
SCOPE_LINE=re.compile(r'^(?:(?:[一二三四五六七八九十0-9]+[、.．]|[（(][一二三四五六七八九十0-9]+[）)]))*'
                      r'(?:(?:截至)?[0-9年/月日止半季度期间个末至-]{1,26}|未经审计)?'
                      r'(合并及母公司|合并及公司|合并及银行|合并|母公司|公司|本行|银行)'
                      r'(?:年初到报告期末|本报告期)?(资产负债表|利润表|现金流量表|所有者权益变动表|股东权益变动表)'
                      r'(?:[（(]续[）)]|[-－—]续)?$')


def statement_header(lines, title):
    found=None
    for i,line in enumerate(lines):
        m=SCOPE_LINE.fullmatch(squash(line))
        if m: found=(i,m[1],m[2])
    if found and found[1:] == ('合并',title):
        return found[0]
    return None


def reread(doc, ledger, keys):
    f = ledger['facts']
    values = {}
    texts = {}
    for key in sorted(keys):
        a = f[key]
        base = key.removesuffix('_prior')
        (cell,) = a['source_cells']
        page = doc[a['page'] - 1]
        if a['page'] not in texts:
            texts[a['page']] = squash(page.get_text())
        text = texts[a['page']]
        unit = D(cell.get('unit_scale', 1))
        unit_text = None
        if a['extraction'] == 'STATEMENT_EXTRACT_CANON_V1':
            group = a['measure_basis'].split(':')[0]
            title = {'is': '利润表', 'cf': '现金流量表', 'bs': '资产负债表'}[group]
            before = [line for i in range(max(0, a['page']-5), a['page']-1)
                      for line in doc[i].get_text().splitlines()]
            before.extend(page.get_textbox(pymupdf.Rect(0, 0, page.rect.width, cell['bbox'][1])).splitlines())
            start = statement_header(before,title)
            need(start is not None, 'ORIGINAL_SCOPE ' + key)
            unit_text = squash(''.join(before[start:]))
        need(
            a['scope'] == 'consolidated' and a['currency'] == 'CNY' and a['unit'] == '元',
            'SCOPE_OR_UNIT ' + key,
        )
        if unit_text is None:
            # A note may have its own scale; never borrow a different statement's declaration.
            unit_text = squash(page.get_textbox(pymupdf.Rect(0, 0, page.rect.width, cell['bbox'][1])))
        scales = {'元': 1, '千元': 1000, '万元': 10000, '百万元': 1000000}
        drawn = {D(scales[m]) for m in re.findall(
            r'(?:单位[：:]?(?:人民币)?|人民币)(百万元|万元|千元|元)', unit_text)}
        need((drawn == {unit}) if drawn else unit == 1, 'ORIGINAL_UNITS ' + key)
        need(not cell.get('sign_flipped'), 'UNSUPPORTED_PRINTED_SIGN ' + key)
        raw = read_cell(page, cell) * unit
        need(raw == D(a['yuan']), 'PDF_AMOUNT ' + key)
        values[key] = raw
        # Read the row horizontally again, independently from intake's row clustering.
        x, y, r, b = cell['bbox']
        words = sorted(
            [w for w in page.get_text('words') if abs(w[1] + w[3] - y - b) < 6], key=lambda w: w[0]
        )
        left = squash(''.join(w[4] for w in words if w[0] < x - 1))
        right = squash(''.join(w[4] for w in words if w[0] > r - 1))
        label = {
            'rev': '营业收入',
            'cogs': '营业成本',
            'income_tax': '所得税费用',
            'net_profit': '净利润',
            'operating_profit': '营业利润',
            'pretax': '利润总额',
            'parent_net': '归属于母公司',
            'sales_cash': '销售商品',
            'purchase_cash': '购买商品',
            'cfo': '经营活动产生的现金',
            'cash_capex': '购建固定资产',
            'inventory_release': '存货的',
            'operating_ar_change': '经营性应收',
            'operating_ap_change': '经营性应付',
            'liabilities': '负债合计',
            'assets': '资产总计',
        }.get(base)
        if label:
            nearby = squash(page.get_textbox(pymupdf.Rect(0, y - 22, x + 1, b + 22)))
            need(
                label in left or label in nearby or (label in text and label in a['source_row_label']),
                'PDF_ROW ' + key,
            )
        if key.endswith('_prior'):
            now = f[base]
            peer = now['source_cells'][0]
            need(
                a['page'] == now['page'] and abs(peer['bbox'][1] - y) < SPLIT_ROW_PT and peer['bbox'][0] < x,
                'PDF_COMPARATIVE_COLUMN ' + key,
            )
            if a['extraction'] == 'STATEMENT_EXTRACT_CANON_V1':
                seen = left
                if squash(peer['printed']) not in seen:
                    seen = squash(''.join(w[4] for w in page.get_text('words') if w[0] < x - 1
                                          and abs(w[1] - peer['bbox'][1]) < 1 and abs(w[3] - peer['bbox'][3]) < 1))
                need(squash(peer['printed']) in seen, 'PDF_PEER_ROW ' + key)
            from comparison_basis import require_pair

            require_pair(ledger, base, key)
        if a['extraction'] == 'STATEMENT_EXTRACT_CANON_V1' and base + '_prior' in f and key == base:
            other = f[base + '_prior']['source_cells'][0]
            if squash(other['printed']) not in right and abs(other['bbox'][1] - y) < SPLIT_ROW_PT:
                # a wrapped item can print its comparative half a line lower (narrow quarterly tables)
                right = squash(''.join(w[4] for w in page.get_text('words')
                                       if w[0] > r - 1 and abs(w[1] - other['bbox'][1]) < 1 and abs(w[3] - other['bbox'][3]) < 1))
            need(other['bbox'][0] > x and squash(other['printed']) in right, 'PDF_CURRENT_COLUMN ' + key)
    return values


def verify_summary(doc, ledger, story):
    data = ledger.get('adjustment_table', {})
    observed = []
    for k, row in data.items():
        page = doc[row['page'] - 1]
        text = squash(page.get_text())
        head = text.partition('营业收入')[0]
        need(
            re.search('本报告期.*上年同期.*年初至报告期末.*上年同期', head)
            and re.search('调整前调整后.*调整前调整后', head),
            'SUMMARY_HEADERS',
        )
        words = page.get_text('words')
        for group in ['quarter', 'cumulative']:
            cells = row[group]
            if not cells:
                continue
            nums = [read_cell(page, c) for c in cells]
            line = sorted(
                [
                    w
                    for w in words
                    if abs(w[1] - cells[0]['bbox'][1]) < 3 and re.fullmatch(r'-?[0-9,]+\.\d\d', w[4])
                ],
                key=lambda w: w[0],
            )
            off = 0 if group == 'quarter' else len(line) - 4
            need(
                len(line) in (4, 8)
                and [money(w[4]) for w in line[off : off + 3]] == nums
                and ''.join(c['printed'] for c in cells) in text.split(row['label'], 1)[1][:210],
                'SUMMARY_WRONG_SIDE',
            )
            if group == 'cumulative':
                facts = ledger['facts']
                need(
                    nums[0] == D(facts[k]['yuan']) and nums[2] == D(facts[k + '_prior']['yuan']),
                    'RESTATEMENT_MIX',
                )
                if nums[1] != nums[2]:
                    need(
                        D(facts[k + '_original']['yuan']) == nums[1]
                        and facts[k + '_prior']['disclosure_version'] == 'restated',
                        'RESTATEMENT_ARCHIVE',
                    )
            observed.append((k, group, nums, nums[0] - nums[2]))
    need(
        observed
        == [
            (r['key'], r['period'], list(map(D, r['amounts'])), D(r['change'])) for r in story['comparisons']
        ],
        'SUMMARY_PROSE_DRIFT',
    )
    return observed


def cash_row_terms(story):
    """Operating-cash operands of a reinvestment lead: printed CFO, or CFO with financial-business
    cash rows taken out (each inflow row subtracted, each outflow row added back) and nothing else."""
    if story['lead']['mode'] != 'reinvestment':
        return [['cfo', 1]]
    terms = next(t for _, t in story['lead']['rows'] if t != [['cash_capex', -1]])
    need(terms[0] == ['cfo', 1] and all(
        k.startswith('fincf_') and s == (-1 if k.endswith('_in') else 1 if k.endswith('_out') else 0)
        for k, s in terms[1:]), 'ADJUSTED_CASH_TERMS')
    return terms


def conversion_legs(v, rows, ledger):
    captions = {'net_profit':'合并净利润', 'inventory_release':'存货调节',
                'operating_ar_change':'经营性应收调节', 'operating_ap_change':'经营性应付调节'}
    keys = ['net_profit', *ledger['cash_reconciliation_keys']]
    need(len(keys) == len(set(keys)) and set(captions) <= set(keys), 'ADJUSTMENT_SET')
    need(all(sum(v[k+suffix] for k in keys)==v['cfo'+suffix] for suffix in ('','_prior')), 'ADJUSTMENT_CLOSURE')
    need(len(rows)==len(keys) and {r[1][0][0] for r in rows}==set(keys), 'ADJUSTMENT_ROWS')
    for label, terms in rows:
        k = terms[0][0]
        need(terms==[[k,1]] and label == (captions[k] if k in captions else ledger['facts'][k]['label']),
             'ADJUSTMENT_CAPTION')
    return [v[k]-v[k+'_prior'] for k in keys]


def accounting(v, story, ledger=None):
    def eq(key, expected):
        need(v[key] == expected, 'SUBTOTAL ' + key)

    # 营业总收入 of a group with a finance company also carries 利息收入 / 手续费及佣金收入 (or their net
    # lines), and 营业总成本 their expense legs; a net line replaces its gross pair.
    income = ('nii' if 'nii' in v else 'fin_interest_income', 'fee_net' if 'fee_net' in v else 'fee_income', 'earned_premium')
    costs = tuple(k for k in ('fin_interest_expense', 'fee_expense', 'surrender', 'claims_net', 'reserve_net',
                              'policy_dividend', 'reinsurance_cost')
                  if not (k == 'fin_interest_expense' and 'nii' in v or k == 'fee_expense' and 'fee_net' in v))
    eq(
        'operating_profit',
        v['rev']
        + sum(v[k] for k in income if k in v)
        - sum(v[k] for k in costs if k in v)
        - sum(v[k] for k in ('cogs', 'selling', 'admin', 'rd_expense', 'tax_surcharge', 'finance') if k in v)
        + sum(
            v[k]
            for k in (
                'other_income',
                'investment_income',
                'fair_value',
                'fx_gain',
                'hedge_gain',
                'asset_disposal',
                'asset_impairment',
                'credit_impairment',
            )
            if k in v
        ),
    )
    eq('assets', v['liabilities'] + v['equity'])
    eq('pretax', v['operating_profit'] + v.get('nonop_income', 0) - v.get('nonop_expense', 0))
    eq('net_profit', v['pretax'] - v['income_tax'])
    eq('parent_net', v['net_profit'] - v.get('nci', 0))
    eq('cfo', v['op_inflow'] - v['op_outflow'])
    eq('cash_close', v['cash_open'] + v['cfo'] + v['cfi'] + v['cff'] + v.get('cash_fx', 0))
    result = {}
    for name, expr in story['values'].items():
        amount = sum(v[k] * D(s) for k, s in expr['terms'])
        if expr['denominator']:
            amount = amount * 100 / v[expr['denominator']]
        need(amount == D(expr['result']), 'CLAIM_AMOUNT ' + name)
        result[name] = amount

    def delta(k):
        return v[k] - v[k + '_prior']

    mode = story['lead']['mode']
    if mode == 'conversion':
        total = delta('cfo')
        expected = conversion_legs(v,story['lead']['rows'],ledger)
    elif mode == 'gross':
        expected = [delta('rev'), -delta('cogs')]
        total = sum(expected)
    elif mode == 'liquidity':
        expected = [delta('cfo'), delta('cfi')]
        total = sum(expected)
    elif mode == 'tax':
        total = delta('net_profit')
        expected = [delta('pretax'), -delta('income_tax')]
    elif mode in ('quality', 'attribution'):
        total = delta('parent_net')
        core = delta('adjusted_parent' if mode == 'quality' else 'pretax')
        expected = [core, total - core]
    elif mode == 'reinvestment':
        cash = cash_row_terms(story)
        expected = [sum(delta(k) * s for k, s in cash), -delta('cash_capex')]
        total = expected[0] + expected[1]
    elif mode == 'direct':
        total = delta('cfo')
        expected = [delta('op_inflow'), -delta('op_outflow')]
    else:
        raise ValueError('NO_SUPPORTED_ARGUMENT')
    impacts = [result['line_' + str(i)] for i in range(len(story['lead']['rows']))]
    need(total == result['net'] == sum(impacts) and sorted(impacts) == sorted(expected), 'DRIVER_OR_NET')
    for name, n in result.items():
        if name in v:
            need(n == v[name], 'SUBSTITUTED_FACT ' + name)
        if name in ('conversion', 'debt_pct'):
            num, den = ('cfo', 'net_profit') if name == 'conversion' else ('liabilities', 'assets')
            need(n == v[num] * 100 / v[den] and story['values'][name]['denominator'] == den, 'RATIO_DRIFT')
        if name == 'wc_change':
            need(
                n
                == sum(delta(k) for k in ('inventory_release', 'operating_ar_change', 'operating_ap_change')),
                'WC_DRIFT',
            )
        if name.startswith('d_') and name[2:] in v:
            need(n == delta(name[2:]), 'PERIOD_CHANGE ' + name)
    need(
        result['gp'] == v['rev'] - v['cogs']
        and result['surplus'] == sum(v[k] * s for k, s in cash_row_terms(story)) - v['cash_capex'],
        'DERIVED_AMOUNTS',
    )
    if 'd_surplus' in result:
        expected = sum(delta(k)*s for k,s in cash_row_terms(story)) - delta('cash_capex')
        need(result['d_surplus'] == expected, 'REINVESTMENT_COMPARATIVE_SCOPE')
    if 'group_surplus' in result:
        need(result['group_surplus'] == v['cfo']-v['cash_capex'], 'GROUP_REINVESTMENT_SCOPE')
    for i, (_, terms) in enumerate(story['lead']['rows']):
        need(terms and all(sign in (-1, 1) for _, sign in terms), 'INVALID_LEG')
        expected_terms = [(key, sign) for k, s in terms for key, sign in ((k, s), (k + '_prior', -s))]
        formula = story['values']['line_' + str(i)]
        need(
            not formula['denominator'] and sorted(map(tuple, formula['terms'])) == sorted(expected_terms),
            'ROW_FORMULA',
        )
    ranked = sorted(range(len(impacts)), key=lambda i: -abs(impacts[i]))
    driver = next((i for i in ranked if impacts[i] * total > 0), None)
    need(driver is not None and story['lead']['driver'] == driver, 'WRONG_DRIVER')
    need(story['lead']['challenger'] == next((i for i in ranked if impacts[i]*total < 0), next(i for i in ranked if i != driver)), 'WRONG_RIVAL')
    return result


def actual(t):
    return money(t[:-1]) * {'亿': D(10) ** 8, '万': D(10) ** 4, '元': 1, '%': 1}[t[-1]]


def visible_amount(n, percent=False):
    scale, suffix = (
        (1, '%')
        if percent
        else ((10**8, '亿') if not n or abs(n) >= 500000 else (10000, '万') if abs(n) >= 100 else (1, '元'))
    )
    return (n / scale).quantize(D('.01')) * scale, suffix


def check_text(story, html):
    from research_depth import check_story

    need(story.get('scope') == 'PRIMARY_FILING_ONLY' and story.get('peers') == [], 'UNSUPPORTED_PEERS')
    need(
        story.get('composition') == 'OFFLINE_EVIDENCE_ONLY'
        and len(story.get('sections', [])) >= 4
        and all(story['lead'].get(k) for k in ('test', 'rival', 'question', 'answer', 'rows'))
        and 'id="effects"' in html
        and 'id="chain"' in html
        and '<section>' in html
        and not re.search('TODO|REVISION_REQUIRED|BLOCKED|NOT_DELIVERED', html),
        'NOT_A_DELIVERY',
    )
    text = re.sub('<[^>]*>', '', html)
    need(not re.search(r'同业|同行均值|行业平均|跑赢|估值偏|市盈率', text), 'UNSUPPORTED_PEERS')
    check_story(text)


GEOMETRY = """() => {
 const issues=[], doc=document.documentElement;
 if(doc.scrollWidth>innerWidth+1) issues.push('page overflow');
 const shown=e=>e.getBoundingClientRect().width>0;
 for(const e of document.querySelectorAll('h1,h2,h3,p,td,.bar,summary,header,footer')){
  if(!shown(e)) continue;
  const r=e.getBoundingClientRect();
  if(r.left < -1 || r.right > innerWidth+1 || e.scrollWidth>e.clientWidth+2 ||
      parseFloat(getComputedStyle(e).fontSize)<13) issues.push('clipping/font '+e.tagName);
 }
 for(const row of document.querySelectorAll('.bar')){
  const [a,b,c]=[...row.children].map(e=>e.getBoundingClientRect());
  if(a.right>c.left || (a.bottom>b.top+1 && a.right>b.left+1 && a.top<b.bottom-1))
    issues.push('label overlap');
 }
 const svg=[...document.querySelectorAll('.flow svg')].find(shown);
 const box=svg.getBoundingClientRect(), labels=[];
 for(const t of svg.querySelectorAll('text')){
  const b=t.getBoundingClientRect();
  if(b.width<1) continue;
  if(b.left<box.left-2 || b.right>box.right+2 || b.top<box.top-2 || b.bottom>box.bottom+2)
    issues.push('svg clip '+t.textContent);
  if(innerWidth===1440 && /[0-9]/.test(t.textContent) && parseFloat(getComputedStyle(t).fontSize)*t.getScreenCTM().a<10)
    issues.push('svg font '+t.textContent);
  for(const p of labels) if(Math.min(b.right,p.right)-Math.max(b.left,p.left)>2 &&
     Math.min(b.bottom,p.bottom)-Math.max(b.top,p.top)>3) issues.push('svg overlap '+t.textContent);
  labels.push(b);
 }
 return {issues, labels:labels.length};
}"""


def browser(folder, path, story, amounts, summary, bundle, f, originals, *, signed=None, ledger=None):
    from playwright.sync_api import sync_playwright
    from income_flow_audit import check

    receipts = []
    with sync_playwright() as pw:
        for engine, widths in [('chromium', [1440, 768, 390]), ('webkit', [375])]:
            browser = getattr(pw, engine).launch()
            try:
                for width in widths:
                    page = browser.new_page(viewport=dict(width=width, height=1040))
                    page.route(
                        '**/*',
                        lambda route: (
                            route.continue_() if route.request.url.startswith('file:') else route.abort()
                        ),
                    )
                    page.goto(path.resolve().as_uri())
                    page.evaluate("document.querySelectorAll('details').forEach(x=>x.open=true)")
                    page.evaluate('document.fonts.ready')
                    layout = page.evaluate(GEOMETRY)
                    if layout['issues'] or not layout['labels']:
                        raise LayoutError(str(width) + ' ' + str(layout['issues'][:6]))
                    observations = page.locator('[data-finding]').evaluate_all(
                        "xs=>xs.map(e=>[+e.dataset.finding,e.querySelector('span').innerText,e.querySelector('small').innerText])"
                    )
                    need(
                        sorted(observations)
                        == [
                            [i, item['text'], '原件第 ' + '、'.join(map(str, item['pages'])) + ' 页']
                            for i, item in enumerate(story['findings'])
                        ],
                        'FINDING_DRIFT',
                    )
                    need(page.locator('#predicate').inner_text() == story['lead']['test'], 'FALSIFIER_VIEW')
                    labels = page.locator('[data-value]').evaluate_all(
                        'es=>es.map(e=>[e.dataset.value,e.innerText])'
                    )
                    for k, t in labels:
                        n, s = visible_amount(amounts[k], story['values'][k]['denominator'])
                        need(s == t[-1] and n == actual(t), 'VISIBLE_AMOUNT_DRIFT ' + k)
                    bars = page.locator('.bar').evaluate_all(
                        """es=>es.map(e=>{
                       let r=e.querySelector('rect');
                       return [e.dataset.line,e.firstChild.textContent,e.lastChild.innerText,+r.getAttribute('x'),+r.getAttribute('width')]})"""
                    )
                    peak = max(abs(amounts[k]) for k, *_ in bars)
                    need(
                        len(bars) == len(story['lead']['rows']) + 1 and bars[-1][0] == 'net',
                        'MISSING_EFFECTS',
                    )
                    for i, (k, name, t, x, w) in enumerate(bars):
                        n = amounts[k]
                        expected = 'net' if i == len(bars) - 1 else 'line_' + str(i)
                        need(
                            k == expected
                            and name == ('净变动' if k == 'net' else story['lead']['rows'][i][0])
                            and actual(t) == visible_amount(n)[0]
                            and abs(w - float(abs(n) * 490 / peak)) < 0.0001
                            and abs(x + (w if n < 0 else 0) - 500) < 0.0001,
                            'BAR_VALUE_OR_WIDTH',
                        )
                        color = page.locator('.bar rect').nth(i).get_attribute('fill')
                        need(
                            color == ('#1e4151' if k == 'net' else '#ba5247' if n < 0 else '#19836b'),
                            'BAR_COLOR',
                        )
                    rows = page.locator('#versions tbody tr').evaluate_all(
                        'es=>es.map(e=>[...e.cells].map(c=>c.textContent))'
                    )
                    need(len(rows) == len(summary), 'SUMMARY_MISSING')
                    for cells, (_, period, nums, delta) in zip(rows, summary):
                        need(
                            cells[0].endswith('单季' if period == 'quarter' else '累计')
                            and list(map(actual, cells[1:]))
                            == [visible_amount(x)[0] for x in nums + [delta]],
                            'SUMMARY_VIEW',
                        )
                    from panel_review import view

                    view(page, story)
                    if width == 1440:
                        page.evaluate('window.scrollTo(0,0)')
                        page.screenshot(path=folder / 'cover.png')
                        page.evaluate('document.querySelectorAll(".plot details").forEach(x=>x.open=false)')
                        for i in range(len(story['panels'])):
                            page.locator(f'#panel-{i}').screenshot(path=folder / f'panel-{i}.png')
                        need(len(labels) > 12 and len(bars) >= 3, 'EMPTY_REPORT')
                        cells = page.locator('#source tbody tr').evaluate_all(
                            'es=>es.map(e=>[...e.cells].map(c=>c.textContent))'
                        )
                        need(
                            sorted((r[0], r[1], r[2], r[3], D(r[4]), int(r[5])) for r in cells)
                            == sorted(
                                (
                                    f[k]['label'],
                                    f[k]['period'],
                                    f[k]['source_column'],
                                    f[k]['source_cells'][0]['printed'],
                                    value,
                                    f[k]['page'],
                                )
                                for k, value in originals.items()
                            ),
                            'VISIBLE_SOURCE_TABLE',
                        )
                        verified = 0
                        if signed is None:
                            for svg in re.findall(r'<svg .*?</svg>', path.read_text(), re.S):
                                if 'data-chain-layout' in svg:
                                    check(svg, bundle)
                                    verified += 1
                        else:
                            # Recheck the actual signed primary SVGs against the independently
                            # reread original amounts and a separate common-zero geometry audit.
                            from editorial_geometry import check_editorial_svg
                            from source_publication_audit import check_vector_source
                            from xml.etree import ElementTree as ET
                            for svg in page.locator('#chain .flow svg').evaluate_all('xs=>xs.map(s=>s.outerHTML)'):
                                check_editorial_svg(svg,issuer=story['issuer'],pdf_sha256=story['sha256'])
                                check_vector_source(svg,ledger)
                                root = ET.fromstring(svg)
                                bars = [n for n in root.iter() if n.get('data-step') is not None]
                                need(len(bars)==len(signed['rows']), 'SIGNED_PROFIT_ROWS')
                                for bar, (_, expr, role) in zip(bars, signed['rows']):
                                    ref = bar.get('data-source-reference')
                                    bound = ref if isinstance(expr, str) else json.loads(ref)
                                    need(bar.get('data-kind') == role and bound == expr, 'SIGNED_PROFIT_OPERANDS')
                                verified += 1
                        need(verified == 2, 'MISSING_AUDITED_FLOW')
                        page.locator('#effects').screenshot(path=folder / 'main.png')
                        page.locator('#chain').screenshot(path=folder / 'profit.png')
                    receipts.append(
                        dict(engine=engine, width=width, amounts=len(labels), bars=len(bars), **layout)
                    )
                    page.close()
            finally:
                browser.close()
    return receipts


def verify_identity(doc, code, name):
    # Never override a different explicit cover code. Some issuers print
    # their code only in the full legal identity table.
    front = [squash(doc[i].get_text()) for i in range(min(12, len(doc)))]
    pattern = r'(?:公司代码|证券代码|股票代码|A股代码)[：:]?(\d{6})(?!\d)'
    codes = set(re.findall(pattern, front[0]))
    if codes:
        return codes == {code} and name in front[0]
    return (
        name in front[0]
        and {x for s in front for x in re.findall(pattern, s)} == {code}
        # the identity table is headed 公司信息 or 公司简介 (股票简称 / 股票代码 / 公司的中文名称)
        and any(name in s and re.search('公司信息|公司简介', s) and code in re.findall(pattern, s) for s in front)
    )


def filing_cover(doc, code, name, period):
    title = period[:4] + '年' + {
        '9M': '第三季度', 'H1': '半年度', 'FY': '年度', 'Q1': '第一季度'
    }[period[4:]] + '报告'
    front = squash(doc[0].get_text())
    if '香港聯合交易所' not in front or '股份代號' not in front:
        from start_report import listing_codes, COMPANY, legal_names, profile_codes, PROFILE_WINDOW
        pages = [doc[i].get_text() for i in range(min(len(doc), 2))]
        from fin_intake import split_report_title, running_identity
        try:
            verified = running_identity(doc, code)
        except ValueError:
            return False
        if verified:
            return verified == (name, period)
        image_first = not front and len(doc)>1
        if image_first:
            from fin_intake import image_identity
            verified = image_identity(doc,code)
            if verified:
                return verified==(name,period)
        if image_first and len(doc)>2:
            pages.append(doc[2].get_text())
        joined = ''.join(map(squash, pages))
        split=split_report_title(pages)
        if split and split[0]+'年'+split[1]+'报告'!=title:
            return False
        if split:
            joined+=title
        titles = set(re.findall(r'20[0-9]{2}年?(?:半年度|中期|第?一季度|第?三季度|年度)报告', joined))
        if not titles or any(x not in (title, title.replace('年','',1)) for x in titles):
            return False
        if re.search(r'报告(?:全文)?摘要', joined):
            return False
        names = legal_names(pages)
        lines = list(map(squash, '\n'.join(pages).splitlines()))
        for index,line in enumerate(lines):
            head = re.split(r'20[0-9]{2}年?', line)[0]
            if COMPANY.fullmatch(head):
                if index and '《' in lines[index-1] and lines[index-1].rsplit('《',1)[1]+head==name and '》' in line:
                    continue
                names.add(head)
        codes = listing_codes(pages)
        profiles = [doc[i].get_text() for i in range(min(len(doc), PROFILE_WINDOW))
                    if '公司股票简况' in squash(doc[i].get_text())]
        if profiles:
            for profile in profiles:
                rows = [squash(x) for x in profile.splitlines()]
                if 'A股' in rows and '股票代码' in rows and not profile_codes([profile]) and 'H股' not in rows:
                    return False
            codes |= profile_codes(profiles) | listing_codes(profiles)
            names |= legal_names(profiles)
            for text in map(squash,profiles):
                if re.search(r'报告(?:全文)?摘要',text) or any(
                        x not in (title,title.replace('年','',1)) for x in
                        re.findall(r'20[0-9]{2}年?(?:半年度|中期|第?一季度|第?三季度|年度)报告',text)):
                    return False
        if names - {name} or codes - {code}:
            return False
        if image_first:
            # A blank text layer cannot establish identity. Require a separate
            # listing record and an adjacent named title, without guessing OCR.
            profile_pages=[doc[i].get_text() for i in range(1,min(len(doc),PROFILE_WINDOW))
                           if re.search('公司股票简况|公司信息|公司简介',squash(doc[i].get_text()))]
            return (name in joined and name in ''.join(map(squash,profile_pages))
                    and (listing_codes(profile_pages)|profile_codes(profile_pages))=={code}
                    and not legal_names(profile_pages)-{name})
        if verify_identity(doc, code, name) and name in front:
            return True
        return (names == {name} and codes == {code} and name in joined
                and (name in front or code in front or title in front))
    # H-share announcement enclosing an A-share original. Require the same
    # legal name, period and a unique A-share cover, preserving physical pages.
    traditional = str.maketrans('團報證碼稱', '团报证码称')
    wrapper = front.translate(traditional)
    if (name not in front or title + '（A股）' not in wrapper
            or '上海证券交易所' not in wrapper and '深圳证券交易所' not in wrapper):
        return False
    pattern = r'(?:公司代码|证券代码|股票代码|A股代码)[：:]?(\d{6})(?!\d)'
    pages = [squash(doc[i].get_text()).translate(traditional) for i in range(min(12, len(doc)))]
    if {c for page in pages for c in re.findall(pattern, page)} != {code}:
        return False
    return any(name.translate(traditional) in page and title in page and code in re.findall(pattern, page)
               and '重要提示' in page for page in pages[1:4])


def inspect(folder, source, path):
    from dossier_profit_chain import build
    from research_evidence import validate

    l = read(folder / 'source-ledger.json')
    story = read(folder / 'publication.json')
    brief = read(folder / 'research-brief.json')
    manifest = read(folder / 'editorial-manifest.json')
    check_text(story, path.read_text())
    digest = sha256(source.read_bytes()).hexdigest()
    need(
        digest == story['sha256'] == l['source']['original_bytes_sha256'] == manifest['source_sha256'],
        'SOURCE_SHA',
    )
    need(
        story['period'] == l['issuer']['fiscal_period'] and story['issuer'] == l['issuer']['code'],
        'IDENTITY',
    )
    need(
        not any((folder / n).exists() for n in ('edits.json', 'editorial-self-review.json', 'review.json')),
        'EDITORIAL_INPUT_FORBIDDEN',
    )
    need(
        story['lead']['rival'] == brief['theses'][0]['strongest_alternative']
        and story['lead']['test'] == brief['theses'][0]['next_disclosure_test']['falsifies_when'],
        'BRIEF_DRIFT',
    )
    validate(l, brief)
    keys = set(manifest['source_keys'])
    signed = None
    try:
        bundle = build(l)
    except (ValueError, KeyError, ArithmeticError):
        from mechanism_exhibits import industrial_profit_overview
        from source_publication import cited, signed_bridge_checkpoints
        signed = industrial_profit_overview(l)
        if not signed or signed['family'] != 'signed_bridge':
            raise
        signed_bridge_checkpoints(l,signed)
        bundle = None
    required = set(cited(signed)) if signed else set(bundle['facts']) | set(bundle['comparatives']['facts'])
    need(required <= keys, 'OMITTED_CELL')
    with pymupdf.open(source) as doc:
        need(filing_cover(doc, story['issuer'], story['name'], story['period']), 'COVER')
        values = reread(doc, l, keys)
        summary = verify_summary(doc, l, story)
        amounts = accounting(values, story, l)
        from material_review import check_notes, verify_captions

        verify_captions(doc, l)

        anchor = l['facts'].get('cfo_prior', {})
        cash_page = anchor['page'] if anchor.get('disclosure_version') == 'restated' else None
        disclosure_review = check_notes(
            doc, read(folder / 'disclosures.json'), story, brief, amounts, cash_page
        )
        from panel_review import review

        count = review(doc, values, read(folder / 'disclosures.json'), brief, story, manifest)
    viewports = browser(folder, path, story, amounts, summary, bundle, l["facts"], values, signed=signed, ledger=l)
    return dict(
        status='OFFLINE_DELIVERED',
        research=story['lead']['grade'],
        visible_analytical_figures=count + 2,
        disclosures=disclosure_review,
        pdf_sha256=digest,
        html_sha256=sha256(path.read_bytes()).hexdigest(),
        independent_cells=len(keys),
        calculations={k: str(v) for k, v in amounts.items()},
        viewports=viewports,
        peers='NOT_CHECKED',
        human_financial_review='NOT_CHECKED',
        human_visual_review='NOT_CHECKED',
        production='NOT_AUTHORIZED',
    )


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    print(json.dumps(inspect(folder, Path(sys.argv[2]), folder / 'report.html'), ensure_ascii=False))
