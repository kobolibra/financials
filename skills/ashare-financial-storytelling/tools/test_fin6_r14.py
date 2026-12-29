"""Anonymous R14 counterexamples; no frozen PDF or prior opinion required."""

from decimal import Decimal as D
import unittest
from copy import deepcopy

import acquisition_evidence as acquisition
import bank_candidate as bank
import delivery_audit
import delivery_research as dr
import fin_intake as fi
import formal_candidate as formal
import research_capabilities as rc
import statement_extract as se
from signed_panel import cash_bases, cash_effects, validate_cash
from source_publication import amount
from test_fin6_generalization import industrial_group
from test_fin6_repair1 import Page


class Regression(unittest.TestCase):
    def test_offset(self):
        for sign in (1, -1):
            for value, expect in (
                ("0", "持平"),
                ("-0.99", "部分"),
                ("-1", "完全"),
                ("-1.01", "反转"),
                ("1", "同向"),
            ):
                self.assertIn(expect, dr.offset(sign, D(value) * sign))
        self.assertIn("持平", dr.offset(0, 1))

    def test_duplicate_analysis(self):
        with self.assertRaisesRegex(ValueError, "REDUNDANT_ANALYSIS"):
            formal.check_exhibit_value(
                [
                    dict(family="comparison", id=k, takeaway=k, analysis=text)
                    for k, text in [("a", "同一解读。"), ("b", "同一 解读")]
                ]
            )

    def test_quote_identity(self):
        name = "甲乙农村商业银行股份有限公司"
        first = Page(name + "\n2026年半年度报告\n证券代码：600001")
        for prefix, outcome in [("关于《甲乙农村", True), ("关于《乙丙农村", False), ("", False)]:
            second = Page(prefix + "\n商业银行股份有限公司2026年半年度报告》")
            self.assertEqual(
                delivery_audit.filing_cover([first, second], "600001", name, "2026H1"), outcome
            )

    def test_period_and_profile(self):
        name = "甲乙银行股份有限公司"
        pages = [
            Page(""),
            Page("重要提示 本公司半年度报告"),
            Page("报告期指2025年1月1日至2025年6月30日\n公司中文名称：" + name),
            Page(
                "公司股票简况\n股票种类\n股票上市交易所\n股票简称\n股票代码\nA股\n上海证券交易所\n甲乙银行\n600001\n项目2025年1-6月2024年1-6月"
            ),
        ]
        self.assertEqual(fi.image_identity(pages, "600001"), (name, "2025H1"))
        for a, b in [("600001", "600002"), ("2024年", "2023年"), ("股票代码", "证券名称")]:
            altered = pages[:-1] + [Page(pages[-1].text.replace(a, b))]
            self.assertIsNone(fi.image_identity(altered, "600001"))

    def test_continuation_scope(self):
        issuer = dict(name="样例银行", fiscal_period="2025H1")
        anchor = dict(table="合并及母公司利润表", source_unit="千元", page=1)
        text = "样例银行合并及母公司利润表(续)人民币千元本集团本行2025年2024年2025年2024年"
        for a, b, expect in [
            ("续", "续", True),
            ("续", "标题", False),
            ("千元", "元", False),
            ("2024年", "2023年", False),
            ("本集团本行", "本行本集团", False),
        ]:
            self.assertEqual(
                bank.same_expense_table(
                    [Page(text.replace("(续)", "")), Page(text.replace(a, b))], anchor, {"page": 2}, issuer
                ),
                expect,
            )

    def test_partial_acquisition(self):
        title = "单位：元 被购买方 购买日公允价值 购买日账面价值 购买日公允价值 购买日账面价值 存货 "
        self.assertEqual(
            acquisition.disclosed_rows([title + "101.00 31.00 45.00 19.00"])["inventory"]["yuan"], "146.00"
        )
        self.assertNotIn("inventory", acquisition.disclosed_rows([title + "101.00 31.00"]))

    def test_futures_shape(self):
        doc = [
            Page("应付货币保证金"),
            Page("合并利润表 手续费及佣金净收入 期货风险准备支出 营业总支出"),
            Page("开展期货套保交易"),
        ]
        self.assertFalse(se.futures_columns(doc, dict(bs=[1], **{"is": [2]}), fi.squash))
        self.assertIn("七67", se.norm("自有科目七67"))

    def test_dual_sign_and_drift(self):
        ledger = industrial_group()
        ledger["issuer"]["cash_basis_version"] = 2
        rc.adopt_financial_subsidiary_cash(ledger)
        levels = cash_bases(ledger)
        self.assertEqual(len(levels["change_table"]), 3)
        for suffix in ("", "_prior"):
            legal, core, gap = [
                amount(ledger, [[k + suffix, s] for k, s in terms]) for _, terms in levels["change_table"]
            ]
            self.assertEqual(legal - core, gap)
        bridge = cash_effects(ledger)["rows"]
        self.assertEqual(
            sum(amount(ledger, terms) for _, terms, _ in bridge[:-1]), amount(ledger, bridge[-1][1])
        )
        for key in levels:
            altered = deepcopy(levels)
            del altered[key]
            with self.assertRaises(ValueError):
                validate_cash(ledger, altered)
        for key in ("cfo_ex_fin_prior", "fincf_loans_out", "op_inflow_prior"):
            altered = deepcopy(ledger)
            altered["facts"][key]["source_sha256"] = "a" * 64
            self.assertIsNone(dr.adjusted_cash_terms(altered))
        del ledger["facts"]["cfo_ex_fin_prior"]
        self.assertFalse(rc.financial_subsidiary_separated(ledger))

    def test_reversal(self):
        for s in (1, -1):
            self.assertIn("经营", dr.cash_rank(20 * s, 6 * s))
            self.assertIn("购建", dr.cash_rank(4 * s, 6 * s))
        self.assertIn("相同", dr.cash_rank(-3, -3))
        self.assertIn("零", dr.cash_rank(-3, 3))
