"""Same-filing revenue partition for a third-quarter cumulative income chain."""
from decimal import Decimal
import re


AXIS = 'NINE_MONTHS_AND_THIRD_QUARTER'
SOURCES = (
    ('1–6月营收', (('rev', 1), ('q3_rev', -1)), '季报差额'),
    ('7–9月营收', (('q3_rev', 1),), '原文披露'),
)


def source_rows():
    return [{'label': label, 'terms': [list(term) for term in terms], 'basis': basis}
            for label, terms, basis in SOURCES]


def standalone_revenue_key(bundle):
    if 'revenue_source_axis' not in bundle:
        return None
    period = bundle['period']
    if bundle['revenue_source_axis'] != AXIS or not re.fullmatch(r'20\d{2}9M', period):
        raise ValueError('CHAIN_REVENUE_AXIS_PERIOD')
    if bundle['editorial'].get('layout') != 'INCOME_FLOW_V3':
        raise ValueError('CHAIN_REVENUE_AXIS_LAYOUT')
    key = 'q3_rev'
    facts = bundle['facts']
    cumulative, quarter = facts['rev'], facts[key]
    if (cumulative['period'] != period or cumulative['classification'] != 'DISCLOSED'
            or quarter['period'] != period[:4] + 'Q3' or quarter['classification'] != 'DISCLOSED'
            or quarter.get('source_column') != '本报告期'
            or quarter.get('source_row_label') != '营业收入'
            or not all(quarter.get(k) == v for k, v in {'type':'flow','scope':'consolidated','unit':'元','currency':'CNY'}.items())):
        raise ValueError('CHAIN_REVENUE_AXIS_ORIGINAL_REVENUE_REQUIRED')
    total, latest = (Decimal(f['yuan']) for f in (cumulative, quarter))
    if not (total.is_finite() and latest.is_finite() and 0 < latest < total):
        raise ValueError('CHAIN_REVENUE_AXIS_REQUIRES_TWO_POSITIVE_PERIODS')
    used_in_stages = {k for stage in bundle['stages'] for row in (stage, *stage['adjustments'])
                      for k, _ in row['terms']}
    if (bundle['stages'][0]['terms'] != [['rev',1]] or bundle['sources'] != source_rows()
            or key in used_in_stages):
        raise ValueError('CHAIN_REVENUE_AXIS_SOURCE_TERMS_OR_LABELS')
    return key
