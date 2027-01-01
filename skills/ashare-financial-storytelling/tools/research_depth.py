"""Source checks shared by brief, apply and publication for new dossiers."""
import hashlib
import re

from comparison_basis import require_pair


def bind_note_sources(ledger, notes, digest):
    """Never attribute a reused or foreign note cell to the current source."""
    if digest!=ledger['source']['original_bytes_sha256'] or digest!=ledger['issuer'].get('filing_sha256'):
        raise ValueError('NOTE_PDF_DRIFT')
    for key,f in notes.items():
        if f.get('classification')!='DISCLOSED':
            continue
        if not f.get('source_cells') or not f.get('page') or f.get('source_sha256',digest)!=digest:
            raise ValueError('NOTE_CELL_DRIFT '+key)
        f['source_sha256']=digest
    ledger['issuer']['note_binding_version']=1


def verify_statements(ledger, doc):
    import fin_intake as fi
    import statement_extract as se
    from comparison_basis import verify_comparatives
    issuer = ledger['issuer']
    if issuer.get('filing_sha256') != ledger['source']['original_bytes_sha256']:
        raise ValueError('SOURCE_BINDING_DRIFT')
    if issuer.get('table_evidence_version') or 'table_evidence' in ledger:
        from table_evidence import collect
        if collect(doc,ledger)!=ledger.get('table_evidence'):
            raise ValueError('TABLE_EVIDENCE_DRIFT')
    from source_review import replay as verify_source_map
    verify_source_map(doc,ledger)
    verify_comparatives(ledger, doc, fi.rows_on_page, fi.squash)
    result = se.extract(doc, fi.rows_on_page, fi.squash, open_financing_rows=issuer.get("open_financing_rows_version") == 1,
                        strict_joint_lanes=issuer.get("note_binding_version") == 1)
    if 'futures' in (result['format'],issuer.get('statement_format')) and result['format']!=issuer.get('statement_format'):
        raise ValueError('FUTURES_SOURCE_FORMAT_DRIFT')
    if ledger.get('financial_scope'):
        from financial_scope import verify
        if result['format']!=issuer['statement_format']:
            raise ValueError('FINANCIAL_FORMAT_DRIFT')
        verify(ledger,doc)
    if result['format']=='futures':
        from futures_candidate import note_rows, note_facts
        if note_rows(doc,ledger)!=ledger.get('futures_notes'):
            raise ValueError('FUTURES_NOTE_DRIFT')
        for k,v in note_facts(ledger,ledger['futures_notes']).items():
            if ledger['facts'].get(k)!=v:
                raise ValueError('FUTURES_NOTE_FACT_DRIFT '+k)
    ok, bad = se.identities(result)
    if bad or any('尾差' in line for line in ok):
        raise ValueError('STATEMENT_RESIDUAL_REQUIRES_REVIEW')
    replay = se.to_ledger_facts(result, issuer)
    import notes_extract as ne
    notes, _, _, report = ne.extract_notes(doc, fi.rows_on_page, fi.squash, se.unit_of, se.norm, replay)
    if ledger.get('segment_conflicts') != report.get('segment_conflicts'):
        raise ValueError('SEGMENT_CONFLICT_EVIDENCE_DRIFT')
    if result['format'] == 'bank':
        notes.update(ne.bank_average_balances(doc, fi.rows_on_page, fi.squash, replay))
    notes.update(ne.quarterly_key_figures(doc, fi.rows_on_page, fi.squash, se.unit_of, replay))
    if issuer.get('note_binding_version')==1:
        bind_note_sources(ledger,notes,issuer['filing_sha256'])
    for key, fact in notes.items():
        # A later optional note capability cannot require an additional fact
        # from a sealed historical ledger. Existing keys remain exactly checked.
        if (issuer.get('note_binding_version') != 1 and key in ('selling_payroll','selling_payroll_prior')
                and key not in ledger['facts']):
            continue
        replay.setdefault(key, fact)
    for key, fact in replay.items():
        if se.predates_key(ledger, key):
            continue
        observed = ledger['facts'].get(key, {})
        if not se.replay_matches(ledger, fact, observed):
            if key == 'q3_rev':
                raise ValueError('OFFLINE_QUARTER_REVENUE_SOURCE_COLUMN_DRIFT')
            raise ValueError('OFFLINE_CANONICAL_SOURCE_COLUMN_DRIFT ' + key)
    for key, fact in ledger['facts'].items():
        if fact.get('extraction') == 'STATEMENT_EXTRACT_CANON_V1' and key not in replay:
            raise ValueError('UNRECOGNIZED_STATEMENT_FACT ' + key)


def verify_source(ledger):
    import fin_intake as fi
    source = ledger['source']
    path = (fi.ROOT / source['source_path']).resolve()
    path.relative_to(fi.ROOT.resolve())
    if hashlib.sha256(path.read_bytes()).hexdigest() != source['original_bytes_sha256']:
        raise ValueError('SOURCE_BINDING_DRIFT')
    with fi.pymupdf().open(path) as doc:
        verify_statements(ledger, doc)


# Conservative guard for categorical prose in primary-filing research. It
# cannot decide whether an economic hypothesis is true or the rival strongest.
CAUSAL = re.compile(r'(?:需求|价格|销量|涨价|降价|备货|去库存|压货|回款|提价|降本|产品结构|汇率).{0,12}'
                    r'(?:导致|拉动|驱动|带动|促使|造成|证明)|'
                    r'(?:源于|归因于|得益于|证明|表明|说明).{0,10}(?:需求|价格|销量|涨价|备货|压货|去库存|提价|产品结构|汇率)|'
                    r'(?:高于|低于|跑赢|领先|落后于)同业|估值(?:偏高|偏低|低估|高估)')


def check_story(value):
    if isinstance(value, dict):
        for item in value.values():
            check_story(item)
    elif isinstance(value, list):
        for item in value:
            check_story(item)
    elif isinstance(value, str):
        for clause in re.split('[，。；！？]', value):
            match = CAUSAL.search(clause)
            if match and not re.search('可能|假设|尚不能|无法|不能|未能|若|公司称|管理层认为', clause[:match.end()]):
                raise ValueError('RESEARCH_UNSUPPORTED_INFERENCE ' + match.group())


def validate_argument(ledger, brief, figures=None):
    """Only compare independent, audited expressions. A threshold is an
    observed baseline, not a freehand forecast or an untyped percentage."""
    selection = brief['editorial_selection']
    lead = next(t for t in brief['theses'] if t['id'] == selection['lead_thesis_id'])
    for t in brief['theses']:
        check_story([t['conclusion'], t['mechanism']])
        for key in t['source_fact_keys']:
            if key.endswith('_prior'):
                require_pair(ledger, key[:-6], key)
            if ledger['facts'][key].get('disclosure_version') == 'original_before_restatement':
                raise ValueError('RESEARCH_ARCHIVE_IN_CURRENT_THESIS')
    check_story(brief['question_review'])
    check_questions(ledger, brief)
    calcs = {c['id']: c for c in lead['calculations']}
    argument = lead.get('argument') or {}
    driver, rival = (calcs.get(argument.get(k)) for k in ('driver', 'rival'))
    if not driver or not rival:
        raise ValueError('RESEARCH_NEEDS_DRIVER_AND_RIVAL')

    def keys(calc):
        return {key for key, _ in calc['terms']}

    def measures(calc):
        return {k.removesuffix('_prior') for k in keys(calc)}

    if not measures(rival) - measures(driver):
        raise ValueError('RESEARCH_RIVAL_REUSES_DRIVER')
    evidence = lead['discriminating_evidence']
    if (evidence['status'] != 'SOURCE_FACTS'
            or not set(evidence['source_fact_keys']).intersection(keys(rival) - keys(driver))):
        raise ValueError('RESEARCH_RIVAL_NEEDS_DISCRIMINATING_CELLS')
    test = lead['next_disclosure_test']
    baseline = calcs.get(test.get('baseline_calc'))
    if (not baseline or test.get('operator') not in ('LT', 'LE', 'GT', 'GE')
            or not measures(baseline).intersection(measures(driver) | measures(rival))
            or test['period'][4:] != ledger['issuer']['fiscal_period'][4:] and
            not test.get('period_alignment')):
        raise ValueError('RESEARCH_FALSIFIER_NEEDS_COMPARABLE_BASELINE')
    if brief['question_review']['Q8'].get('thesis_id') != lead['id']:
        raise ValueError('RESEARCH_Q8_MUST_TEST_LEAD')
    if figures is not None:
        from source_publication import cited
        ident = selection['lead_exhibit']['figure_id']
        if len(figures) < 2 or figures[1]['id'] != ident:
            raise ValueError('RESEARCH_LEAD_EXHIBIT_ORDER')
        fig = dict(figures[1])
        if fig['family'] not in ('income', 'income_flow_v3'):
            fig.pop('facts', None)
        if not (keys(driver) <= set(cited(fig)) or keys(rival) <= set(cited(fig))):
            raise ValueError('RESEARCH_LEAD_EXHIBIT_OPERANDS')
    return dict(driver_yuan=driver['expected_yuan'], rival_yuan=rival['expected_yuan'],
                baseline_yuan=baseline['expected_yuan'], operator=test['operator'],
                pages=sorted({ledger['facts'][k]['page'] for k in keys(driver) | keys(rival)}))


def check_questions(ledger, brief):
    from analysis_workbook import DEBT, OPERATING_ASSETS, OPERATING_LIABILITIES
    # Reject unrelated filler such as revenue used to "answer" every question.
    industrial = {
        'Q4': {'adjusted_parent', 'investment_income', 'asset_disposal', 'fair_value',
               'other_income', 'credit_impairment', 'asset_impairment', 'net_profit', 'cfo'},
        'Q5': {'cfo', 'sales_cash', 'purchase_cash', 'op_inflow', 'op_outflow'},
        'Q6': {'cash_capex', 'operating_ar_change', 'operating_ap_change', 'inventory_release'}
              | {k for k, _ in OPERATING_ASSETS + OPERATING_LIABILITIES},
        'Q7': {'assets', 'equity', 'liabilities', 'borrow_cash', 'cff', 'debt_repay',
               'money_funds', 'cash_close'} | {k for k, _ in DEBT},
    }
    bank = {'Q1': {'nii', 'fee_net'}, 'Q4': {'credit_impairment', 'loans'},
            'Q5': {'nii', 'fin_interest_expense', 'fin_interest_income', 'average_earning_assets'},
            'Q6': {'loans', 'deposits'}, 'Q7': {'equity', 'capital_adequacy', 'risk_weighted_assets'}}
    anchors_by_sector = {'bank':bank,'industrial':industrial}
    if brief['sector_route'] in ('trust','financial_group','securities','futures'):
        if brief['sector_route']=='futures':
            from futures_candidate import QUESTIONS as questions
        else:
            from financial_scope import questions as scope_questions
            questions=scope_questions(ledger)
        for i,(_,keys) in enumerate(questions,1):
            row=brief['question_review'][f'Q{i}']
            if row['decision']=='C' or not set(keys)<=set(row['source_fact_keys']):
                raise ValueError(brief['sector_route'].upper()+'_QUESTION_BASIS')
        return
    for qid, anchors in anchors_by_sector[brief['sector_route']].items():
        row = brief['question_review'][qid]
        if row['decision'] != 'C' and not anchors.intersection(row['source_fact_keys']):
            raise ValueError('RESEARCH_UNRELATED_QUESTION_EVIDENCE ' + qid)
