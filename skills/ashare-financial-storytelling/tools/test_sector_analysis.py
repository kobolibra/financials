"""Adversarial testing at the ledger boundary. No publication approval implied."""
import unittest
from decimal import Decimal as D

from analysis_workbook import Book, build, markdown, segments
from test_analysis_workbook import load
from sector_analysis import analyse


def example(sector, **pairs):
    ledger = dict(issuer=dict(code='000000', industry=sector, fiscal_period='2026H1'), facts={})
    for key, amounts in pairs.items():
        for suffix, period, amount in zip(('', '_prior'), ('2026H1', '2025H1'), amounts):
            ledger['facts'][key+suffix] = dict(period=period, type='flow', scope='consolidated',
                currency='CNY', unit='元', classification='DISCLOSED', yuan=str(amount), page=23,
                source_cells=[dict(printed=str(amount))])
    return ledger


class SectorTests(unittest.TestCase):
    def test_interest_income_and_cost_do_not_double_count(self):
        ledger = load('600036')
        row = build(ledger)['sector_tests'][0]
        self.assertEqual(D(row['change']), D('2646000000'))
        self.assertEqual(sum(map(D, row['effects'])), D(row['change']))
        self.assertIn('只固定利息收入', markdown(build(ledger)))
        ledger['facts']['nii_prior']['yuan'] = '123'
        self.assertNotIn('prior', build(ledger)['sector_tests'][0])
        ledger['facts']['nii']['yuan'] = '123'
        self.assertNotIn('current', build(ledger)['sector_tests'][0])

    def test_unsupported_publication_still_has_scoped_research(self):
        ledger = example('insurance', insurance_revenue=(100,110), insurance_expense=(90,120),
                         premium_total=(888,777), rev=(99,88), cogs=(22,11))
        wb = build(ledger)
        self.assertTrue(wb['route_blockers'])
        self.assertNotIn('gross_profit', [r['key'] for r in wb['headline']])
        self.assertNotIn('premium_total', wb['sector_tests'][0]['keys'])
        row = wb['sector_tests'][0]
        self.assertEqual(row['effects'], ['-10','30'])
        self.assertEqual((row['hold_left'],row['hold_right']), ('20','-20'))
        self.assertIn('分保前服务差额', markdown(wb))

    def test_mark_to_market_can_offset_realized_income(self):
        row = analyse(example('securities', investment_income=(32,10), fair_value=(-42,0)), [])[0]
        self.assertEqual(row['current']['yuan'][-1], '-10')
        self.assertEqual(row['change'], '-20')

    def test_developer_does_not_use_contracted_sales_as_revenue(self):
        ledger = example('房地产', rev=(13,16), cogs=(19,15), contract_liabilities=(100,100))
        t, = analyse(ledger, [])
        self.assertEqual(t['id'], 'delivery')
        self.assertEqual(t['current']['yuan'][-1], '-6')

    def test_missing_or_noncomparable_input_removes_scenarios(self):
        for change in [dict(scope='parent'), dict(period='2025Q1'), dict(unit='万元'),
                       dict(page=None), dict(source_cells=[]), dict(yuan='NaN'), dict(type='stock')]:
            ledger = example('industrial', cfo=(10,9), net_profit=(5,4))
            ledger['facts']['cfo_prior'].update(change)
            t = analyse(ledger, [])[0]
            self.assertIn('current', t)
            self.assertNotIn('hold_left', t)
            self.assertNotIn('prior', t)

    def test_restated_or_mixed_cashflows(self):
        ledger = example('industrial', cfo=(10,9), net_profit=(5,4))
        ledger['issuer']['restatement_review_required'] = True
        self.assertNotIn('prior', analyse(ledger, [])[0])
        self.assertNotIn('cash', [t['id'] for t in analyse(ledger,
            ['INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED'])])

    def test_prior_offsetting_error_still_blocks_partition(self):
        ledger = load('300570')
        for s in ledger['segments']:
            for key in (s['rev'],s['cost']):
                ledger['facts'][key+'_prior'] = dict(ledger['facts'][key], period='2025H1')
        for key in ('rev','cogs'):
            ledger['facts'][key+'_prior'] = dict(ledger['facts'][key], period='2025H1')
        self.assertEqual(segments(Book(ledger))['prior_period_by_segment'], 'AVAILABLE')
        for kind in ('rev','cost'):
            fact = ledger['facts'][ledger['segments'][0][kind]+'_prior']
            fact['yuan'] = str(D(fact['yuan']) + 1)
        part = segments(Book(ledger))
        self.assertTrue(part['current_reconciled'])
        self.assertFalse(any('gp_delta_yuan' in r for r in part['rows']))


class ProfileRegression(unittest.TestCase):
    def test_dev_inventory_wording_blocks_industrial_delivery(self):
        import research_capabilities as rc
        texts = {19: '存货拟开发产品在建开发产品已完工开发产品',
                 **{p:'房地产开发销售' for p in range(1,7)}}
        ledger = example('general', rev=(120,110), cogs=(114,97))
        ledger['issuer']['sector_text_signals'] = rc.text_sector_signals(texts)
        wb = build(ledger)
        self.assertEqual(wb['sector_route'], 'real_estate')
        self.assertIn('REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION', wb['route_blockers'])
        self.assertEqual([t['id'] for t in wb['sector_tests']], ['delivery'])
        self.assertNotIn('diagnostics', wb)

    def test_cross_listing_boundaries(self):
        from start_report import listing_codes, profile_codes
        self.assertEqual(listing_codes(['A股：上交所；股票代码：600001\nH股：香港；股票代码：01234\n1.2.3']), {'600001'})
        self.assertFalse(listing_codes(['股票代码\n01234\n1.2.3']))
        self.assertEqual(listing_codes(['股票代码\n000123（A股）、0123（H\n股）']), {'000123'})
        profile = '公司股票简况\n股票种类\n股票上市交易所\n股票简称\n股票代码\nA股\n上交所\n示例\n600001.SH'
        self.assertEqual(profile_codes([profile]), {'600001'})
        for a,b in [('公司股票简况','对外投资'),('A股','H股'),('.SH','.SZ')]:
            self.assertFalse(profile_codes([profile.replace(a,b)]))

    def test_legal_name_requires_explicit_field(self):
        from start_report import legal_names
        self.assertEqual(legal_names(['释义\n其他集团股份有限公司\n公司的中文名称\n示例股份有限公司（简称“示例”）']),
                         {'示例股份有限公司'})
        self.assertFalse(legal_names(['子公司名称\n示例股份有限公司']))

    def test_short_annual_cover_requires_matching_headers(self):
        from fin_intake import detect_identity
        from types import SimpleNamespace
        def pages(*strings):
            return [SimpleNamespace(get_text=lambda s=s:s) for s in strings]
        annual = '示例公司 600001\n2025\n年報'
        header = '二零二五年年报'
        self.assertEqual(detect_identity(pages(annual, header, header),'600001')['fiscal_period'],'2025FY')
        for doc in (pages(annual,header),pages(annual+'\n摘要',header,header),
                    pages(annual,'二零二四年年报','二零二四年年报')):
            with self.assertRaises(SystemExit):
                detect_identity(doc,'600001')


class SectorBridgeTests(unittest.TestCase):
    def test_two_level_bank_bridge_rejects_equal_errors_and_unpaired_rows(self):
        from sector_analysis import bank_revenue
        from evidence_spread import revenue_exhibit
        ledger = example('bank', rev=(40, 50), nii=(35, 30), fee_net=(10, 15),
                         fin_interest_income=(70, 80), fin_interest_expense=(35, 50),
                         investment_income=(-5, 5))
        proof = bank_revenue(Book(ledger))
        self.assertEqual(proof['status'], 'EXACT')
        self.assertIn('投资收益', revenue_exhibit(proof))
        proof['rows'][0]['change'] = '9'
        with self.assertRaisesRegex(ValueError, 'BANK_CHANGE_DRIFT'):
            revenue_exhibit(proof)
        for k in ('rev', 'rev_prior'):
            ledger['facts'][k]['yuan'] = str(int(ledger['facts'][k]['yuan']) + 1)
        self.assertEqual(bank_revenue(Book(ledger))['status'], 'IDENTITY_MISMATCH')
        del ledger['facts']['investment_income_prior']
        self.assertEqual(bank_revenue(Book(ledger))['status'], 'INPUT_MISSING')

    def test_general_format_brokerage_never_falls_back_to_industrial_cash(self):
        from research_capabilities import research_route
        ledger = example('securities', rev=(20, 20), nii=(42, 30), fee_net=(50, 30),
                         fincf_brokerage_in=(8, 7), investment_income=(10, 4), fair_value=(-2, 3))
        ledger['issuer'].update(industry='', statement_format='general')
        wb = build(ledger)
        self.assertEqual(wb['sector_route'], 'securities')
        self.assertEqual([r['id'] for r in wb['sector_tests']], ['markets'])
        self.assertNotIn('profit_bridge', wb)
        def interest():
            return next(r for r in research_route(ledger, 'securities')['checks'] if r['id']=='credit_interest')
        self.assertEqual(interest()['yuan'], '42')
        ledger['facts'].update(example('securities', fin_interest_income=(90, 80),
                                      fin_interest_expense=(47, 50))['facts'])
        self.assertEqual(interest()['status'], 'IDENTITY_MISMATCH')

    def test_funding_signed_outflows_do_not_inflate_surplus(self):
        from sector_analysis import funding_cover
        amounts = dict(op_inflow=120, op_outflow=-40, cfo=80, invest_inflow=5, invest_outflow=-40,
                       cfi=-35, cash_capex=-30, fin_inflow=20, fin_outflow=-75, cff=-55, dividend_interest=-60)
        ledger = example('industrial', **{k:(v,v) for k,v in amounts.items()})
        ledger['issuer']['filing_sha256']='a'*64
        for k in amounts:
            ledger['facts'][k].update(source_sha256='a'*64, measure_basis='cf:'+k,source_row_label=k)
        proof = funding_cover(Book(ledger))
        self.assertEqual(proof['after_distribution_and_interest_yuan'], '-10')
        ledger['facts']['cash_capex']['yuan']='30'
        self.assertEqual(funding_cover(Book(ledger))['status'], 'SIGN_OR_SUBTOTAL_CONFLICT')

    def test_asset_quality_excerpt_requires_current_scope(self):
        from bank_candidate import quality_quote
        from types import SimpleNamespace
        def quote(text):
            return quality_quote([SimpleNamespace(get_text=lambda:text)])
        self.assertIsNone(quote('截至报告期末，公司零售贷款不良贷款率为1.3%，与上年末持平'))
        sentence='截至报告期末，本集团不良贷款率为1.3%，与上年末持平'
        self.assertEqual(quote(sentence+'。'),dict(page=1,text=sentence))

    def test_change_axis_replays_raw_geometry_and_original_expression(self):
        import sys
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'research/shared'))
        from source_publication import chart
        from editorial_geometry import check_editorial_svg
        from source_publication_audit import check_vector_source
        ledger=example('bank',nii=(95,100),fin_interest_income=(120,110),fin_interest_expense=(25,10))
        ledger['source']={'original_bytes_sha256':'a'*64}
        fig=dict(family='signed_bridge',question='变动？',_change_axis=True,
                 rows=[['原值','nii_prior','start'],['收息',[['fin_interest_income',1],['fin_interest_income_prior',-1]],'step'],
                       ['付息',[['fin_interest_expense',-1],['fin_interest_expense_prior',1]],'step'],['现值','nii','total']])
        for mobile in (True,False):
            markup=chart(ledger,fig,mobile)
            self.assertIn('同比起点',markup)
            check_editorial_svg(markup,issuer='000000',pdf_sha256='a'*64)
            check_vector_source(markup,ledger)

    def test_composite_change_axis_and_abs_cash_axis(self):
        from pathlib import Path
        import sys
        import xml.etree.ElementTree as ET
        sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'research/shared'))
        from source_publication import chart
        from source_publication_audit import check_vector_source
        ledger=example('industrial',rev=(105,100),cogs=(53,50),cash_open=(40,32),cash_close=(42,40))
        ledger['source']={'original_bytes_sha256':'a'*64}
        for start,end,first,last in [([['rev_prior',1],['cogs_prior',-1]],[['rev',1],['cogs',-1]],0,2),
                                     ('cash_open','cash_close',40,42)]:
            fig=dict(family='signed_bridge',question='变动？',_change_axis=True,
                     rows=[['起点',start,'start'],['变动',[['rev',1],['rev_prior',-1],['cogs_prior',1],['cogs',-1]],'step'],
                           ['终点',end,'total']])
            svg=chart(ledger,fig,True)
            check_vector_source(svg,ledger)
            amounts=[D(x.get('data-signed-yuan')) for x in ET.fromstring(svg).iter() if x.get('data-signed-yuan')]
            self.assertEqual(amounts,[first,2,last])
