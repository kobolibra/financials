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


PERIOD_WORDS = {'FY': '年度', 'H1': '年上半年', '9M': '年前三季度', 'Q1': '年第一季度', 'Q2': '年第二季度',
                'Q3': '年第三季度', 'Q4': '年第四季度'}


def period_label(period):
    """Reader-facing period name for workbooks and receipts: 20269M → 2026年前三季度."""
    period = str(period)
    words = PERIOD_WORDS.get(period[4:])
    return period[:4] + words if period[:4].isdigit() and words else period


def archived_cell(rule):
    """Keep the summary table scale on the archived cell without changing the PDF proof."""
    cell = dict(rule['source_cells'][2])
    if 'unit_scale' in rule:
        cell['unit_scale'] = rule['unit_scale']
    return cell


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
        if rule.get('method') in AUTO_METHODS:
            cells = rule.get('source_cells', [])
            restated = rule.get('method') == AUTO_RESTATED_METHOD
            expected_cells = (now, old, facts.get(current + '_original', {})) if restated else (now, old, old)
            scale = Decimal(rule.get('unit_scale', '1'))
            if (rule.get('status') != ('restated' if restated else 'unchanged') or not rule.get('evidence_pages')
                    or rule.get('source_sha256') != ledger['source']['original_bytes_sha256']
                    or len(cells) != 3 or any('yuan' not in f for f in expected_cells)
                    or (restated and expected_cells[2].get('source_cells') != [archived_cell(rule)])
                    or [Decimal(n['printed'].replace(',', '')) * scale for n in cells]
                    != [Decimal(f['yuan']) for f in expected_cells]):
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


BASIS_SYNONYMS = ((re.compile(r'重述前'), '调整前'),
                  (re.compile(r'重述后|[（(](?:已|经)重述[）)]'), '调整后'))


def basis_text(text):
    """Map the printed restatement header variants onto 调整前 / 调整后.

    Reports print the before/after pair as 调整前/调整后, 重述前/重述后, or mark the restated column
    “(已重述)” / “(经重述)”.  Only header words are mapped; 追溯重述 in prose stays as printed.
    """
    for rx, word in BASIS_SYNONYMS:
        text = rx.sub(word, text)
    return text


def review_pages(pages):
    """A comparative restatement may be disclosed only below the cash flow statement."""
    pages = {p: basis_text(text) for p, text in pages.items()}
    return [p for p, text in pages.items() if (
        ('调整前' in text and '调整后' in text and ('上年同期' in text or '主要会计数据' in text))
        or re.search(r'(?:比较期间|比较期|上年同期|上期|以前年度).{0,22}?(?:进行|予以|已作|已做|已)[了相应]*'
                     r'(?:追溯调整|追溯重述)|(?:追溯调整或重述以前年度会计数据)[√☑]是', text))]


AUTO_METHOD = 'SAME_PDF_EQUAL_COMPARATIVES_V1'
AUTO_RESTATED_METHOD = 'SAME_PDF_RESTATED_COMPARATIVES_V1'
AUTO_METHODS = (AUTO_METHOD, AUTO_RESTATED_METHOD)
SUMMARY_UNITS = {'元': Decimal(1), '千元': Decimal(1000), '万元': Decimal(10000), '百万元': Decimal(1000000)}


def summary_unit_scale(text):
    """Return the single declared table unit of a summary page, or None when it is ambiguous."""
    units = set(re.findall(r'单位[：:](?:人民币)?(百万元|千元|万元|元)', text))
    if len(units) > 1:
        return None
    return SUMMARY_UNITS[units.pop()] if units else Decimal(1)


def comparative_order(tokens, ytd):
    """Read the printed (before, after) order of the comparative pair from the column header.

    Annual/half-year/Q1 tables print the pair first.  Third-quarter tables print the quarter pair,
    its change column (调整后), then the year-to-date pair and change column.
    """
    if ytd:
        if len(tokens) != 6 or tokens[2] != '调整后' or tokens[5] != '调整后' or tokens[0:2] != tokens[3:5]:
            return None
        pair = tokens[3:5]
    else:
        pair = tokens[0:2]
    return tuple(pair) if sorted(pair) == ['调整前', '调整后'] else None
HEADLINES = {'rev': '营业收入', 'parent_net': '归属于上市公司股东的净利润',
             'cfo': '经营活动产生的现金流量净额'}
# Printed variants of the same summary rows (A+H issuers print 归属于本公司股东的净利润).
HEADLINE_RX = {'rev': '营业收入', 'parent_net': '归属于(?:上市公司|本公司|母公司)股东的净利润',
               'cfo': '经营活动产生的现金流量净额'}


def equal_comparatives(ledger, doc, rows_on_page):
    """Only accept independently repeated, nonzero, same-period amounts from the same PDF.

    Require a labelled summary table as well as a separate statement page.
    Column order before/after is immaterial only when both numbers are identical.
    When they differ, the header must print the pair order, the statement comparative must equal
    the 调整后 cell exactly, and the 调整前 cell is returned for archiving as ``<key>_original``.
    A summary table in 千元/万元/百万元 is accepted only when the scaled cells equal the yuan facts.
    """
    facts = ledger['facts']
    period = ledger['issuer']['fiscal_period']
    matches = {k: [] for k in HEADLINES}
    previous = None  # scale of the preceding summary page, for a table continued with a repeated header
    for index in range(min(30, len(doc))):
        page = doc[index]
        raw = page.get_text()
        text = basis_text(re.sub(r'\s+', '', raw))
        continued, previous = previous, None
        if not all(s in text for s in ('调整前', '调整后')):
            continue
        if '主要会计数据' in text:
            scale = summary_unit_scale(text)
        elif continued is not None and summary_unit_scale(text) == continued or (
                continued is not None and not re.search(r'单位[：:]', text)):
            scale = continued  # a continuation without its own unit line keeps the table unit
        else:
            continue
        if scale is None:
            continue
        previous = scale
        if period.endswith('9M') and '年初至报告期末' not in text:
            continue
        rows = rows_on_page(page)
        for key in HEADLINES:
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
            marker = re.search('(' + HEADLINE_RX[key] + r')(?:[（(]元[）)])?(?=[\d-]|不适用)', text)
            label = marker.group(1) if marker else HEADLINES[key]
            # Some quarterly tables split the cash-flow caption itself over the page break.
            if not marker and key == 'cfo' and period.endswith('9M') and index + 1 < len(doc):
                prefix = '经营活动产生的现'
                following = re.sub(r'\s+', '', doc[index+1].get_text())
                split = re.search(prefix + r'(?=----[\d-])', text)
                if split and re.search(r'金流量净额（元）基本每股收益', following[:100]):
                    marker = split
            if not marker or not all(s in text[:marker.start()] for s in ('调整前', '调整后')):
                continue
            order = comparative_order(re.findall('调整前|调整后', text[:marker.start()]), period.endswith('9M'))
            for row in rows:
                nums = row['numbers']
                offset = 0
                if period.endswith('9M'):
                    if len(nums) == 8:
                        offset = 4
                    elif not (key == 'cfo' and len(nums) == 4 and row['label'].count('不适用') >= 4):
                        continue
                # current, two comparative cells, change; an earlier year may print one or two cells,
                # or lose a wrapped cell to the label.
                elif not 4 <= len(nums) <= 6:
                    continue
                cells = nums[offset:offset+3]
                printed = [n['printed'] for n in cells]
                amount = r'-?\d[\d,]*\.\d{2}' if scale == 1 else r'-?\d[\d,]*(?:\.\d+)?'
                if not all(re.fullmatch(amount, s) for s in printed):
                    continue
                values = [Decimal(s.replace(',', '')) * scale for s in printed]
                if values[0] != current:
                    continue
                restated = values[1] != values[2]
                if restated:
                    # Different columns need the printed header order; the statement must carry 调整后.
                    if not order:
                        continue
                    after, before = (1, 2) if order.index('调整后') == 0 else (2, 1)
                    if values[after] != prior or not values[before]:
                        continue
                elif values[1:] != [prior, prior]:
                    continue
                body = text[marker.end():].split('基本每股收益')[0]
                # Require the triple in this exact line item, not merely elsewhere on the page.
                body = re.split(r'归属于|经营活动|利润总额|营业收入|扣除非经常性', body)[0]
                if body.count(''.join(printed)) != 1:
                    continue
                evidence = [index+1] if label in marker.group() else [index+1, index+2]
                if restated:
                    rule = dict(status='restated', method=AUTO_RESTATED_METHOD,
                         reason=label + '：合并报表上期列与摘要表“调整后”列逐元相同，“调整前”列另存为原始值。仅限该指标。',
                         evidence_pages=evidence, source_cells=[cells[0], cells[after], cells[before]],
                         statement_pages=[now['page'], old['page']], original_fact=key + '_original',
                         source_sha256=ledger['source']['original_bytes_sha256'])
                else:
                    rule = dict(status='unchanged', method=AUTO_METHOD,
                         reason=label + '本期及调整前后两列与合并报表逐元核对，两列相同。仅限该指标。',
                         evidence_pages=evidence, source_cells=cells, statement_pages=[now['page'], old['page']],
                         source_sha256=ledger['source']['original_bytes_sha256'])
                if scale != 1:
                    rule['unit_scale'] = str(scale)
                matches[key].append(rule)
    return {k: v[0] for k, v in matches.items() if len(v) == 1}


def verify_comparatives(ledger, doc, rows_on_page, squash):
    issuer = ledger['issuer']
    pages = review_pages({i+1: squash(doc[i].get_text()) for i in range(len(doc))})
    if pages and (not issuer.get('restatement_review_required') or issuer.get('comparison_review_pages') != pages):
        raise ValueError('COMPARISON_REVIEW_PAGES_REQUIRED')
    automatic = {k: r for k, r in ledger.get('comparison_basis', {}).items() if r.get('method') in AUTO_METHODS}
    if automatic:
        expected = equal_comparatives(ledger, doc, rows_on_page)
        for key, rule in automatic.items():
            if rule != expected.get(key):
                raise ValueError('COMPARISON_PROOF_DRIFT ' + key)


def printed_headline(key, rule):
    """The summary row label as printed (the rule reason starts with it), else the canonical label."""
    found = re.match(HEADLINE_RX[key], str(rule.get('reason', '')))
    return found.group(0) if found else HEADLINES[key]


def adopt_comparatives(ledger, rules):
    """Record automatic comparison rules; archive each 调整前 cell as an original-before-restatement fact."""
    facts, basis = ledger['facts'], ledger.setdefault('comparison_basis', {})
    for key, rule in rules.items():
        if key in basis:
            continue
        basis[key] = rule
        if rule.get('method') != AUTO_RESTATED_METHOD:
            continue
        prior, cell = facts[key + '_prior'], archived_cell(rule)
        scale = Decimal(rule.get('unit_scale', '1'))
        archive = {k: prior[k] for k in ('type', 'period', 'scope', 'currency', 'unit', 'denominator_definition',
                                          'reporting_basis', 'measure_basis', 'source_sha256') if k in prior}
        archive.update(yuan=str(Decimal(cell['printed'].replace(',', '')) * scale), label=str(prior.get('label', key)).replace('（比较期）', '') + '（调整前）',
                       page=rule['evidence_pages'][0], classification='DISCLOSED', source_cells=[cell],
                       source_row_label=printed_headline(key, rule), source_column='上年同期/调整前',
                       table='主要会计数据和财务指标', table_title_basis='EXTRACTOR_TABLE_FAMILY',
                       disclosure_version='original_before_restatement')
        facts[rule['original_fact']] = archive
        prior['disclosure_version'] = 'restated'
    return ledger
