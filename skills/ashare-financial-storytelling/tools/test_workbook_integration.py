"""Replay real research decisions against the same ledger and chart expressions."""
import json
import sys
import unittest
from pathlib import Path
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'research/shared'))
import analysis_workbook as aw
import research_evidence as ev
import source_publication as sp
from mechanism_exhibits import operating_exhibits


class IntegratedWorkbook(unittest.TestCase):
    def setUp(self):
        path = ROOT / 'research/issuers/002415'
        self.ledger, self.brief, self.figures = [
            json.loads((path / (name + '.json')).read_text())
            for name in ('source-ledger', 'research-brief', 'publication')]
        self.figures = self.figures['figures']
        self.ledger['issuer']['analysis_workbook_version'] = 2
        self.brief['question_review'] = json.loads(
            (ROOT / 'research/quality/editorial-generalization/10.9/002415.json').read_text())
        self.brief['workbook_review']['margin-shift']['bridge_keys'] = ['rev', 'seg1_rev']

    def test_figures_need_real_expressions_and_leads_need_related_theses(self):
        aw.validate_review(self.ledger, self.brief)
        ev.validate_editorial_selection(self.ledger, self.brief, figures=self.figures)
        f = next(f for f in self.figures if f['id'] == 'inventory-mix')
        f['facts'] = ['cfo']
        self.brief['question_review']['Q6']['source_fact_keys'] = ['cfo']
        with self.assertRaisesRegex(ValueError, 'QUESTION_FIGURE_SOURCE_MISMATCH'):
            ev.validate_editorial_selection(self.ledger, self.brief, figures=self.figures)
        self.brief['workbook_review']['margin-shift'].pop('bridge_keys')
        with self.assertRaisesRegex(ValueError, 'WORKBOOK_UNRELATED_CLAIM'):
            aw.validate_review(self.ledger, self.brief)

    def test_boundaries_and_next_disclosure(self):
        for key, pages in [('Q8', [1]), ('Q2', [99999]), ('Q1', [])]:
            brief = deepcopy(self.brief)
            brief['question_review'][key].update(decision='C', pages_checked=pages)
            with self.assertRaisesRegex(ValueError, 'QUESTION_NEEDS_DISCLOSURE_BOUNDARY'):
                aw.validate_review(self.ledger, brief)

    def test_actual_days_and_incomplete_cycle(self):
        d = aw.build(self.ledger)['diagnostics']
        self.assertEqual((d['days'], d['dupont']), (181, 'RECONCILED'))
        values = {r['id']: r['value'] for r in d['rows']}
        self.assertEqual((values['roe'], values['accruals'], values['ccc']), ('9.42', '4.27', '147.19'))
        del self.ledger['facts']['ar_prior']
        rows = aw.build(self.ledger)['diagnostics']['rows']
        self.assertIsNone(next(r['value'] for r in rows if r['id'] == 'ccc'))

    def test_bank_uses_its_own_questions_and_returns(self):
        bank = json.loads((ROOT / 'research/issuers/600036/2026Q1/source-ledger.json').read_text())
        book = aw.build(bank)
        self.assertEqual({r['id'] for r in book['diagnostics']['rows']}, {'roe', 'roa'})
        self.assertNotIn('毛利', str(book['question_matrix']))
        self.assertIn('利息', str(book['question_matrix']))

    def test_render_comparable_exhibits_and_drop_incomplete_partition(self):
        figs = {f['id']: f for f in operating_exhibits(self.ledger)}
        self.assertEqual(set(figs), {'segment-gp-change', 'margin-transmission', 'parent-profit-change'})
        self.assertTrue(figs['segment-gp-change']['common_scale'])
        for f in figs.values():
            sp.validate_offline_comparisons(self.ledger, {'figures': [f]})
            for mobile in (False, True):
                self.assertIn('<svg', sp.chart(self.ledger, f, mobile))
        del self.ledger['facts'][self.ledger['segments'][0]['cost'] + '_prior']
        self.assertNotIn('segment-gp-change', {f['id'] for f in operating_exhibits(self.ledger)})
