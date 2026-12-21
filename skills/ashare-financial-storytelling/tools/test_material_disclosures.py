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
        with self.assertRaisesRegex(ValueError, 'PRESENTATION_ENDPOINTS'):
            audit(dict(record, kind='presentation'))
        item = dict(kind='exception', status='披露', text='该项目同比增加2元', evidence=[0], pages=[1])
        data['findings'] = [item]
        with self.assertRaisesRegex(ValueError, 'LEVEL_AS_CHANGE'):
            audit(record)
        item.update(kind='cash_reason', status='复算', text='公司解释证明回款改善')
        with self.assertRaisesRegex(ValueError, 'NARRATIVE_CAUSATION'):
            audit(record)

    def test_audit_procedure_is_not_a_cost_explanation(self):
        from material_notes import extract
        from types import SimpleNamespace
        page = SimpleNamespace(get_text=lambda: '毛利率波动分析，主要产品收入成本比较等分析性程序。'
                               '营业成本变动原因说明：主要系运费支出增加所致。'
                               '管理费用变动原因说明：主要系将摊销由管理费用重分类至主营业务成本。')
        ledger = dict(issuer=dict(fiscal_period='2025FY', filing_sha256='a' * 64), facts={})
        notes = extract([page], ledger)['records']
        self.assertEqual([n['printed'] for n in notes if n['kind'] == 'cost_reason'],
                         ['营业成本变动原因说明：主要系运费支出增加所致。'])
        self.assertTrue(next(n for n in notes if n['kind']=='presentation')['printed'].startswith('管理费用变动'))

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


class OriginalCaptions(unittest.TestCase):
    def test_caption_requires_adjacent_anchor(self):
        from notes_extract import wrapped_caption
        from material_review import verify_captions

        words = [(4, y, 26, y + 8, s) for y, s in [(10, '柔性'), (23, '复合'), (36, '材料')]]
        cell = dict(printed='120.00', bbox=[40, 23, 98, 31])
        text = '柔性复合材料120.00'
        self.assertEqual(wrapped_caption(words, text, '复合', cell), '柔性复合材料')
        self.assertEqual(wrapped_caption(words, '柔性复合材料121.00', '复合', cell), '复合')

        class Page:
            def get_text(self):
                return text

        fact = dict(page=1, source_cells=[cell], source_row_label='复合', yuan='120', period='2025FY')
        ledger = dict(
            segments=[dict(label='复合', rev='a')],
            facts=dict(a=fact, b=dict(fact, source_row_label='柔性复合材料')),
        )
        with self.assertRaisesRegex(ValueError, 'TRUNCATED_SOURCE_LABEL'):
            verify_captions([Page()], ledger)

    def test_volume_header_can_cross_one_page(self):
        from material_notes import extract

        class Page:
            def __init__(self, text):
                self.text = text

            def get_text(self):
                return self.text

        pages = [
            Page('产销量情况分析表 生产量 销售量 库存量'),
            Page('复合材料 吨 110.00 101.00 9.00 10.00 1.00 3.50'),
        ]
        ledger = dict(issuer=dict(fiscal_period='2025FY', filing_sha256='x' * 64), facts={})
        (row,) = extract(pages, ledger)['records']
        self.assertEqual((row['kind'], row['page'], row['header_page']), ('volume', 2, 1))

    def test_restated_cash_table_must_close_both_columns(self):
        from material_review import check_cash_columns

        labels = [
            '经营活动现金流入小计',
            '购买商品、接受劳务支付的现金',
            '支付给职工及为职工支付的现金',
            '支付的各项税费',
            '支付其他与经营活动有关的现金',
            '经营活动现金流出小计',
            '经营活动产生的现金流量净额',
        ]

        def check(old_tax=1, original=6, sign='-'):
            rows = []
            for label, x, y in zip(labels, [10, 4, 1, 2, 1, 8, 2], [11, 3, 1, old_tax, 1, 6, 5]):
                rows.append(
                    dict(
                        row=label,
                        printed=label + f'{x}00000000.00{y}00000000.00',
                        scope='合并',
                        unit='元',
                        column='本期、比较期（与调整后经营净额勾稽）',
                        comparison_period='20259M',
                        current_yuan=str(x * 10**8),
                        comparison_yuan=str(y * 10**8),
                    )
                )
            body = (
                '购货及劳务-1.0000亿元，税费'
                + sign
                + '1.0000亿元，职工及其他0.0000亿元，经营流入-1.0000亿元，合计-3.0000亿元。不能据此识别各分项的重述金额或业务原因。'
            )
            check_cash_columns(
                rows,
                body,
                ''.join(r['printed'] for r in rows),
                [2 * 10**8, original * 10**8, 5 * 10**8],
                '20269M',
            )

        check()
        for bad, reason in [(dict(old_tax=2), 'SUM'), (dict(original=5), 'VERSION'), (dict(sign=''), 'SIGN')]:
            with self.assertRaisesRegex(ValueError, 'CASH_BRIDGE_' + reason):
                check(**bad)
