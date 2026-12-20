"""Corrupt one isolated copy per check after generation. Never edit original outputs."""

import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

TOOLS = Path(sys.argv[1]).resolve() / 'skills/ashare-financial-storytelling/tools'
sys.path.insert(0, str(TOOLS))
from delivery_audit import inspect

root = Path(sys.argv[1]).resolve()
(folder,) = (root / 'work/out').glob('*/*')
original = root / 'filing.pdf'
results = {}


def exercise(name, filename, change, expected):
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        d = Path(scratch) / 'report'
        shutil.copytree(folder, d)
        p = d / filename
        raw = p.read_text() if p.is_file() else ''
        updated = change(raw)
        if raw == updated:
            raise ValueError('NO_MUTATION ' + name)
        p.write_text(updated)
        try:
            inspect(d, original, d / 'report.html')
        except ValueError as error:
            if not re.search(expected, str(error)):
                raise
            results[name] = str(error)[:120]
        else:
            raise AssertionError(name)


def mutate(fn):
    def apply(raw):
        data = json.loads(raw)
        fn(data)
        return json.dumps(data, ensure_ascii=False)

    return apply


def test_field(field, value):
    return mutate(lambda d: d['theses'][0]['next_disclosure_test'].update({field: value}))


for field, value, reason in [
    ('baseline_calc', 'headline', 'FALSIFIER_METRIC'),
    ('operator', 'GE', 'FALSIFIER_PREDICATE'),
]:
    exercise(field, 'research-brief.json', test_field(field, value), reason)
exercise('prior work', 'edits.json', lambda _: '{}', 'EDITORIAL_INPUT_FORBIDDEN')
exercise(
    'scope',
    'source-ledger.json',
    mutate(lambda d: d['facts']['rev'].update(scope='parent_only')),
    'BASIS_MISMATCH',
)
exercise(
    'restated',
    'source-ledger.json',
    mutate(lambda d: d['facts'].update(parent_net_prior=d['facts']['parent_net_original'])),
    'RESTATEMENT',
)
exercise(
    'missing',
    'publication.json',
    mutate(
        lambda d: d['findings'].__setitem__(slice(None), [r for r in d['findings'] if r['kind'] != 'direct'])
    ),
    'MISSING_CASH_REASON',
)
exercise(
    'level as change',
    'publication.json',
    mutate(lambda d: d['findings'][0].update(text='本期金额同比增加')),
    'OBSERVATION_DRIFT|LEVEL_AS_CHANGE',
)
exercise(
    'management as cause',
    'publication.json',
    mutate(lambda d: next(i for i in d['findings'] if i['kind'] == 'cash_reason').update(status='复算')),
    'OBSERVATION_DRIFT|NARRATIVE_CAUSATION',
)
exercise(
    'cash column',
    'disclosures.json',
    mutate(
        lambda d: next(r for r in d['records'] if r['kind'] == 'cash_columns').update(comparison_yuan='0')
    ),
    'CASH_BRIDGE_CELL',
)
exercise(
    'cash sign',
    'publication.json',
    mutate(lambda d: next(r for r in d['findings'] if r['kind'] == 'direct').update(text='支出增加了净现金')),
    'CASH_BRIDGE_SIGN',
)
exercise(
    'blocked', 'report.html', lambda s: s.replace('<section>', '<section>NOT_DELIVERED', 1), 'NOT_A_DELIVERY'
)
exercise(
    'signed width', 'report.html', lambda s: s.replace('width="490"', 'width="480"', 1), 'BAR_VALUE_OR_WIDTH'
)
for k in ['net', 'conversion']:
    exercise(
        k,
        'report.html',
        lambda s: re.sub('(data-value="' + k + '">)[+\\-0-9,.]+', r'\g<1>99.88', s, 1),
        'VISIBLE_AMOUNT_DRIFT',
    )
print(json.dumps(results, ensure_ascii=False, indent=2))
