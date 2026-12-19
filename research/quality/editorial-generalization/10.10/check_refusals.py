"""Recheck two frozen negative cases. Never alter the full-chain probe receipt."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / 'skills/ashare-financial-storytelling/tools'), str(ROOT / 'scripts')]
import analysis_workbook as aw
import fin_intake as fi
import generalization_probe as probe
import statement_extract as se
import v2_builder as vb


class PrintedSubtotals(unittest.TestCase):
    def test_disclosed_subtotals(self):
        frozen = json.loads((ROOT / 'research/quality/generalization-probe/result.json').read_text())
        for period, gaps in [('2025FY', {'operating_profit': '-1000', 'parent_net_prior': '1000'}),
                             ('2026H1', {'operating_profit': '-1000', 'operating_profit_prior': '-1000',
                                         'net_profit': '-1000'})]:
            with self.subTest(period=period):
                row, = [r for r in frozen['rows'] if r['code'] == '300750' and r['fiscal_period'] == period]
                path = ROOT / 'work/reference' / f'300750_{period}_original.pdf'
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), row['sha256'])
                with fi.pymupdf().open(path) as doc:
                    issuer = dict(code='300750', fiscal_period=period, comparative_period=row['comparative_period'])
                    result = se.extract(doc, fi.rows_on_page, fi.squash)
                    facts = se.to_ledger_facts(result, issuer)
                    self.assertEqual(probe.reread(doc, facts), [])
                book = aw.Book(dict(issuer=issuer, facts=facts))
                checks = aw.profit_checks(book, 'industrial')
                self.assertEqual(len(checks), 8)
                self.assertEqual({k: v for k, v in checks.items() if v != '0'}, gaps)
                self.assertNotEqual((aw.profit_bridge(book, 'industrial') or {}).get('closure'), 'EXACT')
                with self.assertRaisesRegex(SystemExit, 'FLOWSPEC_OPERATING_RESIDUAL -1000'):
                    vb.flow_stages(facts)
                with self.assertRaisesRegex(SystemExit, 'INCOME_BRIDGE_NOT_CLOSED operating_profit'):
                    vb.income_bridge(facts)


if __name__ == '__main__':
    unittest.main()
