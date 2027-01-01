"""Transactional, single-input delivery. No catalog writes, draft imports or review forms."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import traceback

import analysis_workbook
import fin_intake as fi
from delivery_source import bind, triage


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def clean_root(root, args):
    target = (fi.ROOT / root).resolve()
    if fi.ROOT / 'work' not in target.parents or target.exists() and any(target.iterdir()):
        raise ValueError('DELIVERY_REQUIRES_EMPTY_WORK_ROOT')
    if any((args.name, args.code, args.short)):
        raise ValueError('DELIVERY_PDF_IDENTITY_ONLY')
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
        raise ValueError('DELIVERY_REQUIRES_ASSERTIONS')


EXIT_DELIVERED, EXIT_BLOCKED, EXIT_CRASHED = 0, 2, 3
RECEIPT = 'delivery-receipt.json'
CODE = re.compile(r"^\[?'?([A-Z][A-Z0-9_]{3,})")


def classify(error):
    """A gate that refuses with a reason code is a block; anything else is a program crash."""
    if isinstance(error, SystemExit):
        message = error.code if isinstance(error.code, str) else ''
    elif isinstance(error, ValueError):
        message = str(error)
    else:
        message = ''
    match = CODE.match(message.strip())
    if not match:
        return 'CRASHED', []
    codes = re.findall(r"'([A-Z][A-Z0-9_]{3,})'", message) if message.lstrip().startswith('[') else [match.group(1)]
    return 'BLOCKED', codes


def guarded(root, run, *, formal=False):
    """Run one delivery and always leave ``<root>/delivery-receipt.json``.

    Exit 0 = delivered, 2 = a gate blocked it with reason codes (correct refusal), 3 = crash, 4 = formal candidate pending review.
    """
    root = fi.ROOT / root
    receipt = {'schema': 'financials.delivery_receipt.v1'}
    try:
        base = run()
        receipt.update(status='DELIVERED', exit_code=EXIT_DELIVERED, dossier=str(base) if base else None,
                       publication_authorized=False)
        if formal:
            if not isinstance(base,Path) or len(list((base/'formal').glob('*/*/report.html'))) != 1:
                raise ValueError('FORMAL_ARTIFACT_REQUIRED')
            from autonomous_editorial_audit import audit_dossier
            candidate, = (base/'formal').glob('*/*')
            html = candidate/'report.html'
            from review_packet import prepare
            prepare(fi.ROOT,candidate)
            audit = audit_dossier(fi.ROOT, candidate.resolve(), html.resolve(), strict=True)
            write(candidate/'initial-strict.json', audit)
            receipt.update(status='FORMAL_CANDIDATE_PENDING_REVIEW', exit_code=4,
                           dossier=str(candidate), generated=True, strict_issues=audit['issues'],
                           binding=audit['review_binding'], independent_review='NOT_CHECKED')
    except (SystemExit, Exception) as error:
        if isinstance(error, SystemExit) and not isinstance(error.code, str):
            raise  # argparse usage errors keep their own exit code
        status, codes = classify(error)
        tail = traceback.format_exception(type(error), error, error.__traceback__)[-3:]
        receipt.update(status=status, exit_code=EXIT_BLOCKED if status == 'BLOCKED' else EXIT_CRASHED,
                       blockers=codes, error_type=type(error).__name__,
                       message=str(error.code if isinstance(error, SystemExit) else error)[:2000],
                       stage=stage_of(error), traceback_tail=[line.rstrip() for line in tail])
        if getattr(error, 'detail', None):
            receipt['detail'] = error.detail
        caps = sorted(root.glob('*/*/capabilities.json'))
        if len(caps) == 1:
            receipt['dossier'] = str(caps[0].parent)
    root.mkdir(parents=True, exist_ok=True)
    write(root / RECEIPT, receipt)
    print('DELIVERY_RECEIPT', receipt['status'], ' '.join(receipt.get('blockers', [])), root / RECEIPT)
    if receipt['status'] == 'CRASHED':
        print(''.join(receipt['traceback_tail']), file=sys.stderr)
    return receipt['exit_code']


def stage_of(error):
    """Module whose code raised (innermost frame), e.g. delivery_research or full_profit_chain."""
    frames = traceback.extract_tb(error.__traceback__)
    return Path(frames[-1].filename).stem if frames else None


def deliver(base, ledger, opportunities, *, formal=False, author_plan=None, discover=False):
    shared = fi.ROOT / 'research/shared'
    sys.path.insert(0, str(shared))
    from material_notes import extract, comparable
    from delivery_research import build
    from source_publication import publish_offline_evidence
    from delivery_audit import inspect, LayoutError

    source = fi.ROOT / ledger['source']['source_path']
    with fi.pymupdf().open(source) as doc:
        issuer = ledger['issuer']
        if formal:
            issuer['identity_contract'] = 'ADJACENT_COVER_V1'
            issuer['operating_evidence_version'] = 1
        if formal and 'cfo_ex_fin' in ledger['facts']:
            issuer['cash_basis_version']=2
        from source_review import replay
        replay(doc,ledger)
        bind(ledger, doc)
        notes = extract(doc, ledger)
        from economic_tables import read_tables

        notes["axes"] = read_tables(doc, ledger)
    notes['comparable_segments'] = comparable(ledger, analysis_workbook.Book(ledger))
    write(base / 'disclosures.json', notes)
    write(base / 'source-ledger.json', ledger)
    wb = analysis_workbook.write(base, ledger, opportunities)  # research workbook is written for every route
    plan = json.loads((base / 'capabilities.json').read_text(encoding='utf-8'))
    support = plan.get('automatic_delivery', {})
    if formal and support.get('formal_candidate') in ('BANK_SOURCE_REPLAY_REQUIRED','FUTURES_SOURCE_REPLAY_REQUIRED','FINANCIAL_SCOPE_REPLAY_REQUIRED'):
        from bank_candidate import compile_bank
        from formal_candidate import stage_draft
        from start_report import identity
        issuer = ledger['issuer']
        if identity(source) != (issuer['code'], issuer['name'], issuer['fiscal_period']):
            raise ValueError('BANK_SOURCE_IDENTITY')
        with fi.pymupdf().open(source) as doc:
            from delivery_audit import filing_cover
            if not filing_cover(doc, issuer['code'], issuer['name'], issuer['fiscal_period']):
                raise ValueError('BANK_SOURCE_COVER')
            if plan['sector_route'] in ('trust','financial_group','securities'):
                from financial_scope import compile_finance
                brief,draft=compile_finance(ledger,wb,doc)
            elif plan['sector_route']=='futures':
                from futures_candidate import compile_futures
                brief,draft=compile_futures(ledger,wb,doc)
            else:
                brief, draft = compile_bank(ledger, wb, doc)
        write(base/'research-brief.json', brief)
        write(base/'unmapped-priority.json', triage(ledger['unmapped_review']['items']))
        if discover:
            from author_research import discover as prepare_author
            prepare_author(base,ledger,brief,draft)
            return
        out = stage_draft(base, ledger, brief, draft,author_plan=author_plan)
        write(base/'acceptance.json', dict(status='FORMAL_CANDIDATE_PENDING_REVIEW', dossier=str(out),
              pdf_sha256=issuer['filing_sha256'], html_sha256=json.loads((out/'qa.json').read_text())['html_sha256'],
              independent_financial_review='NOT_CHECKED', independent_visual_review='NOT_CHECKED'))
        return
    if support.get('status') == 'BLOCKED':
        raise ValueError(str(support['blockers']))
    if support.get('status') != 'SUPPORTED':
        # the capability plan is the single statement of what the automatic path can publish
        raise ValueError(support.get('reason', 'AUTOMATIC_DELIVERY_NOT_DECLARED'))
    brief, story = build(ledger, wb, notes)
    write(base / 'research-brief.json', brief)
    write(base / 'publication.json', story)
    write(
        base / 'unmapped-priority.json',
        triage(ledger['unmapped_review']['items'], abs(fi.Decimal(story['values']['net']['result']))),
    )
    if discover:
        from author_research import discover as prepare_author
        from formal_candidate import compose
        prepared,draft=compose(ledger,brief,story)
        prepare_author(base,ledger,prepared,draft)
        return
    if formal and author_plan is not None:
        # The explicit source-first author path builds exactly one authoritative
        # report. The older automatic draft was not the author's work and its
        # second UI audit could veto a legal signed or scaled original.
        from formal_candidate import stage
        out = stage(base, ledger, brief, story, author_plan=author_plan)
        write(base/'acceptance.json', dict(status='FORMAL_CANDIDATE_PENDING_REVIEW',
              dossier=str(out), pdf_sha256=issuer['filing_sha256'],
              html_sha256=json.loads((out/'qa.json').read_text())['html_sha256'],
              independent_financial_review='NOT_CHECKED', independent_visual_review='NOT_CHECKED'))
        return
    used = publish_offline_evidence(base, ledger, story)
    write(
        base / 'editorial-manifest.json',
        dict(
            scope=story['scope'],
            source_keys=used,
            figures=['effects', 'chain'] + [f'panel-{i}' for i in range(len(story['panels']))],
            issuer=story['issuer'],
            period=story['period'],
            source_sha256=story['sha256'],
        ),
    )
    # Recompute independently. A layout failure may receive one wider legend.
    for attempt in range(2):
        try:
            receipt = inspect(base, source, base / 'candidate.html')
            break
        except LayoutError as error:
            if attempt:
                raise
            write(
                base / 'revision.json',
                dict(reason=str(error), action='stack legend and use native portrait flow'),
            )
            (base / 'candidate.html').rename(base / 'first-layout.html')
            publish_offline_evidence(base, ledger, story, compact=True)
    receipt['revisions'] = attempt
    write(base / 'acceptance.json', receipt)
    (base / 'candidate.html').replace(base / 'report.html')
    print('OFFLINE_DELIVERED', base / 'report.html', receipt['html_sha256'])
    if formal:
        from formal_candidate import stage
        stage(base, ledger, brief, story,author_plan=author_plan)
