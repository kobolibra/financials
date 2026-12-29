"""Synthetic regressions. No private review files or company-specific inputs."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from test_fin6_generalization import fact, industrial_group
from test_fin6_repair1 import Page, row, rows_of
import bank_candidate as bank
import acquisition_evidence as acq
import research_capabilities as rc
import formal_candidate as formal
import delivery_audit
import fin_intake

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "research/shared"))
from signed_panel import cash_bases, validate_cash
from source_publication import change_table


class Evidence(unittest.TestCase):
    def test_cash_missing_column(self):
        ledger = industrial_group()
        rc.adopt_financial_subsidiary_cash(ledger)
        f = cash_bases(ledger)
        validate_cash(ledger, f)
        self.assertEqual(change_table(ledger, f).count("<td>"), 6)
        short = deepcopy(f)
        short["change_table"] = short["change_table"][:1]
        with self.assertRaises(ValueError):
            validate_cash(ledger, short)
        del ledger["facts"]["cash_capex_prior"]
        with self.assertRaises(ValueError):
            validate_cash(ledger, f)

    def test_gross_caption(self):
        l = industrial_group()
        for r, c, words in [
            (90, 65, "减少，成本减少，毛利减少"),
            (110, 75, "增加，成本增加，毛利增加"),
            (100, 70, "持平，成本持平，毛利持平"),
            (95, 65, "减少，成本减少，毛利持平"),
        ]:
            for k, v in zip(
                ("rev", "cogs", "rev_prior", "cogs_prior"), (r, c, 100, 70)
            ):
                l["facts"][k]["yuan"] = str(v)
            self.assertIn(words, formal.gross_caption(l)["takeaway"])

    def test_volume(self):
        q = {}
        formal.gross_rows("产销量仅为自主生产产品，不含外采产品。", 5, q, [])
        self.assertIn("自主生产", q["volume_scope"]["text"])
        self.assertIn("不含外采", q["volume_scope"]["text"])

    def test_cover(self):
        name = "样例银行股份有限公司"
        pages = [
            Page(""),
            Page(name + "\n半年度报告\n2026年"),
            Page("公司简介\n公司中文名称：" + name + "\n股票代码：600001"),
        ]
        self.assertEqual(
            fin_intake.detect_identity(pages, "600001")["fiscal_period"], "2026H1"
        )
        self.assertTrue(delivery_audit.filing_cover(pages, "600001", name, "2026H1"))
        for suffix in ("\n2025年", "\n年度报告", "\n摘要", "\n证券代码：600002"):
            self.assertFalse(
                delivery_audit.filing_cover(
                    [pages[0], Page(pages[1].text + suffix), pages[2]],
                    "600001",
                    name,
                    "2026H1",
                )
            )

    def test_wrapped_and_same_label(self):
        rows = [
            row("其他资产", y=1),
            row("减值损失", "8", "9", y=12),
            row("减值损失", "8", "9", y=30),
        ]
        for i in (1, 2):
            self.assertEqual(
                len(
                    bank.component_rows(
                        rows, "其他资产减值损失", rows[i]["numbers"][0]["bbox"]
                    )
                ),
                2 - i,
            )
        h = "2026年半年度项目附注本期发生额上期发生额"
        self.assertTrue(bank.paired_header(h, "2026H1", False))
        self.assertFalse(bank.paired_header(h, "2025H1", False))
        self.assertFalse(
            bank.paired_header(h.replace("半年度", "第一季度"), "2026H1", False)
        )
        self.assertFalse(
            bank.paired_header(
                h.replace("本期发生额上期", "上期发生额本期"), "2026H1", False
            )
        )

    def test_signed_group(self):
        name = "样例银行股份有限公司"
        source = dict(
            page=1,
            scope="consolidated",
            source_unit="千元",
            source_row_label="其他资产减值损失",
            yuan="-9000",
        )
        ledger = dict(
            issuer=dict(name=name, fiscal_period="2026H1"),
            facts={
                k: dict(yuan=str(v * 1000))
                for k, v in zip(
                    ("rev", "rev_prior", "operating_profit", "operating_profit_prior"),
                    (100, 90, 60, -50),
                )
            },
        )

        def schedule(value="-9", old="0", profit="-50"):
            return Page(
                name + "2026年半年度报告单位：千元本集团2026年1-6月2025年1-6月",
                [
                    row("营业收入", "100", "90"),
                    row("营业利润", "60", profit),
                    row("其他资产减值损失", value, old),
                ],
            )

        with patch("fin_intake.rows_on_page", rows_of):

            def ok(*pages):
                return bank.zero_evidence(
                    [Page(""), *pages], ledger, source, 0, dict(unit_scale="1000")
                )

            self.assertTrue(ok(schedule()))
            for bad in [
                schedule("9"),
                schedule(old="1"),
                schedule(profit="50"),
                schedule(),
            ]:
                self.assertFalse(ok(schedule(), bad))
            self.assertFalse(ok(schedule(old="-")))

    def test_component_requires_both_group_expense_anchors(self):
        for missing in ('opex_total', 'opex_total_prior'):
            facts = {'admin_fin': {'table': '合并利润表'}, 'opex_total': {}, 'opex_total_prior': {}}
            del facts[missing]
            ledger = {'facts': facts, 'issuer': {'fiscal_period': '2026H1'}}
            with patch.object(bank, 'paired_header', return_value=True):
                with self.assertRaisesRegex(ValueError, 'BANK_AGGREGATE_INCOMPLETE'):
                    bank.check_component(None, ledger, 'admin_fin', 'admin_fin', None, '合并利润表')

    def test_aggregate(self):
        l = industrial_group()
        facts = l["facts"]
        for i, s in enumerate(("", "_prior")):
            for key, n in dict(
                rev=100,
                operating_profit=80,
                opex_total=20,
                admin_fin=10,
                credit_impairment=5,
                tax_surcharge=5 - i,
                other_business_cost=i,
            ).items():
                facts[key + s] = dict(
                    fact(n, str(2025 - i) + "FY", 2),
                    table="合并利润表",
                    source_unit="元",
                )
        facts["asset_impairment"] = fact(0, "2025FY", 2)

        def physical(doc, ledger, keys):
            if keys == ["asset_impairment"]:
                raise ValueError("BANK_ZERO_UNPROVEN asset_impairment_prior")

        with patch.object(bank, "verify_cells", physical):
            ev = bank.expense_evidence([], l)
            self.assertEqual([x["unallocated"] for x in ev["periods"]], ["5", "5"])
            self.assertNotIn("asset_impairment_prior", facts)
            for k in [
                "opex_total",
                "opex_total_prior",
                "credit_impairment",
                "admin_fin_prior",
            ]:
                mutated = deepcopy(l)
                del mutated["facts"][k]
                with self.assertRaises(ValueError):
                    bank.expense_evidence([], mutated)
            facts["tax_surcharge"]["yuan"] = "8"
            with self.assertRaises(ValueError):
                bank.expense_evidence([], l)

    def test_acquisition(self):
        l = industrial_group()
        f = l["facts"]
        f.update(
            subsidiary_acquire_cash=fact(45000000, "2025FY", 4),
            inventory=fact(70000000, "2025-12-31", 3, "stock"),
            inventory_prior=fact(50000000, "2024-12-31", 3, "stock"),
        )
        f["rev"]["yuan"] = "200000000"
        f["rev_prior"]["yuan"] = "150000000"
        page = "单位：万元 非同一控制下企业合并 购买日至期末被购买方的收入 6,000.00 存货购买日公允价值 1,000.00"
        records = acq.disclosed_rows([page])
        body = "".join(acq.sensitivity(l, records))
        for text in ["0.4500", "-0.1000", "+0.1000", "不能认定为内生增长"]:
            self.assertIn(text, body)
        self.assertFalse(acq.disclosed_rows([page, page]))
        self.assertFalse(acq.disclosed_rows([page.replace("单位：万元", "")]))
        self.assertNotIn("差额为", "".join(acq.sensitivity(l, {})))
        del f["subsidiary_acquire_cash"]
        self.assertFalse(acq.sensitivity(l, records))

    def test_acquisition_columns(self):
        from unittest.mock import Mock

        page = Mock()
        page.get_text.return_value = "非同一控制下企业合并 单位：元 被购买方名称"
        table = Mock()
        page.find_tables.return_value.tables = [table]
        table.extract.return_value = [
            ["被购买方名称", "购买日至期末被购买方的\n收入", "净利润"],
            ["业务甲", "500.00", "42.00"],
        ]
        self.assertEqual(acq.table_sales(page, 6)[0]["yuan"], "500.00")
        table.extract.return_value[0][1] = "购买日前收入"
        self.assertFalse(acq.table_sales(page, 6))
        note = (
            "单位：元 被购买方 购买日公允价值 购买日账面价值 存货 600,000.00 500,000.00"
        )
        self.assertEqual(acq.disclosed_rows([note])["inventory"]["yuan"], "600000.00")
        self.assertFalse(
            acq.disclosed_rows(
                [note.replace("公允价值 购买日账面价值", "账面价值 购买日公允价值")]
            )
        )
