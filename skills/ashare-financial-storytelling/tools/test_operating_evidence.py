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


class ProductAndBrokerEvidence(unittest.TestCase):
    def test_partial_service_split_header(self):
        ledger = dict(issuer=dict(fiscal_period='2025H1', filing_sha256='a'*64),
                      facts={'rev':dict(yuan='100'), 'cogs':dict(yuan='60')})
        grid = [
            row('', '收入','成本','毛利率','毛利率比上','营业收入比上'),
            row('', '', '', '', '年同期增减','年同期增减'),
            row('', '分产品或服务', '', '', '', ''),
            row('甲', '20', '10', '50%', '3%', '-4%'),
            row('乙', '30', '24', '20%', '-5%', '-1%'),
        ]
        read = lambda:mix_grid(grid,money_header('单位：元'),ledger)
        table,=read()
        self.assertEqual(table['scope'],'partial')
        self.assertEqual([x['cells']['points'] for x in table['rows']],['3%','-5%'])
        grid[1]['boxes'][4][0]+=12
        with self.assertRaisesRegex(ValueError,'HEADER_DRIFT'):
            read()
        grid[1]['boxes'][4][0]-=12
        grid[3]['boxes'][3][2]+=100
        with self.assertRaisesRegex(ValueError,'MERGED_AMOUNT'):
            read()

    def test_parent_ratio_same_date(self):
        from financial_scope import capital_rows, RISKS
        rows=[row('项目','本报告期末','上年度末')]
        rows += [row(k+('（%）' if i>=2 else ''),str(a),str(b))
                 for i,(k,a,b) in enumerate(zip(RISKS,[80,40,200,15,120,130],[75,25,300,16,121,128]))]
        data=capital_rows(rows,D(1000),'母公司净资本及风险控制指标')
        self.assertEqual(data['metrics']['净资本']['values'],['80000','75000'])
        self.assertEqual(data['metrics']['风险覆盖率']['values'],['200','300'])
        rows[3]['text'][1]='201'
        with self.assertRaisesRegex(ValueError,'COVERAGE_DRIFT'):
            capital_rows(rows,D(1000),'母公司净资本及风险控制指标')

    def broker(self):
        from financial_scope import RISKS
        from test_fin6_generalization import fact,SHA
        ledger=dict(source=dict(original_bytes_sha256=SHA),
                    issuer=dict(statement_format='securities',filing_sha256=SHA,
                                fiscal_period='20259M',comparative_period='20249M'),
                    financial_scope=dict(model='securities',sha=SHA,risk=dict(scope='parent',
                        metrics=dict.fromkeys(RISKS,True))),facts={})
        f=ledger['facts']
        for suffix,period in [('', '20259M'),('_prior','20249M')]:
            for i,(key,v) in enumerate(dict(total_rev=100,nii=20,fin_interest_income=25,
                    fin_interest_expense=5,fee_net=60,brokerage_fee=28,underwriting_fee=12,
                    asset_management_fee=10,investment_income=30,fair_value=-10,opex_total=40,
                    admin_fin=35,operating_profit=60,nonop_income=2,nonop_expense=2,pretax=60,
                    income_tax=6,net_profit=54,parent_net=54,nci=0,other_op_in=90,op_inflow=90,
                    fincf_margin_financing_out=10,op_outflow=10,cfo=80).items()):
                entry=f[key+suffix]=fact(v,period,7)
                entry['table']='合并现金流量表' if key in ('other_op_in','op_inflow','fincf_margin_financing_out','op_outflow','cfo') else '合并利润表'
                entry['source_cells'][0]['bbox'][1]=i
        return ledger

    def test_securities_parent_and_period_pollution(self):
        from financial_scope import securities_components
        ledger=self.broker()
        f=ledger['facts']
        total,parts=securities_components(ledger)
        self.assertEqual(total,'total_rev')
        self.assertEqual({k for k,_,_ in parts},{'fee_net','nii','investment_income','fair_value'})
        for k,field,bad in [('fee_net','period','2025Q3'),('brokerage_fee','scope','parent'),
                            ('fair_value_prior','yuan','10'),('underwriting_fee','table','母公司利润表'),
                            ('nonop_expense_prior','yuan','2.01'),('income_tax','yuan','6.01'),
                            ('nci_prior','yuan','1'),('op_outflow_prior','yuan','9.99'),
                            ('fincf_margin_financing_out','scope','parent'),
                            ('fincf_margin_financing_out_prior','period','2024Q3')]:
            with self.subTest(k=k):
                before=f[k][field]
                f[k][field]=bad
                with self.assertRaises(ValueError):
                    securities_components(ledger)
                f[k][field]=before
        f['brokerage_fee']['source_cells'][0]['bbox'][1]=1
        with self.assertRaisesRegex(ValueError,'HIERARCHY'):
            securities_components(ledger)

    def test_margin_financing_is_not_interbank_lending(self):
        from statement_extract import CANON_RE, norm
        def keys(label):
            return [k for k,stmt,rx,_ in CANON_RE if stmt=='cf' and rx.match(norm(label))]
        self.assertEqual(keys('融出资金净增加额'),['fincf_margin_financing_out'])
        self.assertEqual(keys('拆出资金净增加额'),['fincf_lent_funds_out'])
        self.assertEqual(keys('融出资金净减少额'),['fincf_margin_financing_in'])
        self.assertEqual(keys('拆入资金净减少额'),['fincf_borrowed_funds_out'])
        for text in ('融出资金','融出资金净增加额减少所致','其中：融出资金净增加额同比变化'):
            self.assertEqual(keys(text),[])

    def test_cash_direction_and_one_sided_disclosure(self):
        from financial_scope import cash_breakdown, cash_grid, securities_components
        from copy import deepcopy
        l=self.broker()
        f=l['facts']
        f['fincf_margin_financing_out']['label']='融出资金净增加额'
        f['other_op_in']['label']='其他经营流入'
        for k in ('fincf_margin_financing_out','op_outflow'):
            f[k]['yuan']='3'
        f['cfo']['yuan']='87'
        securities_components(l)
        self.assertEqual(cash_breakdown(l)[0][0], ('fincf_margin_financing_out',-1,7))
        f['fincf_borrowed_funds_out_prior']=deepcopy(f['fincf_margin_financing_out_prior'])
        f['fincf_borrowed_funds_out_prior'].update(label='拆入资金净减少额（比较期）',yuan='6')
        f['fincf_margin_financing_out_prior']['yuan']='4'
        paired,rest=cash_breakdown(l)
        self.assertEqual(paired[0][2],1)
        self.assertEqual(rest,[(-1,[0,6],[[],['fincf_borrowed_funds_out_prior']])])
        self.assertNotIn('fincf_borrowed_funds_out',f)
        self.assertIn('拆入资金净减少额',cash_grid(l)['rows'][-2][0])
        f['fincf_borrowed_funds_out_prior']['yuan']='6.01'
        with self.assertRaisesRegex(ValueError,'CASH_UNMAPPED'):
            securities_components(l)
        del f['fincf_borrowed_funds_out_prior']
        with self.assertRaisesRegex(ValueError,'CASH_UNMAPPED'):
            securities_components(l)

    def test_counterfactual_follows_winning_line_and_direction(self):
        from financial_scope import revenue_test, parent_bridge, securities_components
        from source_publication import amount
        l=self.broker()
        _,rows=securities_components(l)
        f=l['facts']
        for mark,fee,expected,word in [(8,-3,'fair_value','增长'),(3,-11,'fee_net','下降'),
                                        (7,7,'fee_net','并列'),(3,-3,'fee_net','抵消')]:
            for k,change in [('fair_value',mark),('fee_net',fee),('total_rev',mark+fee)]:
                f[k]['yuan']=str(D(f[k+'_prior']['yuan'])+change)
            lead,name,impact,held,title=revenue_test(l,rows)
            self.assertEqual(lead,expected)
            self.assertEqual(held,mark+fee-impact)
            self.assertIn(word,title)
        for k,d in [('total_rev',30),('opex_total',12),('nonop_income',2),('nonop_expense',3),
                    ('income_tax',5),('nci',1)]:
            f[k]['yuan']=str(D(f[k+'_prior']['yuan'])+d)
        self.assertEqual([amount(l,row[1]) for row in parent_bridge()[1:-1]], [30,-12,-1,-5,-1])

    def test_measured_long_label_preserves_name(self):
        from income_flow_v3 import source_lines
        name='绿色能源变换设备及配套技术服务'
        lines=source_lines(name,13,132)
        self.assertGreater(len(lines),1)
        self.assertEqual(''.join(lines),name)
        self.assertTrue(all(len(s)*13<=132 for s in lines))
