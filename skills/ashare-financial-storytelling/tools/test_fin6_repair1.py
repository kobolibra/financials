"""FIN-6 repair round 1: regressions for the blind-holdout failures (synthetic fixtures only).

Each case reproduces a mechanism, never a company: header units without 单位：, 重述 headers,
split statement cells, financial lines inside 营业总收入, adjusted CFO in the lead, the automatic
delivery capability, front-matter identity, margin tabs and structured delivery receipts.
"""
import json
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

import comparison_basis as cb
import delivery
import delivery_audit as da
import delivery_research as dr
import fact_fields
import fin_intake as fi
import research_capabilities as rc
import start_report
import statement_extract as se
from test_fin6_generalization import fact, industrial_group

sys.path.insert(0, str(fi.ROOT / 'research/shared'))
import dossier_profit_chain as dpc  # noqa: E402
import full_profit_chain as fpc  # noqa: E402


class Page:
    def __init__(self, text, rows=()):
        self.text, self.rows = text, list(rows)

    def get_text(self, *args):
        return self.text


def row(label, *numbers, y=0, x0=300):
    cells = [{'printed': n, 'bbox': [x0 + 60 * i, y, x0 + 50 + 60 * i, y + 8]} for i, n in enumerate(numbers)]
    return {'label': label, 'y': y, 'numbers': cells}


def rows_of(page):
    return page.rows


class StatementUnits(unittest.TestCase):
    def test_header_unit_without_label_word(self):
        self.assertEqual(se.header_unit('截至2026年6月30日止六个月期间人民币千元'), D(1000))
        self.assertEqual(se.header_unit('年6月30日人民币千元'), D(1000))
        self.assertEqual(se.header_unit('单位：元币种：人民币'), D(1))
        self.assertEqual(se.header_unit('（人民币百万元）'), D(1000000))
        self.assertIsNone(se.header_unit('项目附注本期发生额上期发生额'))
        self.assertIsNone(se.explicit_unit('人民币千元'))  # a page-level fallback needs the 单位 label

    def test_segments_read_the_unit_from_a_header_row_with_a_year(self):
        page = Page('合并利润表', [row('合并利润表', y=10),
                                  row('截至2026年6月30日止六个月期间人民币千元', '2026', y=20),
                                  row('营业收入', '1,000', '900', y=40)])
        self.assertEqual(se.segments([page], rows_of, lambda t: t)['_units'], {'is': D(1000)})

    def test_contents_line_is_not_a_statement_title(self):
        self.assertTrue(se.contents_entry(row('合并及银行现金流量表', '8', '-', '9')))
        self.assertFalse(se.contents_entry(row('合并现金流量表')))
        self.assertFalse(se.contents_entry(row('营业收入', '1,000.00')))

    def summary_doc(self, declared='单位：人民币千元'):
        rows = [row('营业收入', '21,047,502', '20,000,000', y=50)]
        return [Page('主要会计数据和财务指标' + declared, rows)]

    def result(self, scale, missing=()):
        return {'facts': {'rev': {'statement': 'is', 'page': 68, 'scale': D(scale),
                                  'current': {'printed': '21,047,502'}}},
                'unit_missing': list(missing)}

    def test_statement_unit_misread_against_summary_is_a_conflict(self):
        check = se.summary_unit_check(self.summary_doc(), self.result(1), rows_of, lambda t: t)
        self.assertEqual([(c['key'], c['summary_unit'], c['statement_unit']) for c in check['conflicts']],
                         [('rev', '1000', '1')])
        check = se.summary_unit_check(self.summary_doc(), self.result(1000), rows_of, lambda t: t)
        self.assertEqual((len(check['confirmed']), check['conflicts']), (1, []))

    def test_unprinted_statement_unit_needs_summary_proof(self):
        check = se.summary_unit_check(self.summary_doc(''), self.result(1, ['is']), rows_of, lambda t: t)
        self.assertEqual(check['unproven'], ['is'])  # no declared summary unit: never default to 元
        check = se.summary_unit_check(self.summary_doc('单位：元'), self.result(1, ['is']), rows_of, lambda t: t)
        self.assertEqual(check['unproven'], [])


class RestatementHeaders(unittest.TestCase):
    def test_header_variants_map_to_before_after(self):
        self.assertEqual(cb.basis_text('2024年重述后重述前'), '2024年调整后调整前')
        self.assertEqual(cb.basis_text('2024年度(已重述)'), '2024年度调整后')
        self.assertEqual(cb.basis_text('已追溯重述'), '已追溯重述')

    def test_restated_summary_row_with_restatement_words_is_verified(self):
        facts = {'rev': fact(294916000000, '2025FY', 155), 'rev_prior': fact(339788000000, '2024FY', 155),
                 'parent_net': fact(52849000000, '2025FY', 156), 'parent_net_prior': fact(55805000000, '2024FY', 156)}
        ledger = {'issuer': {'fiscal_period': '2025FY', 'comparative_period': '2024FY'}, 'facts': facts,
                  'source': {'original_bytes_sha256': 'b' * 64}}
        text = ('主要会计数据单位：百万元2025年2024年重述后重述前本年比上年增减'
                '营业收入294,916339,788338,375-13.2'
                '归属于本公司股东的净利润52,84955,80558,671-5.3基本每股收益')
        rows = [row('营业收入', '294,916', '339,788', '338,375', '-13.2'),
                row('归属于本公司股东的净利润', '52,849', '55,805', '58,671', '-5.3')]
        rules = cb.equal_comparatives(ledger, [Page(text, rows)], rows_of)
        self.assertEqual({k: r['status'] for k, r in rules.items()}, {'rev': 'restated', 'parent_net': 'restated'})
        self.assertTrue(rules['parent_net']['reason'].startswith('归属于本公司股东的净利润'))
        cb.adopt_comparatives(ledger, rules)
        self.assertEqual(ledger['facts']['rev_original']['yuan'], '338375000000')
        self.assertEqual(ledger['facts']['parent_net_original']['source_row_label'], '归属于本公司股东的净利润')

        for key in ('rev', 'parent_net'):
            archive = facts[key + '_original']
            cell = archive['source_cells'][0]
            self.assertEqual(fact_fields.source_unit(archive), '百万元')
            self.assertEqual(D(cell['printed'].replace(',', '')) * D(cell['unit_scale']), D(archive['yuan']))
            self.assertNotIn('unit_scale', rules[key]['source_cells'][2])
            self.assertEqual(cb.require_pair(ledger, key, key + '_prior'), 'restated')
            del cell['unit_scale']
            with self.assertRaisesRegex(ValueError, 'COMPARISON_PROOF_DRIFT'):
                cb.require_pair(ledger, key, key + '_prior')


class SplitCells(unittest.TestCase):
    def test_wrapped_subtotal_with_cells_on_two_rows_is_one_item(self):
        rows = [row('经营活动产生的现金流量净', '12,528,238,721', y=84.5, x0=400),
                row('', '27,831,931,440', y=92.3, x0=300),
                row('额', y=100.1),
                row('收回投资收到的现金', '5,565,892,273', '4,605,407,712', y=132.4)]
        out = se.labelled_rows(rows, 'cf')
        self.assertEqual([se.norm(r['label']) for r in out][:2], ['经营活动产生的现金流量净额', '收回投资收到的现金'])
        self.assertEqual([n['printed'] for n in out[0]['numbers']], ['27,831,931,440', '12,528,238,721'])

    def test_complete_label_or_same_column_is_never_joined(self):
        rows = [row('投资支付的现金', '1.00', y=10), row('', '2.00', y=17)]
        self.assertEqual(len(se.merge_split_cells(rows, lambda label: label == '投资支付的现金')), 2)
        rows = [row('购建固定资产、无形资产和其他', '1.00', y=10), row('', '2.00', y=17)]  # same column
        self.assertEqual(len(se.merge_split_cells(rows, lambda label: False)), 2)


def mixed(**amounts):
    return {'format': 'general', 'notes': [], 'facts': {
        k: {'statement': 'is', 'scale': D(1), 'current': {'printed': str(v)}, 'prior': {'printed': str(v)}}
        for k, v in amounts.items()}}


class FinancialRevenueLines(unittest.TestCase):
    def test_net_financial_lines_close_operating_profit(self):
        result = mixed(total_rev=154, rev=34, nii=33, fee_net=87, cogs=10, fin_interest_expense=5, operating_profit=144)
        ok, bad = se.identities(result)
        self.assertEqual(bad, [])
        self.assertIn('current:营业总收入=营业收入+金融类收入', ok)
        self.assertEqual(se.revenue_parts(result['facts']), ['rev', 'nii', 'fee_net'])
        self.assertNotIn('fin_interest_expense', se.cost_parts(result['facts']))

    def test_gross_finance_company_lines_still_count(self):
        result = mixed(total_rev=110, rev=100, fin_interest_income=6, fee_income=4, cogs=60, fin_interest_expense=2,
                       operating_profit=48)
        self.assertEqual(se.identities(result)[1], [])

    def test_profit_chain_takes_financial_lines_into_the_operating_stage(self):
        facts = {k: {} for k in ('rev', 'cogs', 'fin_interest_income', 'fee_income', 'fin_interest_expense')}
        operating = dpc.statement_stages(facts)[2]
        self.assertEqual([a['terms'] for a in operating['adjustments']][:3],
                         [[['fin_interest_income', 1]], [['fee_income', 1]], [['fin_interest_expense', -1]]])
        netted = dpc.statement_stages({'nii': {}, 'fin_interest_income': {}, 'fin_interest_expense': {}})[2]
        self.assertEqual([a['terms'] for a in netted['adjustments']], [[['nii', 1]]])

    def test_unclosed_stage_is_a_structured_block(self):
        f = {k: {'yuan': str(v), 'period': '2025FY'} for k, v in
             dict(rev=100, operating_profit=50, selling=40, pretax=50, net_profit=50, parent_net=50).items()}
        stage = lambda i, key, adj=(): {'id': i, 'label': i, 'terms': [[key, 1]],
                                         'adjustments': [{'label': a, 'terms': [[a, -1]]} for a in adj]}
        bundle = {'scope': 'consolidated', 'currency': 'CNY', 'unit': '元', 'facts': f, 'period': '2025FY', 'sources': [{'label': '收入', 'terms': [['rev', 1]]}],
                  'stages': [stage('revenue', 'rev'), stage('operating', 'operating_profit', ['selling']),
                             stage('pretax', 'pretax'), stage('net', 'net_profit'), stage('parent', 'parent_net')]}
        with self.assertRaises(fpc.ChainNotClosed) as caught:
            fpc.compile_chain(bundle)
        self.assertEqual(caught.exception.detail['residual'], '-10')
        self.assertEqual(delivery.classify(caught.exception), ('BLOCKED', ['CHAIN_STAGE_NOT_CLOSED']))

    def test_audit_operating_profit_includes_financial_lines(self):
        v = dict(rev=100, fin_interest_income=6, fee_income=4, cogs=60, fin_interest_expense=2, operating_profit=48,
                 assets=10, liabilities=4, equity=6, pretax=48, net_profit=48, income_tax=0, parent_net=48,
                 cfo=1, op_inflow=3, op_outflow=2, cash_close=5, cash_open=4, cfi=0, cff=0)
        story = {'values': {}, 'lead': {'mode': 'none'}}
        with self.assertRaises(ValueError) as caught:  # every subtotal passes; only the lead mode is unknown
            da.accounting({k: D(x) for k, x in v.items()}, story)
        self.assertEqual(str(caught.exception), 'NO_SUPPORTED_ARGUMENT')


class FinancialBusinessRoute(unittest.TestCase):
    def ledger(self, **amounts):
        facts = {k: fact(v, '2026Q3' if False else '20269M', 5) for k, v in amounts.items()}
        return {'issuer': {'fiscal_period': '20269M'}, 'facts': facts}

    def test_financial_lines_dominating_total_revenue_route_to_research(self):
        broker = self.ledger(rev=34, nii=33, fee_net=87)
        broker['facts']['brokerage_payable'] = fact(500, '2026-09-30', 6, 'stock')
        self.assertEqual(rc.financial_business_sector(broker), 'securities')
        group = self.ledger(rev=1000, fin_interest_income=10, fee_income=2)
        self.assertIsNone(rc.financial_business_sector(group))


class AdjustedCashLead(unittest.TestCase):
    def test_lead_uses_the_adjusted_cfo_operands(self):
        ledger = industrial_group()
        rc.adopt_financial_subsidiary_cash(ledger)
        terms = dr.adjusted_cash_terms(ledger)
        self.assertEqual(terms[0], ['cfo', 1])
        self.assertTrue(all(k.startswith('fincf_') for k, _ in terms[1:]))
        story = {'lead': {'mode': 'reinvestment', 'rows': [[dr.ADJUSTED_CASH_LABEL, terms], ['购建付现影响', [['cash_capex', -1]]]]}}
        self.assertEqual(da.cash_row_terms(story), terms)
        story['lead']['rows'][0][1] = [['cfo', 1], ['net_profit', -1]]
        with self.assertRaises(ValueError):
            da.cash_row_terms(story)  # only financial-business cash rows may be taken out

    def test_no_adjustment_without_a_proven_separation(self):
        self.assertIsNone(dr.adjusted_cash_terms(industrial_group(close=False)))


class DeliveryCapability(unittest.TestCase):
    def test_bank_authoring_route_is_not_claimed_by_the_automatic_path(self):
        bank = {'sector_route': 'bank', 'publication_route': rc.AUTHORING_ROUTES['bank'], 'blockers': []}
        self.assertEqual(rc.automatic_delivery(bank, {'statement_format': 'bank'})['status'], 'NOT_SUPPORTED')
        ok = {'sector_route': 'industrial', 'publication_route': rc.AUTHORING_ROUTES['industrial'], 'blockers': []}
        self.assertEqual(rc.automatic_delivery(ok, {'statement_format': 'general'}), {'status': 'SUPPORTED'})
        blocked = dict(ok, publication_route='SECTOR_ADAPTER_OR_EVIDENCE_REQUIRED', blockers=['X_Y'])
        self.assertEqual(rc.automatic_delivery(blocked, {'statement_format': 'general'})['status'], 'BLOCKED')


class DeliveryReceipt(unittest.TestCase):
    def test_block_and_crash_are_distinguished(self):
        self.assertEqual(delivery.classify(ValueError("['MINIMUM_PAIRS', 'REAL_ESTATE_X']")),
                         ('BLOCKED', ['MINIMUM_PAIRS', 'REAL_ESTATE_X']))
        self.assertEqual(delivery.classify(SystemExit('AUTO_NOT_WRITTEN: identities')), ('BLOCKED', ['AUTO_NOT_WRITTEN']))
        self.assertEqual(delivery.classify(TypeError('cannot unpack')), ('CRASHED', []))
        self.assertEqual(delivery.classify(ValueError('invalid literal for int()')), ('CRASHED', []))

    def test_guarded_writes_the_receipt_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            def blocked():
                raise ValueError('DELIVERY_SECTOR_NOT_SUPPORTED')

            self.assertEqual(delivery.guarded(tmp, blocked), delivery.EXIT_BLOCKED)
            receipt = json.loads((Path(tmp) / delivery.RECEIPT).read_text())
            self.assertEqual((receipt['status'], receipt['blockers']), ('BLOCKED', ['DELIVERY_SECTOR_NOT_SUPPORTED']))
            self.assertEqual(receipt['stage'], 'test_fin6_repair1')  # the module that raised

            def crash():
                return {}['missing']

            self.assertEqual(delivery.guarded(tmp, crash), delivery.EXIT_CRASHED)
            self.assertEqual(json.loads((Path(tmp) / delivery.RECEIPT).read_text())['error_type'], 'KeyError')
            self.assertEqual(delivery.guarded(tmp, lambda: Path(tmp)), delivery.EXIT_DELIVERED)


class FrontMatterIdentity(unittest.TestCase):
    def test_profile_page_beyond_twelve_pages(self):
        doc = [Page('致股东的信') for _ in range(18)]
        doc.append(Page('公司简介及释义\nA 股上市交易所：上海证券交易所\nA 股代码：601601\nH 股代号：02601\nGDR 证券代码：CPIC'))
        self.assertEqual(start_report.listing_codes(start_report.profile_pages(doc)), {'601601'})
        self.assertEqual(start_report.profile_pages([Page('A股代码：600000 公司简介')]), [])  # no exchange: not a profile

    def test_audit_identity_accepts_a_company_profile_table(self):
        doc = [Page('某某科技股份有限公司2026年半年度报告')] + [Page('x')] * 5 + [
            Page('第二节公司简介和主要财务指标\n股票简称\n某某\n股票代码\n002410\n公司的中文名称\n某某科技股份有限公司')]
        self.assertTrue(da.verify_identity(doc, '002410', '某某科技股份有限公司'))
        self.assertFalse(da.verify_identity(doc, '002411', '某某科技股份有限公司'))


class MarginTabs(unittest.TestCase):
    def test_vertical_section_tab_is_removed(self):
        words = [(102, 465, 137, 473, '税金及附加'), (409, 465, 424, 473, '(568)'), (505, 465, 520, 473, '(439)'),
                 (577, 465, 585, 474, '其'), (577, 478, 585, 487, '他'), (577, 491, 585, 500, '信'), (577, 504, 585, 513, '息')]
        self.assertEqual([w[4] for w in fi.drop_margin_tabs(words)], ['税金及附加', '(568)', '(439)'])
        two = words[:5]  # a two-character run is ordinary text
        self.assertEqual(len(fi.drop_margin_tabs(two)), 5)

    def test_income_tax_short_label(self):
        self.assertTrue(any(k == 'income_tax' and rx.match('所得税') for k, _, rx, _ in se.CANON_RE))


class ReadableFields(unittest.TestCase):
    def test_row_is_the_printed_label(self):
        ledger = {'facts': {'adjusted_parent': dict(fact(5, '2026Q1', 1), label='扣非归母净利润', source_row_label='',
                                                    printed_row='归属于上市公司股东的扣除非经常性损益的净利润')}}
        fact_fields.annotate(ledger)
        self.assertEqual(ledger['facts']['adjusted_parent']['row'], '归属于上市公司股东的扣除非经常性损益的净利润')

    def test_period_label(self):
        self.assertEqual([cb.period_label(p) for p in ('20269M', '2025FY', '2026H1', '2026Q1', 'x')],
                         ['2026年前三季度', '2025年度', '2026年上半年', '2026年第一季度', 'x'])


if __name__ == '__main__':
    unittest.main()
