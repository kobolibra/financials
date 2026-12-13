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

    def test_available_headline_cannot_be_omitted(self):
        self.brief['question_review']['Q2'].update(decision='C', pages_checked=[1])
        with self.assertRaisesRegex(ValueError, 'QUESTION_HEADLINE_CANNOT_BE_OMITTED'):
            aw.validate_review(self.ledger, self.brief)


class ComparativeEvidence(unittest.TestCase):
    def extract(self, name):
        import fin_intake as fi
        import statement_extract as se
        import comparison_basis as cb
        path = ROOT / 'research/quality/historical-peer-evidence' / (name + '.pdf')
        code, period = name.split('_')
        doc = fi.pymupdf().open(path)
        self.addCleanup(doc.close)
        issuer = dict(code=code, fiscal_period=period.replace('Q3', '9M'),
                      comparative_period='2025' + period[4:].replace('Q3', '9M'),
                      restatement_review_required=True, analysis_workbook_version=2)
        issuer['comparison_review_pages'] = cb.review_pages(
            {i+1: fi.squash(doc[i].get_text()) for i in range(min(30, len(doc)))})
        import hashlib
        ledger = dict(issuer=issuer, source={'original_bytes_sha256': hashlib.sha256(path.read_bytes()).hexdigest()},
                      facts=se.to_ledger_facts(se.extract(doc, fi.rows_on_page, fi.squash), issuer))
        ledger['comparison_basis'] = cb.equal_comparatives(ledger, doc, fi.rows_on_page)
        return doc, ledger

    def test_equal_headlines_do_not_clear_cost_or_eps(self):
        import fin_intake as fi
        import comparison_basis as cb
        doc, ledger = self.extract('300394_2026H1')
        self.assertEqual(set(ledger['comparison_basis']), {'parent_net', 'rev', 'cfo'})
        cb.verify_comparatives(ledger, doc, fi.rows_on_page, fi.squash)
        self.assertIsNone(aw.Book(ledger).flow('cogs', True))
        self.assertIsNone(aw.profit_bridge(aw.Book(ledger), 'industrial'))
        ratios = next(f for f in operating_exhibits(ledger) if f['id'] == 'verified-ratios')
        sp.validate_offline_comparisons(ledger, {'figures': [ratios]})
        for mobile in (False, True):
            self.assertIn('归母净利率', sp.chart(ledger, ratios, mobile))
        ledger['comparison_basis']['rev']['source_cells'][1]['bbox'][0] += 1
        with self.assertRaisesRegex(ValueError, 'COMPARISON_PROOF_DRIFT'):
            cb.verify_comparatives(ledger, doc, fi.rows_on_page, fi.squash)

    def test_footnote_only_restatement_blocks_unverified_prior(self):
        _, ledger = self.extract('600900_2026Q3')
        self.assertEqual(ledger['issuer']['comparison_review_pages'], [12])
        self.assertFalse(ledger['comparison_basis'])
        self.assertIsNone(aw.Book(ledger).pair('rev'))
        with self.assertRaisesRegex(ValueError, 'COMPARISON_BASIS_UNCONFIRMED'):
            sp.validate_offline_comparisons(ledger, {'figures': [], 'quantified_claims':
                {'previous': {'expression': 'rev_prior'}}})

    def test_staggered_columns_keep_both_negative_values(self):
        from test_statement_extract import run
        for name, key, prior in [('688220_2024Q1', 'parent_net', '-195,720,560.24'),
                                 ('688220_2024H1', 'cfo', '-514,114,841.70')]:
            r = run(ROOT / 'research/quality/historical-peer-evidence' / (name + '.pdf'))
            self.assertEqual(r['facts'][key]['prior']['printed'], prior)

    def test_close_ratio_points_keep_exact_axis_and_separate_markers(self):
        import xml.etree.ElementTree as ET
        from decimal import Decimal
        import exhibits
        row = dict(label='净利率', value=Decimal('42.9'), prior=Decimal('42.3'),
                   prior_ref={'num':'p', 'den':'r'}, value_ref={'num':'n', 'den':'d'})
        for mobile in (True, False):
            args = dict(issuer='示例', period='2026H1', pdf_sha256='a'*64, periods=['2025H1', '2026H1'], mobile=mobile)
            def coords(**kw):
                svg = exhibits.render_ratio_dumbbell([row], '净利率', **args, **kw)
                return [(float(n.get('cx')), float(n.get('cy'))) for n in ET.fromstring(svg).iter()
                        if n.get('data-ratio-role')]
            before = coords()
            after = coords(adaptive_layout='RATIO_POINTS_V2')
            self.assertEqual([x for x, _ in before], [x for x, _ in after])
            self.assertGreater(abs(after[0][1] - after[1][1]), 16)

    def test_pre_workbook_replay_does_not_hide_new_shared_page_cells(self):
        import fin_intake as fi
        import statement_extract as se
        folder = ROOT / 'research/issuers/600206'
        ledger = json.loads((folder / 'source-ledger.json').read_text())
        story = json.loads((folder / 'publication.json').read_text())
        sp.validate(ledger, story)
        with fi.pymupdf().open(ROOT / ledger['source']['source_path']) as doc:
            sales = se.extract(doc, fi.rows_on_page, fi.squash)['facts']['sales_cash']
            self.assertEqual(sales['page'], 93)
            self.assertEqual(sales['current']['printed'], '11,205,166,740.69')
            self.assertEqual(sales['prior']['printed'], '9,565,172,244.49')
        ledger['issuer']['statement_layout_version'] = 2
        with self.assertRaisesRegex(ValueError, 'OFFLINE_CANONICAL_SOURCE_COLUMN_DRIFT sales_cash'):
            sp.validate(ledger, json.loads((folder / 'publication.json').read_text()))
