"""Metric-level comparison rules shared by research and publication."""
from decimal import Decimal
import re

ENDS = {'Q1': '03-31', 'Q2': '06-30', 'Q3': '09-30', 'Q4': '12-31',
        'H1': '06-30', '9M': '09-30', 'FY': '12-31'}
STARTS = {'Q2': '04-01', 'Q3': '07-01', 'Q4': '10-01'}


def interval(period):
    """Return the actual start, end and observation basis implied by a period."""
    if re.fullmatch(r'20\d{2}-\d{2}-\d{2}', period):
        return period, period, 'point'
    year, suffix = period[:4], period[4:]
    if not year.isdigit() or suffix not in ENDS:
        raise ValueError('UNSUPPORTED_COMPARISON_INTERVAL ' + period)
    mode = 'single_quarter' if suffix.startswith('Q') else 'cumulative'
    return year + '-' + STARTS.get(suffix, '01-01'), year + '-' + ENDS[suffix], mode


def require_pair(ledger, current, previous):
    facts = ledger['facts']
    now, old = facts[current], facts[previous]
    rule = ledger.get('comparison_basis', {}).get(current, {})
    if previous != current + '_prior':
        raise ValueError('COMPARISON_DIFFERENT_METRIC ' + current + ':' + previous)
    if any(now.get(k) != old.get(k) for k in ('type', 'scope', 'currency', 'unit', 'denominator_definition', 'reporting_basis', 'measure_basis')):
        raise ValueError('COMPARISON_FACT_BASIS_MISMATCH ' + current)
    if now.get('disclosure_version') in ('restated', 'original_before_restatement'):
        raise ValueError('COMPARISON_INVALID_CURRENT_VERSION ' + current)
    if (old.get('disclosure_version') == 'restated') != (rule.get('status') == 'restated'):
        raise ValueError('COMPARISON_RESTATEMENT_PROOF_REQUIRED ' + current)
    if ledger.get('issuer', {}).get('research_contract') and now.get('extraction') == 'STATEMENT_EXTRACT_CANON_V1':
        if not now.get('reporting_basis') or now.get('source_column') != '本期/期末' or old.get('source_column') != '上期/期初':
            raise ValueError('COMPARISON_WRONG_STATEMENT_COLUMN ' + current)
    if 'reporting_basis' in now:
        expected = ledger.get('source', {}).get('original_bytes_sha256')
        if not now['reporting_basis'] or not now.get('measure_basis') or any(
                f.get('source_sha256') != expected for f in (now, old)):
            raise ValueError('COMPARISON_SOURCE_MISMATCH ' + current)
    start, end, mode = interval(now['period'])
    pstart, pend, pmode = interval(old['period'])
    if now['type'] == 'flow':
        if (mode != pmode or mode == 'point' or int(start[:4]) != int(pstart[:4]) + 1
                or start[4:] != pstart[4:] or end[4:] != pend[4:]):
            raise ValueError('COMPARISON_FLOW_INTERVAL_MISMATCH ' + current)
    elif now['type'] != 'stock' or mode != 'point' or pmode != 'point' or pend != f'{int(end[:4])-1}-12-31':
        raise ValueError('COMPARISON_STOCK_OPENING_DATE_MISMATCH ' + current)
    if current in ledger.get('comparison_basis', {}):
        if not isinstance(rule, dict) or rule.get('status') not in ('unchanged', 'restated', 'unconfirmed'):
            raise ValueError('COMPARISON_BASIS_UNCONFIRMED ' + current)
        if (ledger.get('issuer', {}).get('restatement_review_required') and rule['status'] == 'unchanged'
                and (not rule.get('reason') or not rule.get('evidence_pages'))):
            raise ValueError('COMPARISON_REVIEW_PAGE_OR_REASON_REQUIRED ' + current)
        if rule.get('method') == AUTO_METHOD:
            cells = rule.get('source_cells', [])
            if (rule.get('status') != 'unchanged' or not rule.get('evidence_pages')
                    or rule.get('source_sha256') != ledger['source']['original_bytes_sha256']
                    or len(cells) != 3 or [Decimal(n['printed'].replace(',', '')) for n in cells]
                    != [Decimal(f['yuan']) for f in (now, old, old)]):
                raise ValueError('COMPARISON_PROOF_DRIFT ' + current)
    if old.get('disclosure_version') == 'original_before_restatement' or rule.get('status') == 'unconfirmed' or (
            ledger.get('issuer', {}).get('restatement_review_required') and not rule):
        raise ValueError('COMPARISON_BASIS_UNCONFIRMED ' + current)
    if old.get('disclosure_version') == 'restated' or rule.get('status') == 'restated':
        archive = facts.get(rule.get('original_fact'), {})
        if (old.get('disclosure_version') != 'restated'
                or archive.get('disclosure_version') != 'original_before_restatement'
                or rule.get('original_fact') != current + '_original'
                or archive.get('period') != old['period']
                or any(archive.get(k) != old.get(k) for k in ('type', 'scope', 'currency', 'unit', 'denominator_definition', 'reporting_basis', 'measure_basis'))
                or archive.get('source_cells') == old.get('source_cells') and archive.get('page') == old.get('page') and not archive.get('archival_source')
                or not archive.get('source_cells') or not rule.get('reason') or not rule.get('evidence_pages')):
            raise ValueError('COMPARISON_RESTATEMENT_PROOF_REQUIRED ' + current)
    return rule.get('status', 'same_report_comparative')


def require_growth_base(value, key):
    # Macros and growth bars present percentages to two decimals / amounts in 亿元.
    # An original amount under 50万元 rounds to 0.00亿元 at that presentation scale.
    if value < Decimal('500000'):
        raise ValueError('COMPARISON_GROWTH_BASE_TOO_SMALL ' + key)


def review_pages(pages):
    """A comparative restatement may be disclosed only below the cash flow statement."""
    return [p for p, text in pages.items() if (
        ('调整前' in text and '调整后' in text and ('上年同期' in text or '主要会计数据' in text))
        or re.search(r'(?:比较期间|比较期|上年同期|上期|以前年度).{0,22}?(?:进行|予以|已作|已做|已)[了相应]*'
                     r'(?:追溯调整|追溯重述)|(?:追溯调整或重述以前年度会计数据)[√☑]是', text))]


AUTO_METHOD = 'SAME_PDF_EQUAL_COMPARATIVES_V1'
HEADLINES = {'rev': '营业收入', 'parent_net': '归属于上市公司股东的净利润',
             'cfo': '经营活动产生的现金流量净额'}


def equal_comparatives(ledger, doc, rows_on_page):
    """Only accept independently repeated, nonzero, same-period yuan amounts.

    Require a labelled summary table as well as a separate statement page.
    Column order before/after is immaterial only when both numbers are identical.
    """
    facts = ledger['facts']
    period = ledger['issuer']['fiscal_period']
    matches = {k: [] for k in HEADLINES}
    for index in range(min(30, len(doc))):
        page = doc[index]
        raw = page.get_text()
        text = re.sub(r'\s+', '', raw)
        if not all(s in text for s in ('调整前', '调整后', '主要会计数据')):
            continue
        if '单位：万元' in text or '单位:万元' in text or '百万元' in text:
            continue
        if period.endswith('9M') and '年初至报告期末' not in text:
            continue
        rows = rows_on_page(page)
        for key, label in HEADLINES.items():
            now, old = facts.get(key, {}), facts.get(key + '_prior', {})
            if not all(f.get('classification') == 'DISCLOSED' and f.get('scope') == 'consolidated'
                       and f.get('unit') == '元' and f.get('currency') == 'CNY'
                       and f.get('type') == 'flow' and f.get('page', 0) > index + 1
                       and f.get('period') == expected and f.get('source_cells')
                       for f, expected in [(now, period), (old, ledger['issuer']['comparative_period'])]):
                continue
            current, prior = Decimal(now['yuan']), Decimal(old['yuan'])
            if not current or not prior or current == prior:
                continue
            # Do not join the first number to an unrelated label or a unit qualifier.
            marker = re.search(re.escape(label) + r'(?:[（(]元[）)])?(?=[\d-]|不适用)', text)
            # Some quarterly tables split the cash-flow caption itself over the page break.
            if not marker and key == 'cfo' and period.endswith('9M') and index + 1 < len(doc):
                prefix = '经营活动产生的现'
                following = re.sub(r'\s+', '', doc[index+1].get_text())
                split = re.search(prefix + r'(?=----[\d-])', text)
                if split and re.search(r'金流量净额（元）基本每股收益', following[:100]):
                    marker = split
            if not marker or not all(s in text[:marker.start()] for s in ('调整前', '调整后')):
                continue
            for row in rows:
                nums = row['numbers']
                offset = 0
                if period.endswith('9M'):
                    if len(nums) == 8:
                        offset = 4
                    elif not (key == 'cfo' and len(nums) == 4 and row['label'].count('不适用') >= 4):
                        continue
                elif len(nums) != (5 if period.endswith('FY') else 4):
                    continue
                cells = nums[offset:offset+3]
                printed = [n['printed'] for n in cells]
                if not all(re.fullmatch(r'-?\d[\d,]*\.\d{2}', s) for s in printed):
                    continue
                if [Decimal(s.replace(',', '')) for s in printed] != [current, prior, prior]:
                    continue
                body = text[marker.end():].split('基本每股收益')[0]
                # Require the triple in this exact line item, not merely elsewhere on the page.
                body = re.split(r'归属于|经营活动|利润总额|营业收入|扣除非经常性', body)[0]
                if body.count(''.join(printed)) != 1:
                    continue
                evidence = [index+1] if label in marker.group() else [index+1, index+2]
                matches[key].append(dict(status='unchanged', method=AUTO_METHOD,
                     reason=label + '本期及调整前后两列与合并报表逐元核对，两列相同。仅限该指标。',
                     evidence_pages=evidence, source_cells=cells, statement_pages=[now['page'], old['page']],
                     source_sha256=ledger['source']['original_bytes_sha256']))
    return {k: v[0] for k, v in matches.items() if len(v) == 1}


def verify_comparatives(ledger, doc, rows_on_page, squash):
    issuer = ledger['issuer']
    pages = review_pages({i+1: squash(doc[i].get_text()) for i in range(len(doc))})
    if pages and (not issuer.get('restatement_review_required') or issuer.get('comparison_review_pages') != pages):
        raise ValueError('COMPARISON_REVIEW_PAGES_REQUIRED')
    automatic = {k: r for k, r in ledger.get('comparison_basis', {}).items() if r.get('method') == AUTO_METHOD}
    if automatic:
        expected = equal_comparatives(ledger, doc, rows_on_page)
        for key, rule in automatic.items():
            if rule != expected.get(key):
                raise ValueError('COMPARISON_PROOF_DRIFT ' + key)
