"""Eight evidence fields carried by every ledger fact written under the current intake schema.

page · table · row · column · unit (+ printed source_unit) · scope · period_type · basis (+ restated)

A ledger whose issuer declares ``fact_schema == SCHEMA`` is compiled only when every fact carries
all fields; older ledgers without the declaration are read as before (no new requirement).
"""
from __future__ import annotations

import re
from decimal import Decimal as D

SCHEMA = 'EIGHT_FIELD_FACTS_V1'
FIELDS = ('page', 'table', 'row', 'column', 'unit', 'source_unit', 'scope', 'period_type', 'basis', 'restated')
SCALE_UNITS = {D(1): '元', D(1000): '千元', D(10000): '万元', D(1000000): '百万元', D(100000000): '亿元'}
STATEMENT_TABLES = {'is': '合并利润表', 'bs': '合并资产负债表', 'cf': '合并现金流量表'}
PERIOD_TYPES = ('single_quarter', 'cumulative', 'full_year', 'point')
BASES = ('total', 'parent_attributable', 'minority')
RESTATED = ('CURRENT', 'UNCHANGED', 'RESTATED', 'ORIGINAL_BEFORE_RESTATEMENT', 'NOT_CONFIRMED')
PARENT = re.compile(r'^(parent_|adjusted_parent)')
MINORITY = re.compile(r'^nci(_|$)')


def base_key(key):
    return re.sub(r'_(prior|original)$', '', key)


def period_type(fact):
    if fact.get('type') == 'stock':
        return 'point'
    suffix = str(fact.get('period', ''))[4:]
    if re.fullmatch(r'Q[1-4]', suffix):
        return 'single_quarter'
    return {'FY': 'full_year', 'H1': 'cumulative', '9M': 'cumulative'}.get(suffix)


def basis(key):
    key = base_key(key)
    if PARENT.match(key):
        return 'parent_attributable'
    if MINORITY.match(key):
        return 'minority'
    return 'total'


def column(key, fact):
    prior = key.endswith(('_prior', '_original'))
    if fact.get('type') == 'stock':
        return '期初/上年末' if prior else '期末'
    if key.endswith('_original'):
        return '上年同期（调整前）'
    return '上年同期' if prior else '本期'


def source_unit(fact):
    if fact.get('classification') == 'DERIVED':
        return '元'
    cells = fact.get('source_cells') or []
    if not cells:
        return None
    return SCALE_UNITS.get(D(str(cells[0].get('unit_scale', '1'))))


def restated(key, fact, ledger):
    version = fact.get('disclosure_version')
    if version == 'restated':
        return 'RESTATED'
    if version == 'original_before_restatement':
        return 'ORIGINAL_BEFORE_RESTATEMENT'
    if not key.endswith('_prior'):
        return 'CURRENT'
    rule = (ledger.get('comparison_basis') or {}).get(base_key(key)) or {}
    if rule.get('status') == 'unchanged':
        return 'UNCHANGED'
    # Without a review requirement the same-report comparative is the as-printed 上年同期 column.
    return 'NOT_CONFIRMED' if ledger.get('issuer', {}).get('restatement_review_required') else 'UNCHANGED'


def annotate(ledger):
    """Fill the derivable fields; never invent a table title or page that the extractor did not see."""
    ledger.setdefault('issuer', {})['fact_schema'] = SCHEMA
    for key, fact in ledger.get('facts', {}).items():
        if fact.get('classification') == 'DERIVED':
            fact.setdefault('table', '计算值（' + str((fact.get('derivation') or {}).get('operation', '')) + '）')
            fact.setdefault('table_title_basis', 'DERIVED_FROM_LEDGER_FACTS')
        row = fact.get('printed_row') or fact.get('source_row_label') or fact.get('label')
        if row:
            fact.setdefault('row', row)
        fact.setdefault('column', column(key, fact))
        unit = source_unit(fact)
        if unit:
            fact.setdefault('source_unit', unit)
        kind = period_type(fact)
        if kind:
            fact.setdefault('period_type', kind)
        fact.setdefault('basis', basis(key))
        fact['restated'] = restated(key, fact, ledger)
    return ledger


def missing(fact):
    out = [f for f in FIELDS if fact.get(f) in (None, '')]
    if fact.get('period_type') not in (None, *PERIOD_TYPES):
        out.append('period_type')
    if fact.get('basis') not in (None, *BASES):
        out.append('basis')
    if fact.get('restated') not in (None, *RESTATED):
        out.append('restated')
    if fact.get('unit') not in (None, '元'):
        out.append('unit')
    if fact.get('scope') not in (None, 'consolidated', 'parent'):
        out.append('scope')
    return out


def require(ledger):
    """Refuse to compile a current-schema ledger with any fact lacking one of the eight fields."""
    if ledger.get('issuer', {}).get('fact_schema') != SCHEMA:
        return  # legacy ledger: read-compatible, fields not required
    bad = []
    for key, fact in sorted(ledger.get('facts', {}).items()):
        gaps = missing(fact)
        if type(fact.get('page')) is not int or fact.get('page', 0) < 1:
            gaps.append('page')
        if fact.get('restated') and fact['restated'] != restated(key, fact, ledger):
            gaps.append('restated')
        if gaps:
            bad.append(key + ':' + ','.join(sorted(set(gaps))))
    if bad:
        raise ValueError('LEDGER_FACT_FIELDS_MISSING ' + ' '.join(bad[:12]) + (' …' if len(bad) > 12 else ''))
