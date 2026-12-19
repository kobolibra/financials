"""Adversarial evidence paths. No network or archived author brief."""
import hashlib
from copy import deepcopy
from decimal import Decimal
import sys
import unittest

import analysis_workbook as aw
import fin_intake as fi
import research_depth as depth
import statement_extract as se
import v2_builder as vb

sys.path.insert(0, str(fi.ROOT / 'research/shared'))
import source_publication as sp
from dossier_profit_chain import build


class SourceBound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = next((fi.ROOT / 'research/issuers/688498/source').glob('*complete_original.pdf'))
        cls.doc = fi.pymupdf().open(path)
        cls.addClassCleanup(cls.doc.close)
        issuer = dict(code='688498', fiscal_period='20269M', comparative_period='20259M',
                      research_contract='SOURCE_BOUND_V1', statement_format='general',
                      source_coverage_version=1, filing_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        extracted = se.extract(cls.doc, fi.rows_on_page, fi.squash)
        facts = se.to_ledger_facts(extracted, issuer)
        import notes_extract as ne
        notes = ne.extract_notes(cls.doc, fi.rows_on_page, fi.squash, se.unit_of, se.norm, facts)[0]
        notes.update(ne.quarterly_key_figures(cls.doc, fi.rows_on_page, fi.squash, se.unit_of, facts))
        cls.base = dict(issuer=issuer, source=dict(original_bytes_sha256=issuer['filing_sha256']),
                        facts={**notes, **facts})

    def test_replay_rejects_column_period_unit_sign_and_parent(self):
        depth.verify_statements(self.base, self.doc)
        for field, wrong in [('source_cells', self.base['facts']['rev_prior']['source_cells']),
                             ('period', '2026Q3'), ('unit', '万元'), ('scope', 'parent_only'),
                             ('source_row_label', '营业成本'), ('source_sha256', '0'*64)]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'COLUMN_DRIFT'):
                ledger = deepcopy(self.base)
                ledger['facts']['rev'][field] = wrong
                depth.verify_statements(ledger, self.doc)
        for change in [dict(sign_flipped=True), dict(unit_scale='10000')]:
            ledger = deepcopy(self.base)
            ledger['facts']['rev']['source_cells'][0].update(change)
            with self.assertRaisesRegex(ValueError, 'COLUMN_DRIFT'):
                depth.verify_statements(ledger, self.doc)

    def test_three_revenue_definitions(self):
        # CMB A p18, H p15. H management current confirmed on p3.
        a = (264852, 251420)
        h = (258579, 246669)
        management = (h[0]+2646+3539, h[1]+3439+1174)
        self.assertEqual(management, (264764, 251282))
        self.assertEqual(round(100*(management[0]/h[1]-1), 2), 7.34)
        ledger = deepcopy(self.base)
        current, previous = (ledger['facts'][k] for k in ('rev', 'rev_prior'))
        for basis, amounts, expected in [('A', a, 5.34), ('H', h, 4.83), ('H-management', management, 5.37)]:
            for f, v in zip((current, previous), amounts):
                f.update(reporting_basis=basis, yuan=str(v * 1000000))
            self.assertEqual(float(aw.growth(*aw.Book(ledger).pair('rev'))), expected)
            previous.update(reporting_basis='H' if basis != 'H' else 'H-management', yuan=str(h[1]*1000000))
            self.assertIsNone(aw.Book(ledger).pair('rev'))
            with self.assertRaisesRegex(ValueError, 'BASIS_MISMATCH'):
                sp.validate_offline_comparisons(ledger, dict(figures=[], quantified_claims={
                    'growth': dict(expression=[['rev', 1], ['rev_prior', -1]], denominator='rev_prior')}))

    def test_restatement_or_missing_leg_never_implies_zero(self):
        ledger = deepcopy(self.base)
        ledger['facts']['cogs_prior']['disclosure_version'] = 'original_before_restatement'
        self.assertIsNone(aw.Book(ledger).pair('cogs'))
        self.assertFalse(build(ledger)['comparatives']['facts'])
        self.assertIsNone(aw.profit_bridge(aw.Book(ledger), 'industrial'))
        del ledger['facts']['cogs_prior']
        self.assertIsNone(aw.Book(ledger).flow('cogs', True))
        ledger['facts']['cogs']['yuan'] = '0'
        self.assertEqual(aw.Book(ledger).flow('cogs'), Decimal(0))

    def test_no_rounding_plug_or_cancelling_residual(self):
        ledger = deepcopy(self.base)
        facts = ledger['facts']
        for key in ['parent_net', 'parent_net_prior']:
            facts[key]['yuan'] = str(Decimal(facts[key]['yuan']) + 1)
        self.assertNotEqual(aw.profit_bridge(aw.Book(ledger), 'industrial')['closure'], 'EXACT')
        with self.assertRaisesRegex(SystemExit, 'NOT_CLOSED'):
            vb.income_bridge(facts)
        with self.assertRaisesRegex(ValueError, 'CIRCULAR'):
            sp.reject_circular_bridge(dict(id='fake', rows=[['起点','rev','start'],
                ['其他', [['parent_net',1],['rev',-1]],'step'],['终点','parent_net','total']]))

    def test_percentage_unit_is_not_part_of_label(self):
        class Page:
            def get_text(self, mode):
                return [(10, 0, 50, 10, '个人业务'), (100, 0, 140, 10, '123.00'),
                        (200, 0, 225, 10, '1.23'), (227, 0, 235, 10, '个')]
        self.assertEqual(fi.rows_on_page(Page())[0]['label'], '个人业务')

    def test_causation_and_unrelated_evidence(self):
        for text in ['需求回暖导致利润增长', '存货上升证明渠道压货', '利润率高于同业']:
            with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_INFERENCE'):
                depth.check_story(dict(essays=[text]))
        depth.check_story('需求回暖可能带动销量，仍待订单验证。')
        brief = dict(sector_route='industrial', question_review={'Q4':dict(decision='B',source_fact_keys=['rev'])})
        with self.assertRaisesRegex(ValueError, 'UNRELATED_QUESTION'):
            depth.check_questions(self.base, brief)

    def test_intermediate_gaps_cannot_cancel_even_in_thousands(self):
        ledger = deepcopy(self.base)
        facts = ledger['facts']
        for key in ('pretax', 'pretax_prior'):
            facts[key]['yuan'] = str(Decimal(facts[key]['yuan']) - 1000)
        facts['rev']['source_cells'][0]['unit_scale'] = '1000'
        bridge = aw.profit_bridge(aw.Book(ledger), 'industrial')
        self.assertNotEqual(bridge['closure'], 'EXACT')
        self.assertEqual(Decimal(bridge['stage_gaps_yuan']['pretax']), -1000)
        self.assertEqual(Decimal(bridge['stage_gaps_yuan']['net_profit']), 1000)
        with self.assertRaisesRegex(SystemExit, 'NOT_CLOSED pretax'):
            vb.flow_stages(facts)
        with self.assertRaisesRegex(SystemExit, 'NOT_CLOSED pretax'):
            vb.income_bridge(facts)
