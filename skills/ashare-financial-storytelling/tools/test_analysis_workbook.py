"""The analysis workbook is exact, issuer-independent and cannot stand in for research."""
import json
import unittest
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path

import analysis_workbook as aw
import research_evidence as evidence

ROOT = Path(__file__).resolve().parents[3]
LEDGERS = {
    '600206': ROOT / 'research/issuers/600206/source-ledger.json',          # industrial FY, region partition
    '688498': ROOT / 'research/issuers/688498/source-ledger.json',          # industrial 9M
    '300570': ROOT / 'research/issuers/300570/source-ledger.json',          # industrial H1, product partition
    '600036': ROOT / 'research/issuers/600036/2026Q1/source-ledger.json',   # bank Q1
}


def load(code):
    return json.loads(LEDGERS[code].read_text())


class WorkbookArithmeticTests(unittest.TestCase):
    def test_every_machine_calculation_reverifies_in_research_evidence(self):
        for code in LEDGERS:
            with self.subTest(code=code):
                ledger = load(code)
                book = aw.build(ledger)
                self.assertEqual(book['status'], 'MACHINE_LEADS_REQUIRE_ANALYST_REVIEW')
                for lead in book['tensions']:
                    self.assertEqual(lead['status'], 'REQUIRES_ANALYST_REVIEW')
                    for calc in lead['calculations']:
                        checked = evidence.evaluate_calculation(ledger, calc)
                        self.assertEqual(checked['exact_yuan'], calc['expected_yuan'])
                        self.assertTrue(set(checked['source_keys']) <= set(lead['source_fact_keys']))

    def test_parent_profit_bridge_closes_to_the_yuan(self):
        for code in LEDGERS:
            with self.subTest(code=code):
                bridge = aw.build(load(code))['profit_bridge']
                self.assertEqual(bridge['closure'], 'EXACT')
                total = sum(D(i['impact_yuan']) for i in bridge['items'])
                self.assertEqual(total, D(bridge['parent_change_yuan']))

    def test_gross_profit_scale_and_margin_effects_close(self):
        ledger = load('300570')
        f = ledger['facts']
        gp = aw.gross_profit(aw.Book(ledger))
        delta = (D(f['rev']['yuan']) - D(f['cogs']['yuan'])) - (D(f['rev_prior']['yuan']) - D(f['cogs_prior']['yuan']))
        self.assertEqual(D(gp['delta_yuan']), delta)
        book = aw.Book(ledger)
        r, c = book.pair('rev'), book.pair('cogs')
        m_p = (r[1] - c[1]) / r[1]
        m_t = (r[0] - c[0]) / r[0]
        self.assertEqual(((r[0] - r[1]) * m_p + r[0] * (m_t - m_p)).quantize(D('0.01')), delta)

    def test_stock_leads_are_never_called_yoy(self):
        book = aw.build(load('600206'))
        wc = book['working_capital']
        self.assertEqual(wc['basis'], 'STOCK_REPORT_END_VS_PREVIOUS_YEAR_END_NOT_YOY')
        for lead in book['tensions']:
            if lead['topic'] in ('balance',) or lead['id'] == 'working-capital':
                self.assertTrue(all(c['type'] == 'STOCK_SINCE_YEAR_START' for c in lead['calculations']))

    def test_negative_operating_cash_is_always_material(self):
        ledger = load('600206')
        self.assertLess(D(ledger['facts']['cfo']['yuan']), 0)
        lead = next(t for t in aw.build(ledger)['tensions'] if t['id'] == 'cash-vs-profit')
        self.assertEqual(lead['materiality'], 'HIGH')

    def test_bank_leads_use_bank_economics_not_gross_profit(self):
        book = aw.build(load('600036'))
        self.assertNotIn('gross_profit', book)
        ids = {t['id'] for t in book['tensions']}
        self.assertIn('nii-vs-revenue', ids)
        self.assertFalse(ids & {'margin-shift', 'cash-vs-profit', 'working-capital'})

    def test_unsupported_sector_gets_no_leads(self):
        ledger = load('300570')
        ledger['issuer']['statement_format'] = 'insurance'
        book = aw.build(ledger)
        self.assertEqual(book['status'], 'SECTOR_WORKBOOK_NOT_IMPLEMENTED')
        self.assertNotIn('tensions', book)


class WorkbookGateTests(unittest.TestCase):
    def test_draft_brief_cannot_validate_until_every_todo_is_replaced(self):
        ledger = load('688498')
        draft = aw.brief_draft(ledger, aw.build(ledger))
        with self.assertRaisesRegex(ValueError, 'RESEARCH_BRIEF_CONTAINS_TODO'):
            evidence.validate(ledger, draft)

    def test_every_high_materiality_lead_needs_a_disposition(self):
        ledger = load('688498')
        high = aw.material_ids(aw.build(ledger))
        self.assertTrue(high)
        brief = {'theses': [{'id': 'capacity'}],
                 'workbook_review': {i: {'decision': 'thesis', 'thesis_id': 'capacity'} for i in high}}
        self.assertEqual(aw.validate_review(ledger, brief)['status'], 'PASS_ALL_HIGH_LEADS_DISPOSED')
        missing = deepcopy(brief)
        missing['workbook_review'].pop(high[0])
        with self.assertRaisesRegex(ValueError, 'WORKBOOK_HIGH_MATERIALITY_LEAD_UNREVIEWED'):
            aw.validate_review(ledger, missing)
        lazy = deepcopy(brief)
        lazy['workbook_review'][high[0]] = {'decision': 'defer', 'reason': '以后再说'}
        with self.assertRaisesRegex(ValueError, 'WORKBOOK_REVIEW_REASON_REQUIRED'):
            aw.validate_review(ledger, lazy)
        phantom = deepcopy(brief)
        phantom['workbook_review'][high[0]] = {'decision': 'thesis', 'thesis_id': 'not-written'}
        with self.assertRaisesRegex(ValueError, 'WORKBOOK_REVIEW_THESIS_NOT_IN_BRIEF'):
            aw.validate_review(ledger, phantom)

    def test_new_dossier_flag_turns_the_gate_on(self):
        ledger = load('688498')
        brief = json.loads((ROOT / 'research/issuers/688498/research-brief.json').read_text())
        self.assertNotIn('workbook_review', brief)
        evidence.validate(ledger, brief)  # legacy dossier: gate not required
        flagged = deepcopy(ledger)
        flagged['issuer']['analysis_workbook_version'] = aw.VERSION
        with self.assertRaisesRegex(ValueError, 'WORKBOOK_REVIEW_REQUIRED'):
            evidence.validate(flagged, brief)

    def test_markdown_states_it_is_not_a_conclusion(self):
        text = aw.markdown(aw.build(load('300570')))
        self.assertIn('不是结论', text)
        self.assertIn('较年初，非同比', text)
        self.assertIn('NOT_CHECKED', text)


if __name__ == '__main__':
    unittest.main()
