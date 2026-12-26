"""Check actual PDF intake against the frozen corpus and independently recompute sector effects."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'research/quality/generalization-probe/result.json'
RECEIPT = ROOT / 'research/quality/sector-workbooks-20261226-fin6.json'  # FIN-6; the 13-blocker receipt sector-workbooks-20261226.json is kept as history


def measure(folder):
    results = []
    for expected in json.loads(SOURCE.read_text())['rows']:
        code, period = expected['code'], expected['fiscal_period']
        base = folder / code / period
        wb = json.loads((base / 'analysis-workbook.json').read_text())
        ledger = json.loads((base / 'source-ledger.json').read_text())
        assert (wb['issuer'],wb['fiscal_period'],wb['source_pdf_sha256']) == (code,period,expected['sha256'])
        assert wb['source_pdf_sha256'] == ledger['source']['original_bytes_sha256']
        metrics = {}
        for test in wb['sector_tests']:
            if 'current' not in test:
                continue
            totals = []
            for key, suffix in [('current',''), ('prior','_prior')]:
                if key not in test:
                    continue
                facts = [ledger['facts'][k+suffix] for k in test['keys']]
                amounts = [Decimal(f['yuan']) for f in facts]
                a,b = amounts[:2]
                total = a + test['sign'] * b
                if len(amounts) == 3:
                    assert total == amounts[2]
                assert [a,b,total] == list(map(Decimal,test[key]['yuan']))
                assert test[key]['pages'] == [f['page'] for f in facts]
                totals.append(total)
            if len(totals) == 2:
                change = totals[0] - totals[1]
                assert change == Decimal(test['change']) == sum(map(Decimal,test['effects']))
                for scenario, effect in zip(['hold_left','hold_right'],test['effects']):
                    assert totals[0] - Decimal(test[scenario]) == Decimal(effect)
            else:
                assert not {'hold_left','hold_right','change','effects'}.intersection(test)
            metrics[test['id']] = list(map(str,totals))
        assert metrics, (code, period)
        results.append(dict(code=code, period=period, sha256=expected['sha256'], sector=wb['sector_route'],
                            blockers=wb['route_blockers'], current_then_comparable_yuan=metrics))
    return sorted(results, key=lambda r: (r['code'],r['period']))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    result = measure(args.folder)
    if args.out:
        args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    else:
        assert result == json.loads(RECEIPT.read_text()), 'Replayed values, scope or blockers changed'
    print(len(result), 'workbooks;', sum(bool(r['blockers']) for r in result), 'with publication blockers')
