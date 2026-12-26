"""FIN-6: finance-company separation, sector research routes, business signals and comparative headers."""
import unittest
from copy import deepcopy
from decimal import Decimal as D

import analysis_workbook as aw
import comparison_basis as cb
import research_capabilities as rc
import sector_analysis as sa

SHA = 'b' * 64


def fact(yuan, period, page, kind='flow'):
    return dict(type=kind, period=period, page=page, yuan=str(yuan), scope='consolidated', currency='CNY',
                unit='元', classification='DISCLOSED', source_cells=[{'bbox': [0, 0, 1, 1], 'printed': str(yuan)}],
                source_sha256=SHA)


def industrial_group(close=True):
    facts = {}
    flows = dict(rev=1000, cogs=600, operating_profit=200, pretax=200, net_profit=150, parent_net=140,
                 adjusted_parent=130, cash_capex=50,
                 sales_cash=900, other_op_in=20, fincf_deposits_in=300, fincf_interest_fee_in=30,
                 op_inflow=1250, purchase_cash=500, employee_cash=100, tax_paid=50,
                 fincf_loans_out=200, fincf_interest_fee_out=10, op_outflow=860, cfo=390)
    if not close:
        flows['op_inflow'] = 1300  # an unrecognised inflow row: the section does not close
        flows['cfo'] = 440
    for key, value in flows.items():
        page = 50 if key in ('rev', 'cogs', 'operating_profit', 'pretax', 'net_profit', 'parent_net', 'adjusted_parent') else 55
        facts[key] = fact(value, '2025FY', page)
        facts[key + '_prior'] = fact(value * 9 // 10 if key not in ('op_inflow', 'op_outflow', 'cfo') else value * 9 // 10, '2024FY', page)
    # keep prior subtotals closed exactly
    for side in ('_prior',):
        rows_in = sum(D(facts[k + side]['yuan']) for k in ('sales_cash', 'other_op_in', 'fincf_deposits_in', 'fincf_interest_fee_in'))
        rows_out = sum(D(facts[k + side]['yuan']) for k in ('purchase_cash', 'employee_cash', 'tax_paid', 'fincf_loans_out', 'fincf_interest_fee_out'))
        if not close:
            rows_in += 45
        facts['op_inflow' + side]['yuan'] = str(rows_in)
        facts['op_outflow' + side]['yuan'] = str(rows_out)
        facts['cfo' + side]['yuan'] = str(rows_in - rows_out)
    facts['deposits'] = fact(5000, '2025-12-31', 40, 'stock')
    return {'issuer': {'code': '000001', 'fiscal_period': '2025FY', 'comparative_period': '2024FY',
                       'accounting_format': 'general'},
            'source': {'original_bytes_sha256': SHA}, 'facts': facts}


class FinanceCompanySeparation(unittest.TestCase):
    def test_separable_rows_are_removed_and_disclosed(self):
        ledger = industrial_group()
        plan = rc.adopt_financial_subsidiary_cash(ledger)
        self.assertEqual(plan['status'], 'SEPARATED')
        record = plan['periods']['2025FY']
        # 390 - (300 + 30) + (200 + 10) = 270
        self.assertEqual((record['adjustment_yuan'], record['adjusted_cfo_yuan']), ('-120', '270'))
        self.assertEqual(ledger['facts'][rc.ADJUSTED_CFO]['classification'], 'DERIVED')
        assessed = rc.assess(ledger)
        self.assertNotIn('INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED', assessed['blockers'])
        self.assertEqual(assessed['financial_subsidiary_adjustment']['status'], 'SEPARATED')
        tests = {t['id']: t for t in sa.analyse(ledger, assessed['blockers'])}
        self.assertEqual(tests['cash']['keys'][1], rc.ADJUSTED_CFO)
        self.assertEqual(tests['cash']['current']['yuan'], ['150', '270', '-120'])
        book = aw.Book(ledger)
        self.assertEqual(aw.cash(book)['financial_subsidiary_adjustment']['cfo_key'], rc.ADJUSTED_CFO)

    def test_tampered_or_unclosed_rows_still_block(self):
        ledger = industrial_group(close=False)
        self.assertEqual(rc.adopt_financial_subsidiary_cash(ledger)['status'], 'NOT_SEPARABLE')
        blockers = rc.assess(ledger)['blockers']
        self.assertIn('INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED', blockers)
        self.assertEqual([t['id'] for t in sa.analyse(ledger, blockers)], ['quality', 'gross'])
        ledger = industrial_group()
        rc.adopt_financial_subsidiary_cash(ledger)
        ledger['facts'][rc.ADJUSTED_CFO]['yuan'] = '390'  # a stored adjustment must re-derive from the rows
        self.assertIn('INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED', rc.assess(ledger)['blockers'])


class SectorResearchRoutes(unittest.TestCase):
    def securities(self):
        facts = {k: fact(v, '2025FY', 30) for k, v in dict(fee_net=500, investment_income=300, fair_value=-50,
                                                            fin_interest_income=200, fin_interest_expense=120,
                                                            cfo=900, fincf_brokerage_in=600).items()}
        facts.update({k: fact(v, '2025-12-31', 28, 'stock') for k, v in dict(assets=10000, brokerage_payable=2000,
                                                                              equity=2000).items()})
        return {'issuer': {'code': '000002', 'fiscal_period': '2025FY', 'comparative_period': '2024FY',
                           'accounting_format': 'securities'},
                'source': {'original_bytes_sha256': SHA}, 'facts': facts}

    def test_securities_workbook_only_with_undisclosed_list(self):
        plan = rc.assess(self.securities())
        self.assertNotEqual(plan['publication_route'], rc.AUTHORING_ROUTES.get('industrial'))
        self.assertIn('SECTOR_SPECIFIC_EDITORIAL_ADAPTER_NOT_PROVEN', plan['blockers'])
        route = plan['research_route']
        self.assertEqual((route['route'], route['publication']), ('SECURITIES_RESEARCH_WORKBOOK_ONLY', 'BLOCKED_RESEARCH_WORKBOOK_ONLY'))
        checks = {c['id']: c for c in route['checks']}
        self.assertEqual(checks['leverage']['value'], '4.0000')
        self.assertEqual(checks['cfo_ex_brokerage']['yuan'], '300')
        self.assertEqual(checks['proprietary']['yuan'], '250')
        self.assertIn('净资本与风险覆盖率', route['undisclosed'])
        with self.assertRaises(SystemExit):
            rc.require_editorial_v2(self.securities())

    def test_missing_input_is_listed_not_estimated(self):
        ledger = self.securities()
        del ledger['facts']['brokerage_payable']
        checks = {c['id']: c for c in rc.assess(ledger)['research_route']['checks']}
        self.assertEqual(checks['leverage']['status'], 'INPUT_MISSING')
        self.assertIn('brokerage_payable', checks['leverage']['missing_fact_keys'])

    def test_insurance_and_property_routes(self):
        ins = self.securities()
        ins['issuer']['accounting_format'] = 'insurance'
        ins['facts'].update(insurance_revenue=fact(800, '2025FY', 31), insurance_expense=fact(600, '2025FY', 31))
        route = rc.assess(ins)['research_route']
        self.assertEqual(route['route'], 'INSURANCE_RESEARCH_WORKBOOK_ONLY')
        self.assertEqual({c['id']: c for c in route['checks']}['service_result']['yuan'], '200')
        self.assertIn('综合/核心偿付能力充足率', route['undisclosed'])
        prop = industrial_group()
        prop['facts'].pop('deposits')
        prop['issuer']['industry'] = '房地产开发'
        prop['facts']['contract_liabilities'] = fact(3000, '2025-12-31', 41, 'stock')
        plan = rc.assess(prop)
        self.assertEqual(plan['sector_route'], 'real_estate')
        self.assertEqual(plan['research_route']['route'], 'REAL_ESTATE_RESEARCH_WORKBOOK_ONLY')
        self.assertEqual({c['id']: c for c in plan['research_route']['checks']}['backlog_cover']['value'], '3.0000')
        self.assertNotIn(plan['publication_route'], rc.AUTHORING_ROUTES.values())


class BusinessSignals(unittest.TestCase):
    def test_text_cues_need_many_pages(self):
        self.assertEqual(rc.business_text_signals({1: '软件订阅云服务', 2: '原煤产量'}), {})
        # passing words (无人矿山, 核电发电量的提升, 矿山复垦义务) are not an operating-data table
        self.assertEqual(rc.business_text_signals({n: '无人矿山；核电发电量的提升；矿山复垦义务146,983' for n in range(1, 9)}), {})
        software = {n: '软件业务订阅收入云服务' for n in range(1, 7)}
        resources = {n: '商品煤产量1,234.5万吨' for n in range(10, 14)}
        signals = rc.business_text_signals({**software, **resources})
        self.assertEqual(set(signals), {'software', 'resources'})

    def test_lead_question_changes_for_software_and_resources(self):
        ledger = industrial_group()
        ledger['facts'].pop('deposits')
        ledger['facts']['rd_expense'] = fact(150, '2025FY', 50)
        ledger['issuer']['business_text_signals'] = rc.business_text_signals({n: '软件订阅云服务' for n in range(1, 7)})
        wb = aw.build(ledger)
        self.assertIn('software', wb['business_signals'])
        self.assertIn('合同负债', wb['question_matrix'][0]['question'])
        ledger['facts']['rd_expense']['yuan'] = '10'  # 1% R&D: text alone does not make a software company
        self.assertNotIn('business_signals', aw.build(ledger))
        ledger['issuer']['business_text_signals'] = rc.business_text_signals({n: '原煤产量 3.2亿吨，商品煤销量4.1亿吨' for n in range(1, 5)})
        wb = aw.build(ledger)
        self.assertIn('销量还是单价', wb['question_matrix'][0]['question'])


class ComparativeHeaders(unittest.TestCase):
    def test_released_ledgers_replay_without_fin6_annotations(self):
        import statement_extract as se
        legacy = {'issuer': {}, 'facts': {'rev': {'page': 3, 'yuan': '1'}}}
        current = {'issuer': {'fact_schema': 'EIGHT_FIELD_FACTS_V1'}, 'facts': dict(legacy['facts'])}
        self.assertTrue(se.predates_key(legacy, 'fincf_deposits_in_prior'))
        self.assertFalse(se.predates_key(current, 'fincf_deposits_in'))
        self.assertFalse(se.predates_key(legacy, 'rev'))
        replay = {'page': 3, 'yuan': '1', 'table': '合并利润表', 'table_title_basis': 'PRINTED_TITLE'}
        self.assertTrue(se.replay_matches(legacy, replay, legacy['facts']['rev']))
        self.assertFalse(se.replay_matches(current, replay, current['facts']['rev']))
        self.assertFalse(se.replay_matches(legacy, dict(replay, yuan='2'), legacy['facts']['rev']))
        self.assertFalse(se.replay_matches(legacy, replay, None))
    def test_unit_and_order_are_read_from_the_header(self):
        self.assertEqual(cb.summary_unit_scale('单位：元'), D(1))
        self.assertEqual(cb.summary_unit_scale('单位：人民币万元'), D(10000))
        self.assertIsNone(cb.summary_unit_scale('单位：元 单位：万元'))
        self.assertEqual(cb.comparative_order(['调整前', '调整后'], False), ('调整前', '调整后'))
        self.assertEqual(cb.comparative_order(['调整后', '调整前', '调整后', '调整后', '调整前', '调整后'], True),
                         ('调整后', '调整前'))
        self.assertIsNone(cb.comparative_order(['调整前', '调整前'], False))

    def test_restated_rule_archives_the_original_cell(self):
        ledger = {'facts': {'rev': fact(100, '2025FY', 50), 'rev_prior': fact(90, '2024FY', 50)},
                  'source': {'original_bytes_sha256': SHA}}
        cells = [{'printed': '100.00'}, {'printed': '90.00'}, {'printed': '88.00'}]
        rule = dict(status='restated', method=cb.AUTO_RESTATED_METHOD, evidence_pages=[12], source_cells=cells,
                    original_fact='rev_original', source_sha256=SHA)
        cb.adopt_comparatives(ledger, {'rev': deepcopy(rule)})
        self.assertEqual(ledger['facts']['rev_original']['yuan'], '88.00')
        self.assertEqual(ledger['facts']['rev_original']['disclosure_version'], 'original_before_restatement')
        self.assertEqual(ledger['facts']['rev_prior']['disclosure_version'], 'restated')


if __name__ == '__main__':
    unittest.main()
