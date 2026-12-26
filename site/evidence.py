"""Read catalog sources. Legacy page-ledgers stay separate from source-cell certification."""
import json
from pathlib import Path
import sys
from decimal import Decimal as D

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/ashare-financial-storytelling/tools'))
from comparison_basis import require_pair
from research_capabilities import periods, sector_of, fact_ok, real_estate_signals
from sector_analysis import MODELS, evaluate, QUALITY, GROSS


def load(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))


def legacy(row):
    path = row['legacy_ledger']
    data = load(path)
    code = row['code']
    if 'document' in data:
        doc = data['document']
        if doc['ticker'].split('.')[0] != code or doc['period_key'] != row['period']:
            raise ValueError('Wrong optical source')
        return {k: dict(f, yuan=f['amount'], type=f['kind']) for k, f in data['facts'].items()
                if f.get('status') == 'reported' and 'amount' in f}
    if row['period'] != '2026H1':
        raise ValueError('V10 covers 2026H1 only')
    extra = data[code]
    raw = {}
    base = ROOT / 'research/rebuild-v10/input-ledgers' / (code + '.json')
    if base.exists():
        source = load(base)
        if source['ticker'].split('.')[0] != code:
            raise ValueError('Wrong V10 source')
        raw.update(source['facts'])
    for k, f in extra.items():
        if isinstance(f, dict) and f.get('unit') != '%':
            period = '2025H1' if k.endswith('_prior') else '2026H1'
            raw[k] = dict(f, yuan=f['val'], period=f.get('period', period), scope='consolidated')
    return {k: dict(f, type='flow') for k, f in raw.items() if f.get('status', 'DISCLOSED') == 'DISCLOSED'}


# Earlier page-ledgers predate canonical spelling. No parent-profit substitution.
ALIASES = {'rev': ('revenue',), 'net_profit': ('consolidated_net_profit', 'net_consolidated', 'consolidated_ni'),
           'cfo': ('cash_cfo',), 'cash_capex': ('capex_cash',), 'parent_net': ('parent_ni', 'parent_profit'),
           'adjusted_parent': ('reg_ni', 'parent_profit_adjusted'), 'fin_interest_income': ('interest_in',),
           'fin_interest_expense': ('interest_out',), 'insurance_revenue': ('service_revenue',),
           'insurance_expense': ('service_cost',)}


def compile_row(row):
    code, period = row['code'], row['period']
    old = 'legacy_ledger' in row
    if old:
        ledger = dict(issuer=dict(code=code, fiscal_period=period, industry=row['industry']),
                      facts=legacy(row))
    else:
        folder = row.get('source_publication') or ('research/issuers/' + code + ('/' + period if row.get('parent_href') else ''))
        ledger = load(Path(folder) / 'source-ledger.json')
    issuer = ledger['issuer']
    basis = periods(issuer)
    if not basis or issuer['code'] != code or period != issuer['fiscal_period']:
        raise ValueError('Catalog / ledger identity mismatch ' + row['href'])
    facts = ledger['facts']
    sector = sector_of(ledger)
    if old and sector == 'unknown' and row['industry'] in ('光通信', '软件', '消费', '制造'):
        sector = 'industrial'
    if sector == 'industrial' and real_estate_signals(ledger):
        raise ValueError('Developer model needs review')
    models = MODELS[sector]
    if row.get('finance_subsidiary'):
        models = (QUALITY, GROSS)
    used = {}

    def read(key, prior):
        k = next((x for x in (key, *ALIASES.get(key, ())) if x in facts), key)
        name = k + ('_prior' if prior else '')
        f = facts.get(name, {})
        expected = basis['flow_prior' if prior else 'flow_current']
        if f.get('period') != expected or f.get('type') != 'flow' or f.get('scope') != 'consolidated':
            return None
        if not old:
            if f.get('unit') != '元' or f.get('currency') != 'CNY' or f.get('classification') != 'DISCLOSED':
                return None
            if f.get('extraction') and not fact_ok(facts, name, 'flow', expected):
                return None
        if prior:
            try:
                require_pair(ledger, k, name)
            except ValueError:
                return None
        amount = D(str(f['yuan']))
        if not amount.is_finite() or type(f.get('page')) is not int or f['page'] < 1:
            return None
        # The older CAS25 ledger retains the statement's negative expense.
        if k == 'service_cost':
            if amount > 0:
                raise ValueError('Expected signed service cost')
            amount = -amount
        used[name] = f['page']
        return amount, f['page']

    cards = []
    for model in models:
        used.clear()
        test = evaluate(model, read)
        if 'current' in test:
            test['source'] = dict(used)
            cards.append(test)
    gross = next((card for card in cards if card['id'] == 'gross'), None)
    if gross and ledger.get('segments') and ledger.get('income_partition'):
        from analysis_workbook import Book, segments
        from research_capabilities import partition_evidence
        book = Book(ledger)
        part = segments(book)
        if part and part['current_reconciled'] and partition_evidence(ledger)[0]:
            values = []
            for seg in part['rows']:
                rev, cost = seg['rev_key'], seg['cost_key']
                values.append(dict(label=seg['label'], revenue=str(book.flow(rev)),
                                   cost=str(book.flow(cost)), gross=seg['gp_yuan'], change=seg.get('gp_delta_yuan'),
                                   pages=[book.page(rev), book.page(cost)]))
                if seg.get('gp_delta_yuan') is not None:
                    a, b = book.flow(rev, True), book.flow(cost, True)
                    values[-1]['previous'] = dict(revenue=str(a), cost=str(b), gross=str(a-b),
                        pages=[book.page(rev+'_prior'), book.page(cost+'_prior')])
            if all(all(r['pages'] + r.get('previous', {}).get('pages', [])) for r in values):
                gross['segments'] = values
    cards.sort(key=lambda t: t['id'] != row.get('lead_test'))
    if not cards:
        raise ValueError('No bound research evidence for ' + row['href'])
    return cards
