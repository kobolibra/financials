import unittest
from copy import deepcopy

import fact_fields as ff
import research_capabilities as rc


def ledger():
    cell = [{'bbox': [0, 0, 1, 1], 'printed': '1,000.00'}]
    base = dict(type='flow', scope='consolidated', currency='CNY', unit='元', classification='DISCLOSED',
                source_cells=cell, statement='is', table='合并利润表', table_title_basis='PRINTED_TITLE')
    return {'issuer': {'code': '000001', 'fiscal_period': '2025FY', 'comparative_period': '2024FY'},
            'source': {'original_bytes_sha256': 'a' * 64},
            'facts': {'rev': dict(base, yuan='1000', period='2025FY', page=10, source_row_label='营业收入',
                                  source_column='本期/期末'),
                      'rev_prior': dict(base, yuan='900', period='2024FY', page=10, source_row_label='营业收入',
                                        source_column='上期/期初'),
                      'parent_net': dict(base, yuan='100', period='2025FY', page=11,
                                         source_row_label='归属于母公司股东的净利润')}}


class EightFields(unittest.TestCase):
    def test_legacy_ledger_is_read_without_new_requirement(self):
        ff.require(ledger())  # no fact_schema declaration: old ledgers stay readable

    def test_annotated_current_ledger_carries_all_eight_fields(self):
        book = ff.annotate(ledger())
        ff.require(book)
        rev, prior, parent = (book['facts'][k] for k in ('rev', 'rev_prior', 'parent_net'))
        self.assertEqual((rev['column'], rev['period_type'], rev['basis'], rev['restated'], rev['source_unit']),
                         ('本期', 'full_year', 'total', 'CURRENT', '元'))
        self.assertEqual((prior['column'], prior['restated']), ('上年同期', 'UNCHANGED'))
        self.assertEqual(parent['basis'], 'parent_attributable')

    def test_missing_field_is_refused_at_compile(self):
        book = ff.annotate(ledger())
        for field in ('table', 'row', 'page'):
            broken = deepcopy(book)
            broken['facts']['rev'].pop(field)
            with self.assertRaisesRegex(ValueError, 'LEDGER_FACT_FIELDS_MISSING rev:.*' + field):
                ff.require(broken)
            with self.assertRaisesRegex(SystemExit, 'V2_LEDGER_FACT_FIELDS_INCOMPLETE'):
                rc.require_editorial_v2(broken)

    def test_unconfirmed_comparative_under_review_is_not_marked_unchanged(self):
        book = ledger()
        book['issuer']['restatement_review_required'] = True
        book = ff.annotate(book)
        self.assertEqual(book['facts']['rev_prior']['restated'], 'NOT_CONFIRMED')
        book['facts']['rev_prior']['restated'] = 'UNCHANGED'  # a hand edit cannot claim a verified basis
        with self.assertRaisesRegex(ValueError, 'rev_prior:restated'):
            ff.require(book)


if __name__ == '__main__':
    unittest.main()
