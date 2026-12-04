"""Regressions from the 2026-12-04 blind intake of eight unseen filings (SRC-117..119, FIN-120, IND-121).

The filings themselves are not committed; each test pins the exact printed pattern that broke
the generic pipeline, so the rule stays issuer-independent.
"""
import unittest

import fin_intake as fi
import research_capabilities as rc
import start_report as sr
import statement_extract as se


class IssuerIdentityTests(unittest.TestCase):
    def codes(self, text):
        return set(sr.IDENTITY.findall(fi.squash(text)))

    def test_annual_and_interim_tables_print_code_without_colon(self):
        # 格力 2025FY / 海康 2026H1: "股票简称 格力电器 股票代码 000651 股票上市证券交易所"
        self.assertEqual(self.codes('股票简称 格力电器 股票代码 000651 股票上市证券交易所 深圳证券交易所'), {'000651'})

    def test_quarterly_colon_form_still_reads(self):
        self.assertEqual(self.codes('证券代码：688498 证券简称：源杰科技'), {'688498'})

    def test_beijing_exchange_codes(self):
        self.assertEqual(self.codes('证券简称 贝特瑞 证券代码 920185 公司中文全称'), {'920185'})
        self.assertEqual(sr.FALLBACK_CODE.findall('920185.BJ'), ['920185'])

    def test_credit_code_is_not_an_issuer_code(self):
        self.assertEqual(self.codes('统一社会信用代码 91440400192548256N'), set())

    def test_b_share_and_hk_codes_are_not_a_share(self):
        self.assertEqual(self.codes('B股股票代码 900901'), set())
        self.assertEqual(self.codes('H股股票代码 02333'), set())


class ReportKindTests(unittest.TestCase):
    def test_quarter_titles_without_di(self):
        self.assertEqual(fi.REPORT_KIND['三季度'], '9M')
        self.assertEqual(fi.REPORT_KIND['一季度'], 'Q1')


class LabelNormalisationTests(unittest.TestCase):
    def test_trailing_loss_hint_on_gain_lines(self):
        # 海康 2026H1 p40 prints 投资收益(损失) and 信用减值利得(损失)
        self.assertEqual(se.norm('投资收益(损失)'), '投资收益')
        self.assertEqual(se.norm('其中：对联营企业和合营企业的投资收益(损失)'), '对联营企业和合营企业的投资收益')
        self.assertEqual(se.norm('公允价值变动收益(损失)'), '公允价值变动收益')
        self.assertEqual(se.norm('信用减值利得(损失)'), '信用减值利得')

    def test_existing_sign_hints_unchanged(self):
        self.assertEqual(se.norm('财务(费用)/收入'), '财务费用')
        self.assertEqual(se.norm('资产处置(损失)/收益'), '资产处置损失')
        self.assertEqual(se.norm('营业利润(亏损)'), '营业利润')
        self.assertEqual(se.norm('投资收益（损失以“－”号填列）'), '投资收益')

    def test_chinese_numbered_note_column(self):
        # 保利 2026H1 p77: 营业收入五、（四十七）
        self.assertEqual(se.norm('营业收入五、（四十七）'), '营业收入')
        self.assertEqual(se.norm('五、（四十七）'), '')
        self.assertEqual(se.norm('营业收入七、48'), '营业收入')

    def test_gain_wording_maps_to_impairment_keys(self):
        def key(label):
            return next(k for k, st, rx, _ in se.CANON_RE if st == 'is' and rx.match(label))
        self.assertEqual(key('信用减值利得'), 'credit_impairment')
        self.assertEqual(key('资产减值利得'), 'asset_impairment')
        self.assertEqual(key('信用减值损失'), 'credit_impairment')


class TotalRevenueAliasTests(unittest.TestCase):
    cell = {'statement': 'is', 'page': 7, 'label': '营业总收入', 'raw_label': '一、营业总收入',
            'scale': 1, 'current': {'printed': '1.00'}, 'prior': {'printed': '1.00'}}

    def test_total_without_subitems_is_revenue(self):
        facts = {'total_rev': dict(self.cell), 'cogs': {}}
        self.assertTrue(se.alias_total_revenue('general', facts, []))
        self.assertEqual(facts['rev']['current'], facts['total_rev']['current'])
        self.assertEqual(facts['rev']['alias_of'], 'total_rev')

    def test_refused_with_financial_income_or_unrecognised_subitem(self):
        facts = {'total_rev': dict(self.cell), 'fin_interest_income': {}}
        self.assertEqual(se.alias_total_revenue('general', facts, []), [])
        self.assertNotIn('rev', facts)
        facts = {'total_rev': dict(self.cell)}
        unmapped = [{'statement': 'is', 'after': 'total_rev', 'label': '其中：主营收入'}]
        self.assertEqual(se.alias_total_revenue('general', facts, unmapped), [])
        self.assertEqual(se.alias_total_revenue('bank', {'total_rev': dict(self.cell)}, []), [])

    def test_operating_profit_identity_never_passes_silently(self):
        result = {'format': 'general', 'convention': 'expenses_positive', 'facts': {
            'operating_profit': dict(self.cell, label='营业利润')}}
        ok, bad = se.identities(result)
        self.assertTrue(any('营业利润恒等式无法执行' in b for b in bad))


class RealEstateRoutingTests(unittest.TestCase):
    def ledger(self, **issuer):
        facts = {k: {'yuan': v} for k, v in (('assets', '100'), ('inventory', '10'), ('contract_liabilities', '2'))}
        return {'issuer': issuer, 'facts': facts}

    def test_developer_text_signals(self):
        pages = {94: '存货开发成本开发产品', **{n: '本期签约销售面积' for n in range(1, 7)}}
        self.assertIn('real_estate', rc.text_sector_signals(pages))

    def test_property_subsidiary_without_sales_narrative_is_not_a_developer(self):
        # 格力 2025FY lists 开发成本/开发产品 in its inventory note but has no sales narrative
        self.assertEqual(rc.text_sector_signals({108: '开发成本开发产品', 3: '空调'}), {})

    def test_balance_sheet_shape(self):
        ledger = self.ledger()
        ledger['facts'].update(inventory={'yuan': '55'}, contract_liabilities={'yuan': '20'})
        self.assertIn('balance_sheet', rc.real_estate_signals(ledger))
        self.assertEqual(rc.real_estate_signals(self.ledger()), {})

    def test_signals_block_industrial_authoring_until_sector_is_declared(self):
        signals = {'real_estate': {'inventory_note_pages': [94], 'sales_pages': [1], 'sales_page_count': 6}}
        ledger = self.ledger(sector_text_signals=signals)
        ledger['facts'].update(rev={'yuan': '9'}, cogs={'yuan': '8'})
        self.assertEqual(rc.sector_of(ledger), 'industrial')
        self.assertIn('REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION', rc.assess(ledger)['blockers'])
        ledger['issuer']['accounting_route'] = 'industrial_own_cost_income'
        self.assertNotIn('REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION', rc.assess(ledger)['blockers'])


if __name__ == '__main__':
    unittest.main()


class NoteKeyCollisionTests(unittest.TestCase):
    """FIN-124: 12 of 27 filings with a closed CFO reconciliation lost it to a key clash."""

    def test_balance_sheet_provision_has_its_own_key(self):
        key = next(k for k, st, rx, _ in se.CANON_RE if st == 'bs' and rx.match('预计负债'))
        self.assertEqual(key, 'provision_liabilities')

    def test_note_fact_cannot_be_silently_replaced_by_a_statement_fact(self):
        statement = {'provisions': {'type': 'stock', 'period': '2026-06-30', 'yuan': '115941227.04'}}
        note = {'provisions': {'type': 'flow', 'period': '2026H1', 'yuan': '233040536.21'}}
        self.assertEqual(fi.note_key_collisions(statement, note), ['provisions'])
        same = {'other_business_rev': {'type': 'flow', 'period': '2026H1', 'yuan': '1.00'}}
        self.assertEqual(fi.note_key_collisions(same, dict(same)), [])


class CashAndAuditLabelTests(unittest.TestCase):
    def test_net_cash_change_with_bracketed_decrease(self):
        # 海康 2026H1 p42: 现金及现金等价物净增加(减少)额 — previously unmapped, its identity silently skipped
        key = next(k for k, st, rx, _ in se.CANON_RE if st == 'cf' and rx.match(se.norm('现金及现金等价物净增加(减少)额')))
        self.assertEqual(key, 'net_cash_change')
        self.assertTrue(any(rx.match('现金及现金等价物净增加/（减少）额') for k, st, rx, _ in se.CANON_RE if k == 'net_cash_change'))

    def test_interim_audit_status_found_beyond_page_eight(self):
        class Page:
            def __init__(self, text):
                self.text = text

            def get_text(self):
                return self.text
        pages = [Page('杭州海康威视数字技术股份有限公司 2026 年半年度报告 证券代码：002415')] + \
                [Page('正文') for _ in range(30)] + [Page('半年度报告是否经过审计 □是 √否 公司半年度财务报告未经审计。')]
        self.assertEqual(fi.detect_identity(pages, '002415')['audit'], '未经审计')
