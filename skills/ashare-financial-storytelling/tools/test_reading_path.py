"""Synthetic negative cases for the offline article, independent of frozen issuers."""

import unittest
from decimal import Decimal as D
from types import SimpleNamespace
from panel_review import reconcile, view
from economic_tables import read_tables
from notes_extract import num, NotANumber


class Reading(unittest.TestCase):
    def test_no_invented_other(self):
        p = dict(
            kind='realization',
            source=None,
            blocks={'甲': ['a'], '乙': ['b']},
            keys=['a', 'b', 'net_profit', 'cfo'],
            rows=[['利润', '10'], ['甲', '6'], ['乙', '-1'], ['现金', '15']],
        )
        facts = dict(net_profit=D(10), a=D(6), b=D(-1), cfo=D(15))
        reconcile(p, facts, [], {})
        p['rows'][1][1] = '8'
        p['rows'][2][1] = '-3'
        with self.assertRaisesRegex(ValueError, 'CASH_GROUP'):
            reconcile(p, facts, [], {})
        p['blocks']['乙'] = ['a']
        with self.assertRaisesRegex(ValueError, 'CASH_COMPONENTS'):
            reconcile(p, facts, [], {})

    def test_dimension_is_exhaustive(self):
        text = '单位：元\n主营业务分地区情况\n营业收入\n营业成本\n北方\n80.00\n40.00\n50.00\n南方\n20.00\n5.00\n75.00\n合计\n100.00\n45.00\n55.00'
        ledger = dict(
            issuer=dict(fiscal_period='2025FY', filing_sha256='a' * 64), facts=dict(rev=dict(yuan='100'))
        )

        def tables(raw):
            return read_tables([SimpleNamespace(get_text=lambda: raw)], ledger)

        self.assertEqual(len(tables(text)), 1)
        for bad in [
            text.replace('单位：元', '单位：万元'),
            text.replace('45.00', '44.00'),
            text.replace('北方', '南方'),
        ]:
            self.assertEqual(tables(bad), [])
        ledger['issuer']['restatement_review_required'] = True
        self.assertEqual(tables(text), [])

    def test_zero_missing(self):
        self.assertEqual(num('0.00'), 0)
        for x in ['', '—', '无']:
            self.assertRaises(NotANumber, num, x)

    def test_geometry_and_omission(self):
        panel = dict(kind='cost', rows=[['费用', '-100000000']], question='费用变化', answer='减少')
        story = dict(panels=[panel], discussion=[], cover=dict(title='文', dek='文'))
        row = ['费用', ['-1.00亿'], [[2, 96]], True]
        data = [['panel-0', '费用变化', '减少', [row]]]

        class Page:
            def locator(self, _):
                return self

            def inner_text(self):
                return '文'

            def all_inner_texts(self):
                return []

            def evaluate_all(self, _):
                return data

        view(Page(), story)
        row[2] = [[2, 90]]
        with self.assertRaisesRegex(ValueError, 'PANEL_SCALE'):
            view(Page(), story)
        row[1] = ['+1.00亿']
        with self.assertRaisesRegex(ValueError, 'PANEL_VALUE'):
            view(Page(), story)
        data.clear()
        with self.assertRaisesRegex(ValueError, 'PANEL_COUNT'):
            view(Page(), story)


class OriginalLayouts(unittest.TestCase):
    def test_centered_reference(self):
        from statement_extract import labelled_rows, norm
        rows = [dict(y=12, label='经营活动产生的现金流', numbers=[]),
                dict(y=19, label='附注七（91）（1）', numbers=[1, 2]),
                dict(y=26, label='量净额', numbers=[])]
        expected = '经营活动产生的现金流量净额'
        self.assertEqual(norm(labelled_rows(rows, 'cf')[0]['label']), expected)
        rows[2]['y'] = 32
        self.assertNotEqual(norm(labelled_rows(rows, 'cf')[0]['label']), expected)
        rows[2].update(y=26, numbers=[3])
        self.assertNotEqual(norm(labelled_rows(rows, 'cf')[0]['label']), expected)

    def test_foreign_cover(self):
        from delivery_audit import filing_cover
        def check(second):
            wrapper = '香港聯合交易所 股份代號 甲集團 上海證券交易所 2025年年度報告（A股）'
            doc = [SimpleNamespace(get_text=lambda: wrapper), SimpleNamespace(get_text=lambda: second)]
            return filing_cover(doc, '123456', '甲集團', '2025FY')
        original = '甲集团 2025年年度报告 公司代码：123456 重要提示'
        self.assertTrue(check(original))
        for old, new in [('甲', '乙'), ('2025', '2024'), ('123456', '123457')]:
            self.assertFalse(check(original.replace(old, new)))
        self.assertFalse(check(original + '证券代码：123457'))


class Counterfactual(unittest.TestCase):
    def test_larger_offset_cannot_explain_direction(self):
        from research_panels import cash_driver
        rows = [['存货', '90'], ['经营性应付', '-60'], ['经营性应收', '-20']]
        self.assertEqual(cash_driver(rows, D('-12')), rows[1])
        self.assertEqual(cash_driver(rows[::-1], D('12')), rows[0])
        self.assertIsNone(cash_driver(rows, D(0)))
        self.assertIsNone(cash_driver(rows[:1], D('-1')))

    def test_chinese_note_in_wrapped_caption(self):
        from statement_extract import norm
        self.assertEqual(norm('营业收入（六十一）'), '营业收入')
        self.assertEqual(norm('公允价值变动收益（损失以“-”号填（七十）列）'), '公允价值变动收益')
        self.assertNotEqual(norm('母公司营业收入（六十一）'), '营业收入')

    def test_volume_scale_in_product_name(self):
        from material_notes import extract
        for unit in ('万吨', '吨', '百万平方米'):
            page = SimpleNamespace(get_text=lambda: '产销量情况分析表销售量（%）玻璃' + unit +
                                   '123.45122.1245.1212.5612.3411.23')
            notes = extract([page], dict(issuer=dict(fiscal_period='2025FY', filing_sha256='a'*64), facts={}))
            self.assertEqual(notes['records'][0]['unit'], unit + '、%')

    def test_continuation_needs_both_cash_totals(self):
        pages = ['现金流量表补充资料\n单位：元\n本期金额\n上期金额',
                 '经营性应收项目的减少（增加以\n负号填列）\n1.00\n2.00\n经营性应付项目的增加（减少以负号填列）\n3.00\n4.00\n经营活动产生的现金流量净额\n9.00\n8.00']
        ledger = dict(issuer=dict(fiscal_period='2025FY', filing_sha256='a'*64),
                      facts=dict(cfo=dict(yuan='9'), cfo_prior=dict(yuan='8')))
        def run():
            return read_tables([SimpleNamespace(get_text=lambda s=s:s) for s in pages], ledger)
        self.assertEqual(run()[0]['rows'][0]['page'], 2)
        pages[1] = pages[1].replace('8.00', '7.00')
        self.assertEqual(run(), [])

    def test_cash_note_number(self):
        from statement_extract import norm
        self.assertEqual(norm('六、期末现金及现金等价物余额53(4)'), '期末现金及现金等价物余额')
        self.assertNotEqual(norm('期末现金及现金等价物余额53.40'), '期末现金及现金等价物余额')
