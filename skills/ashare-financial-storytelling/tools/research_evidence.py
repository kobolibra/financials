#!/usr/bin/env python3
"""Fail-closed, issuer-independent evidence contract for research conclusions.

A linked formula, a rival hypothesis and a falsifier are necessary conditions for
high-grade research, not sufficient proof of a correct thesis. This validator checks
source/type/period and exact Decimal mathematics; independent financial and art
judgment remain NOT_CHECKED. It never guesses company economics from a code.
"""
from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal as D, InvalidOperation
from pathlib import Path

import research_capabilities as rc
from comparison_basis import require_pair
from coverage_review import check_dependencies

SCHEMA = 'financials.research_evidence.v1'
FORMULAS = {
    'FLOW_YOY_DELTA': ('flow', 'flow_current', 'flow_prior', True),
    'STOCK_SINCE_YEAR_START': ('stock', 'stock_current', 'stock_prior', True),
    'CURRENT_FLOW_LEVEL': ('flow', 'flow_current', None, False),
    'CURRENT_STOCK_LEVEL': ('stock', 'stock_current', None, False),
}
STATUSES = ('OBSERVATION', 'ACCOUNTING_ATTRIBUTION', 'HYPOTHESIS')
HAND_TYPED = re.compile(r'[0-9]+\.[0-9]+\s*(?:亿|万元|%|百分点)')
PERIOD_ORDER = {'Q1': 1, 'H1': 2, '9M': 3, 'FY': 4}


def _number(value, label):
    try:
        n = D(str(value))
        if not n.is_finite():
            raise ValueError('not finite')
        return n
    except (InvalidOperation, ValueError, TypeError) as e:
        raise ValueError('RESEARCH_NONFINITE_NUMBER ' + label) from e


def _future_period(cur, candidate):
    m = re.fullmatch(r'(20[0-9]{2})(Q1|H1|9M|FY)', str(candidate))
    now = re.fullmatch(r'(20[0-9]{2})(Q1|H1|9M|FY)', str(cur))
    return bool(m and now and (int(m[1]), PERIOD_ORDER[m[2]]) > (int(now[1]), PERIOD_ORDER[now[2]]))


def _fact(ledger, key, kind, allowed_periods, issue):
    f = ledger.get('facts', {}).get(key)
    if not isinstance(f, dict):
        raise ValueError('RESEARCH_FACT_MISSING ' + issue + ':' + key)
    if (f.get('type') != kind or f.get('period') not in allowed_periods
            or f.get('scope') != 'consolidated' or f.get('currency') != 'CNY'
            or f.get('unit') != '元'
            or f.get('classification') not in ('DISCLOSED', 'DERIVED')):
        raise ValueError('RESEARCH_FACT_BASIS_MISMATCH ' + issue + ':' + key)
    if f['classification'] == 'DISCLOSED' and not f.get('source_cells'):
        raise ValueError('RESEARCH_FACT_WITHOUT_SOURCE_CELL ' + issue + ':' + key)
    if f['classification'] == 'DERIVED' and not f.get('derivation'):
        raise ValueError('RESEARCH_DERIVATION_WITHOUT_PROOF ' + issue + ':' + key)
    return _number(f.get('yuan'), key), f['period']


def evaluate_calculation(ledger, calc):
    if not isinstance(calc, dict):
        raise ValueError('RESEARCH_CALC_RECORD_INVALID')
    ident = str(calc.get('id') or '')
    if not re.fullmatch('[a-z][a-z0-9_-]*', ident):
        raise ValueError('RESEARCH_CALC_ID_INVALID')
    kind = calc.get('type')
    spec = FORMULAS.get(kind)
    if not spec:
        raise ValueError('RESEARCH_CALC_TYPE_UNSUPPORTED ' + str(kind))
    basis = rc.periods(ledger.get('issuer', {}))
    if basis is None:
        raise ValueError('RESEARCH_UNVERIFIED_PERIOD_BASIS')
    ftype, current, previous, contrast = spec
    periods = {basis[current]} | ({basis[previous]} if previous else set())
    terms = calc.get('terms')
    if not isinstance(terms, list) or not terms:
        raise ValueError('RESEARCH_CALC_EMPTY ' + ident)
    used, visited = set(), set()
    paired = {}  # base accounting fact -> {'current': Decimal factor, 'prior': Decimal factor}
    total = D(0)
    for term in terms:
        if not isinstance(term, list) or len(term) != 2 or not isinstance(term[0], str):
            raise ValueError('RESEARCH_CALC_TERM_INVALID ' + ident)
        key, coeff = term
        if key in used:
            raise ValueError('RESEARCH_DUPLICATE_CALC_FACT ' + ident + ':' + key)
        used.add(key)
        factor = _number(coeff, ident + ':factor')
        if not factor:
            raise ValueError('RESEARCH_ZERO_FACTOR ' + ident + ':' + key)
        v, period = _fact(ledger, key, ftype, periods, ident)
        if contrast:
            # A legal Y/Y or year-opening delta is a difference between *the same*
            # accounting facts. Merely mentioning two different periods is not enough.
            side = 'prior' if key.endswith('_prior') else 'current'
            expected_period = basis[previous if side == 'prior' else current]
            if period != expected_period:
                raise ValueError('RESEARCH_CALC_COMPARATIVE_SIDE_MISMATCH ' + ident + ':' + key)
            base = key[:-6] if side == 'prior' else key
            if not base:
                raise ValueError('RESEARCH_CALC_UNPAIRED_ACCOUNTING_FACT ' + ident + ':' + key)
            paired.setdefault(base, {})[side] = factor
        total += v * factor
        visited.add(period)
    if visited != periods:
        raise ValueError('RESEARCH_CALC_CROSS_PERIOD_INCOMPLETE ' + ident)
    if contrast:
        for base, sides in paired.items():
            if base in ('credit_impairment','asset_impairment') and ledger['issuer'].get('statement_format')=='bank':
                from analysis_workbook import bank_loss_sign
                sides = {side: value * bank_loss_sign(ledger['facts'], base + ('_prior' if side=='prior' else ''))
                         for side, value in sides.items()}
            if (set(sides) != {'current', 'prior'}
                    or sides['current'] != -sides['prior']):
                raise ValueError('RESEARCH_CALC_UNPAIRED_ACCOUNTING_FACT ' + ident + ':' + base)
            require_pair(ledger, base, base + '_prior')
    reported = _number(calc.get('expected_yuan'), ident + ':expected_yuan')
    if total != reported:
        raise ValueError('RESEARCH_CALC_NOT_EXACT_YUAN ' + ident)
    return {'id': ident, 'basis': kind, 'exact_yuan': str(total),
            'source_keys': sorted(used), 'paired_accounting_facts': sorted(paired) if contrast else []}


def _validate_claim(ledger, claim):
    if not isinstance(claim, dict):
        raise ValueError('RESEARCH_THESIS_RECORD_INVALID')
    ident = str(claim.get('id') or '')
    if not re.fullmatch('[a-z][a-z0-9_-]*', ident):
        raise ValueError('RESEARCH_THESIS_ID_INVALID')
    for k in ('question', 'conclusion', 'mechanism', 'strongest_alternative'):
        t = claim.get(k)
        if not isinstance(t, str) or len(t.strip()) < 8:
            raise ValueError('RESEARCH_THESIS_TEXT_REQUIRED ' + ident + ':' + k)
        if HAND_TYPED.search(t):
            raise ValueError('RESEARCH_HAND_TYPED_ROUNDED_NUMBER ' + ident + ':' + k)
    if claim['mechanism'].strip() == claim['strongest_alternative'].strip():
        raise ValueError('RESEARCH_NO_INDEPENDENT_ALTERNATIVE ' + ident)
    if claim.get('evidence_status') not in STATUSES:
        raise ValueError('RESEARCH_EVIDENCE_STATUS_INVALID ' + ident)
    maths = claim.get('calculations')
    if not isinstance(maths, list) or not maths:
        raise ValueError('RESEARCH_MUST_QUANTIFY_MECHANISM ' + ident)
    calculations = [evaluate_calculation(ledger, c) for c in maths]
    ids = [c['id'] for c in calculations]
    if len(ids) != len(set(ids)):
        raise ValueError('RESEARCH_DUPLICATE_CALC_ID ' + ident)
    supporting = claim.get('source_fact_keys')
    if not isinstance(supporting, list) or not supporting or len(set(supporting)) != len(supporting):
        raise ValueError('RESEARCH_SOURCE_REFERENCES_REQUIRED ' + ident)
    math_keys = {k for c in calculations for k in c['source_keys']}
    if not math_keys.issubset(set(supporting)):
        raise ValueError('RESEARCH_CALC_NOT_LINKED_TO_CLAIM ' + ident)
    check_dependencies(ledger, supporting)
    f = ledger['facts']
    basis = rc.periods(ledger.get('issuer', {}))
    if not basis:
        raise ValueError('RESEARCH_UNVERIFIED_PERIOD_BASIS')
    for key in supporting:
        item = f.get(key)
        if not isinstance(item, dict) or not isinstance(item.get('page'), int):
            raise ValueError('RESEARCH_UNVERIFIED_SOURCE_REFERENCE ' + ident + ':' + key)
        if key.endswith('_prior') and ledger['issuer'].get('restatement_review_required'):
            require_pair(ledger, key[:-6], key)
        ftype = item.get('type')
        if ftype not in ('flow', 'stock'):
            raise ValueError('RESEARCH_UNVERIFIED_SOURCE_REFERENCE ' + ident + ':' + key)
        allowed = {basis[ftype + '_current'], basis[ftype + '_prior']}
        if ftype == 'flow':
            columns = ledger.get('issuer', {}).get('flow_columns') or {}
            allowed |= set(columns.values())  # e.g. 9M statement separately discloses 2026Q3/2025Q3
            if item.get('period') not in {basis['flow_current'], basis['flow_prior']}:
                if columns.get(item.get('source_column')) != item.get('period'):
                    raise ValueError('RESEARCH_EXTRA_FLOW_COLUMN_NOT_DECLARED ' + ident + ':' + key)
        _fact(ledger, key, ftype, allowed, ident)
    discriminator = claim.get('discriminating_evidence')
    if not isinstance(discriminator, dict):
        raise ValueError('RESEARCH_DISCRIMINATOR_REQUIRED ' + ident)
    state = discriminator.get('status')
    if state == 'SOURCE_FACTS':
        distinguishing = discriminator.get('source_fact_keys')
        if not isinstance(distinguishing, list) or not distinguishing:
            raise ValueError('RESEARCH_DISCRIMINATOR_FACTS_REQUIRED ' + ident)
        if not set(distinguishing).issubset(set(supporting)):
            raise ValueError('RESEARCH_DISCRIMINATOR_NOT_LINKED ' + ident)
    elif state == 'NOT_DISCLOSED':
        why = discriminator.get('limitation')
        if not isinstance(why, str) or len(why.strip()) < 8:
            raise ValueError('RESEARCH_SOURCE_LIMITATION_REQUIRED ' + ident)
    else:
        raise ValueError('RESEARCH_DISCRIMINATOR_STATUS_INVALID ' + ident)
    next_test = claim.get('next_disclosure_test')
    if not isinstance(next_test, dict) or not _future_period(ledger['issuer']['fiscal_period'], next_test.get('period')):
        raise ValueError('RESEARCH_NEXT_TEST_NOT_FUTURE ' + ident)
    for k in ('metric', 'falsifies_when'):
        if not isinstance(next_test.get(k), str) or len(next_test[k].strip()) < 8:
            raise ValueError('RESEARCH_FALSIFIER_UNSPECIFIED ' + ident + ':' + k)
    return {'id': ident, 'evidence_status': claim['evidence_status'], 'calculations': calculations,
            'discriminator_status': state, 'future_test_period': next_test['period'],
            'needs_independent_financial_judgment': True}


def validate_editorial_selection(ledger, brief, *, required=False, figures=None):
    """Check the research decision's bindings while leaving its merit to readers."""
    selection = brief.get('editorial_selection', {})
    if not isinstance(selection, dict):
        raise ValueError('EDITORIAL_SELECTION_OBJECT_REQUIRED')
    if selection.get('version') != 2:
        if required or 'version' in selection:
            raise ValueError('EDITORIAL_SELECTION_V2_REQUIRED')
        return None

    candidates = selection.get('candidates')
    if not isinstance(candidates, list) or len(candidates) < 2:
        raise ValueError('EDITORIAL_SELECTION_NEEDS_COMPETING_QUESTIONS')
    facts = ledger['facts']
    questions = set()
    selected = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError('EDITORIAL_CANDIDATE_OBJECT_REQUIRED')
        question = candidate.get('question')
        rationale = candidate.get('rationale')
        if not isinstance(question, str) or not question.strip() or not isinstance(rationale, str) or not rationale.strip():
            raise ValueError('EDITORIAL_CANDIDATE_NEEDS_QUESTION_AND_REASON')
        normalized = re.sub(r'[\W_]+', '', question).casefold()
        if not normalized or normalized in questions:
            raise ValueError('EDITORIAL_CANDIDATE_DUPLICATE_QUESTION')
        questions.add(normalized)
        decision = candidate.get('decision')
        if decision not in ('lead', 'support', 'defer'):
            raise ValueError('EDITORIAL_CANDIDATE_INVALID_DECISION')
        keys = candidate.get('source_fact_keys')
        if not isinstance(keys, list) or any(not isinstance(key, str) or key not in facts for key in keys):
            raise ValueError('EDITORIAL_CANDIDATE_UNKNOWN_SOURCE_FACTS')
        if decision != 'defer' and not keys:
            raise ValueError('EDITORIAL_CANDIDATE_NEEDS_SOURCE_FACTS')
        if decision == 'lead':
            selected.append(set(keys))
    thesis = next((t for t in brief['theses'] if t['id'] == selection.get('lead_thesis_id')), None)
    if len(selected) != 1 or not thesis or not selected[0].intersection(thesis['source_fact_keys']):
        raise ValueError('EDITORIAL_LEAD_MUST_LINK_TO_SOURCE_BACKED_THESIS')
    exhibit = selection.get('lead_exhibit')
    fields = ('answer', 'alternative', 'tradeoff')
    if not isinstance(exhibit, dict) or any(
            not isinstance(exhibit.get(key), str) or not exhibit[key].strip() for key in fields):
        raise ValueError('EDITORIAL_EXHIBIT_NEEDS_ANSWER_AND_DESIGN_TRADEOFF')
    figure_id = exhibit.get('figure_id')
    if 'figure_id' not in exhibit or (figure_id is not None and (
            not isinstance(figure_id, str) or not figure_id.strip())):
        raise ValueError('EDITORIAL_EXHIBIT_INVALID_FIGURE_ID')
    if figures is not None and figure_id is not None and not any(
            isinstance(f, dict) and f.get('id') == figure_id for f in figures):
        raise ValueError('EDITORIAL_EXHIBIT_NOT_IN_PUBLICATION')
    if figures is not None and ledger.get('issuer', {}).get('analysis_workbook_version') == 2:
        import analysis_workbook as aw
        aw.validate_questions(ledger, brief, aw.build(ledger), figures)
    if figures is not None and ledger.get('issuer', {}).get('research_contract'):
        from research_depth import validate_argument
        validate_argument(ledger, brief, figures)
    return selection


def _unfinished(value, path='brief'):
    """Template or workbook-draft placeholders must never validate as research."""
    if isinstance(value, str):
        if 'TODO' in value:
            raise ValueError('RESEARCH_BRIEF_CONTAINS_TODO ' + path)
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in ('machine_lead', 'competing_explanations', 'pages_to_read'):
                _unfinished(v, path + '.' + str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _unfinished(v, f'{path}[{i}]')


def validate(ledger, brief):
    if not isinstance(brief, dict) or not isinstance(ledger, dict):
        raise ValueError('RESEARCH_BRIEF_OBJECT_REQUIRED')
    _unfinished(brief)
    if brief.get('schema') != SCHEMA:
        raise ValueError('RESEARCH_BRIEF_SCHEMA_INVALID')
    issuer = ledger.get('issuer', {})
    source = ledger.get('source', {})
    if (not re.fullmatch('[0-9]{6}', str(issuer.get('code') or ''))
            or not re.fullmatch('[0-9a-f]{64}', str(source.get('original_bytes_sha256') or ''))
            or brief.get('issuer') != issuer.get('code')
            or brief.get('fiscal_period') != issuer.get('fiscal_period')
            or brief.get('source_pdf_sha256') != source.get('original_bytes_sha256')):
        raise ValueError('RESEARCH_BRIEF_WRONG_ISSUER_PERIOD_OR_SOURCE_SHA')
    if brief.get('sector_route') != rc.sector_of(ledger):
        raise ValueError('RESEARCH_BRIEF_SECTOR_ROUTE_MISMATCH')
    claims = brief.get('theses')
    if not isinstance(claims, list) or not claims:
        raise ValueError('RESEARCH_BRIEF_NEEDS_SOURCE_LINKED_THESES')
    reviewed = [_validate_claim(ledger, c) for c in claims]
    if len({r['id'] for r in reviewed}) != len(reviewed):
        raise ValueError('RESEARCH_DUPLICATE_THESIS_ID')
    validate_editorial_selection(ledger, brief, required=issuer.get("editorial_selection_version") == 2)
    workbook = None
    if 'analysis_workbook_version' in issuer:
        if issuer['analysis_workbook_version'] not in (1, 2):
            raise ValueError('UNSUPPORTED_WORKBOOK_VERSION')
        # New dossiers: every HIGH-materiality machine lead is answered, supported or consciously deferred.
        import analysis_workbook
        workbook = analysis_workbook.validate_review(ledger, brief)
        if issuer.get('research_contract'):
            from research_depth import validate_argument, verify_source
            verify_source(ledger)
            workbook['argument'] = validate_argument(ledger, brief)
    return {'schema': 'financials.research_evidence_review.v1',
            'workbook_review': workbook or 'NOT_REQUIRED_LEGACY_DOSSIER',
            'status': 'PASS_MACHINE_SOURCE_MATH_AND_STRUCTURAL_EVIDENCE_ONLY',
            'issuer': brief['issuer'], 'fiscal_period': brief['fiscal_period'],
            'source_pdf_sha256': brief['source_pdf_sha256'], 'theses': reviewed,
            'professional_causal_inference': 'NOT_CHECKED',
            'independent_financial_reviewer': 'NOT_CHECKED',
            'independent_visual_editor': 'NOT_CHECKED',
            'release_authorization': 'NOT_GRANTED_BY_THIS_GATE'}


def validate_file(ledger, path):
    if not Path(path).is_file():
        raise ValueError('RESEARCH_BRIEF_REQUIRED ' + str(path))
    return validate(ledger, json.loads(Path(path).read_text()))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--code', required=True)
    p.add_argument('--period')
    p.add_argument('--brief')
    p.add_argument('--out')
    a = p.parse_args(argv)
    import fin_intake as fi
    base = fi.folder(a.code, a.period)
    ledger = json.loads((base / 'source-ledger.json').read_text())
    try:
        result = validate_file(ledger, a.brief or base / 'research-brief.json')
    except (ValueError, KeyError) as e:
        print('RESEARCH_BRIEF_NOT_READY', str(e))
        return 1
    content = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if a.out:
        Path(a.out).write_text(content)
    print('RESEARCH_BRIEF_MACHINE_EVIDENCE_PASS', result['issuer'], result['fiscal_period'],
          'independent review', result['independent_financial_reviewer'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
