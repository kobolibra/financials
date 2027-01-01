"""Independent table axes, reporting periods and continuation boundaries."""

from decimal import Decimal as D
import unittest
from disclosure_checks import ratio_rows, average_snapshot, interest_columns
from economic_tables import mix_grid
from table_evidence import continued, money_header


def row(*cells, page=1):
    return dict(
        page=page, text=list(cells), boxes=[[i * 100, 10, (i + 1) * 100, 20] for i in range(len(cells))]
    )


class OperatingTables(unittest.TestCase):
    def test_change_of_period_in_one_table(self):
        flow = ['2024年1-6月', '2023年1-6月']
        stock = ['2024年6月30日', '2023年12月31日']
        rows = [
            row('财务指标(%)', *flow),
            row('总资产收益率', '0.8', '0.9'),
            row('财务指标(%)', *stock[::-1]),
            row('总资产收益率', '8', '9'),
            row('成本收入比', '20', '19'),
            row('不良贷款率', '1.1', '1.2'),
        ]
        r = ratio_rows(rows, flow, stock)
        self.assertEqual(r['roa']['values'], ['0.8', '0.9'])
        self.assertEqual(r['efficiency']['dates'], stock)
        self.assertEqual(r['npl']['values'], ['1.2', '1.1'])
        self.assertFalse(ratio_rows([row('财务指标(%)', stock[0], flow[1]), *rows[-2:]], flow, stock))

    def test_single_period_and_continuation(self):
        period = '2024年1-6月'
        rows = [
            row('分类', period, ''),
            row('', '平均余额', '平均利率(%)'),
            row('生息资产', '120', '4'),
            row('贷款', '120', '4'),
            row('企业贷款', '30', '4'),
            row('零售贷款', '90', '4'),
        ]
        extra = [
            row(k, v, '2', page=2)
            for k, v in zip(
                ['付息负债', '存款', '企业活期存款', '储蓄活期存款', '企业定期存款', '储蓄定期存款'],
                ['100', '100', '20', '30', '10', '40'],
            )
        ]

        def read(prefix):
            return average_snapshot(
                continued(rows, [(prefix, extra)]), period, money_header('单位：千元')
            )

        a = read('')
        self.assertEqual(a['values']['生息资产'], ['120000', '4'])
        self.assertNotIn('prior', a)
        for prefix in ('单位：万元', '母公司', '2023年上半年', '另一张表'):
            self.assertIsNone(read(prefix))
        extra[0]['boxes'][1][2] += 5
        self.assertIsNone(read(''))

    def test_flows_without_balance_comparison(self):
        periods = ['本年', '上年']
        rows = [
            row('项目', '本年', '', '上年', ''),
            row('', '金额', '占比', '金额', '占比'),
            row('债券', '17', '100', '20', '100'),
            row('合计', '17', '100', '20', '100'),
        ]

        def read(unit):
            return interest_columns(rows, periods, money_header(unit), [D(17000), D(20000)])

        self.assertEqual(read('单位：人民币千元')['total'], ['17000', '20000'])
        with self.assertRaisesRegex(ValueError, 'INTEREST_CROSS_TABLE_CONFLICT'):
            read('单位：人民币元')
        rows[2]['text'][3] = ''
        self.assertIsNone(read('单位：千元'))

    def test_segment_roles_no_total_partial_and_contamination(self):
        ledger = dict(
            issuer=dict(fiscal_period='2024H1', filing_sha256='a' * 64),
            facts={'rev': dict(yuan='100000'), 'cogs': dict(yuan='75000')},
        )
        rows = [
            row('类别', '成本', '毛利率(%)', '收入', '毛利率同比增减'),
            row('按产品', '', '', '', ''),
            row('甲', '36', '10%', '40', '-1%'),
            row('乙', '39', '35%', '60', '2%'),
            row('分地区', '', '', '', ''),
            row('境内', '36', '10%', '40', '-1%'),
        ]

        def read():
            return mix_grid(rows, money_header('单位：千元'), ledger)

        a, b = read()
        self.assertEqual([a['complete'], b['complete']], [True, False])
        self.assertEqual(a['rows'][0]['amounts'], ['40000', '36000'])
        self.assertNotIn('prior', a['rows'][0])
        rows.append(row('单位：万元', '', '', '', ''))
        with self.assertRaisesRegex(ValueError, 'MIX_SCOPE_CHANGE'):
            read()
        rows.pop()
        rows[2]['text'][2] = '11%'
        with self.assertRaisesRegex(ValueError, 'MIX_MARGIN_CONFLICT'):
            read()

    def test_render_figure_precision_and_common_domain(self):
        from xml.etree import ElementTree as ET
        from editorial_bridge import render_comparison
        from exhibits import render_ratio_dumbbell

        kw = dict(issuer='示例', periods=['2024H1', '2025H1'], pdf_sha256='b'*64)
        svg = render_comparison([('收入', 300, 360, 'rev'), ('费用', -15, -9, 'cost')],
                                '比较', common_scale=True, period_colors=True, **kw)
        bars = [x for x in ET.fromstring(svg).iter() if x.get('data-comparison-pair')]
        self.assertEqual(len(bars), 4)
        self.assertEqual({r.get('data-domain-min') for r in bars}, {'-15'})
        self.assertEqual({r.get('data-domain-max') for r in bars}, {'360'})
        self.assertEqual(bars[0].get('fill'), bars[2].get('fill'))
        self.assertNotEqual(bars[0].get('fill'), bars[1].get('fill'))
        ratio = dict(label='毛利率', prior=D('31.144'), value=D('31.061'),
                     prior_ref={'num':'p','den':'r'}, value_ref={'num':'n','den':'d'})
        for mobile in (True, False):
            plot = render_ratio_dumbbell([ratio], '利润率', period='2025H1', mobile=mobile,
                                         precision=2, adaptive_layout='RATIO_POINTS_V2', **kw)
            self.assertIn('31.14% → 31.06%（-0.08pp）', plot)
