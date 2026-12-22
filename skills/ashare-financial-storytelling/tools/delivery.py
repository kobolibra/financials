"""Transactional, single-input delivery. No catalog writes, draft imports or review forms."""

import json
import os
from pathlib import Path
import subprocess
import sys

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


def deliver(base, ledger, opportunities, *, formal=False):
    shared = fi.ROOT / 'research/shared'
    sys.path.insert(0, str(shared))
    from material_notes import extract, comparable
    from delivery_research import build
    from source_publication import publish_offline_evidence
    from delivery_audit import inspect, LayoutError

    source = fi.ROOT / ledger['source']['source_path']
    with fi.pymupdf().open(source) as doc:
        bind(ledger, doc)
        notes = extract(doc, ledger)
        from economic_tables import read_tables

        notes["axes"] = read_tables(doc, ledger)
    notes['comparable_segments'] = comparable(ledger, analysis_workbook.Book(ledger))
    write(base / 'disclosures.json', notes)
    write(base / 'source-ledger.json', ledger)
    wb = analysis_workbook.write(base, ledger, opportunities)
    brief, story = build(ledger, wb, notes)
    write(base / 'research-brief.json', brief)
    write(base / 'publication.json', story)
    write(
        base / 'unmapped-priority.json',
        triage(ledger['unmapped_review']['items'], abs(fi.Decimal(story['values']['net']['result']))),
    )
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
        stage(base, ledger, brief, story)
