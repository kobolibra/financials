"""No frozen company facts in the author sandbox."""

from decimal import Decimal as D
import unittest

from material_notes import comparable, reconciled_investment
from material_review import check_notes, falsified, predicate


class Contract(unittest.TestCase):
    def setUp(self):
        self.story = dict(
            period='20269M',
            future='2026FY',
            lead=dict(driver=0, name='归母', mode='quality', rows=[['净影响', [['p', 1], ['core', -1]]]]),
        )
        self.test = dict(
            metric='净影响对同比变动的贡献',
            baseline_calc='line_0',
            metric_terms=[['p', 1], ['core', -1]],
            baseline_yuan='9',
            period='2026FY',
            comparison='2025FY',
            net_direction='增加',
            threshold_yuan='0',
            period_alignment='NEXT_YTD_VS_PRIOR_YEAR_SAME_INTERVAL',
            operator='LE',
            falsifies_when='2026年年报归母仍增加，净影响同比贡献不大于零',
        )
        self.brief = dict(
            theses=[
                dict(
                    next_disclosure_test=self.test,
                    calculations=[
                        dict(
                            id='line_0',
                            expected_yuan='9',
                            terms=[['p', 1], ['core', -1], ['p_prior', -1], ['core_prior', 1]],
                        )
                    ],
                )
            ]
        )
        self.values = {'line_0': D(9), 'net': D(3)}

    def test_wrong_driver_and_window(self):
        self.assertTrue(predicate(self.story, self.brief, self.values)['at_zero'])
        self.assertIsNone(falsified(self.test, 1, None))
        for key, value in [
            ('baseline_calc', 'headline'),
            ('metric_terms', [['p', 1]]),
            ('threshold_yuan', '3'),
            ('operator', 'GE'),
            ('comparison', '20259M'),
            ('period', '20279M'),
        ]:
            original = self.test[key]
            self.test[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'FALSIFIER_'):
                predicate(self.story, self.brief, self.values)
            self.test[key] = original

    def test_material_omission_and_basis(self):
        class Page:
            def get_text(self):
                return '年初至报告期末金额非金融企业持有金融资产的变动损益1.002.00'

        text = Page().get_text()
        record = dict(
            start=len(text) - 4,
            end=len(text),
            printed='2.00',
            row='资产',
            column='年初至报告期末金额',
            kind='fair_ytd',
            unit='元',
            page=1,
            period='20269M',
            version='本次披露原文',
            scope='合并',
            sha256='abc',
        )
        brief = dict(theses=[dict(observations=[])])
        data = dict(self.story, sha256='abc', findings=[])
        data['lead']['observations'] = []

        def audit(r):
            check_notes([Page()], dict(records=[r]), data, brief, {'exception': D(1)})

        for wrong, code in [
            ({}, 'MISSING_EXCEPTION'),
            ({'scope': '母公司'}, 'NOTE_SOURCE'),
            ({'column': '第三季度'}, 'NOTE_YTD_COLUMN'),
            ({'period': '2026Q3'}, 'NOTE_SOURCE'),
        ]:
            with self.assertRaisesRegex(ValueError, code):
                audit(dict(record, **wrong))
        item = dict(kind='exception', status='披露', text='该项目同比增加2元', evidence=[0], pages=[1])
        data['findings'] = [item]
        with self.assertRaisesRegex(ValueError, 'LEVEL_AS_CHANGE'):
            audit(record)
        item.update(kind='cash_reason', status='复算', text='公司解释证明回款改善')
        with self.assertRaisesRegex(ValueError, 'NARRATIVE_CAUSATION'):
            audit(record)

    def test_investment_must_tie_before_topic_selection(self):
        facts = dict(cash_capex=dict(yuan='2'), invest_outflow=dict(yuan='12'))

        def usable(text):
            return reconciled_investment(
                dict(records=[dict(kind='investing', printed='上期发生额' + text)]), facts
            )

        self.assertTrue(usable('投资款8.00费用2.00合计10.00'))
        self.assertFalse(usable('投资款8.002.00合计10.00'))
        self.assertFalse(usable('投资款8.00费用1.00合计10.00'))
        self.assertFalse(usable('投资款8.00费用1.00合计9.00'))

    def test_segment_requires_both_periods(self):
        rows = [dict(rev='r' + i, cost='c' + i, dimension='product', label=i) for i in ('1', '2')]
        pairs = dict(rev=(11, 12), cogs=(7, 8), r1=(5, 5), r2=(6, 7), c1=(3, 4), c2=(4, 4))

        class Book:
            pair = staticmethod(pairs.get)

        ledger = dict(
            segments=rows, facts={k + s: dict(source_cells=[1]) for k in pairs for s in ('', '_prior')}
        )
        self.assertEqual(comparable(ledger, Book), rows)
        pairs['c2'] = (4, 5)
        self.assertFalse(comparable(ledger, Book))
        pairs['c2'] = None
        self.assertFalse(comparable(ledger, Book))
        pairs['c2'] = (4, 4)
        rows[1]['dimension'] = 'region'
        self.assertFalse(comparable(ledger, Book))
