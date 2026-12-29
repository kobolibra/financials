"""Public archival inputs and synthetic statement shapes only."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import analysis_workbook as aw
import bank_candidate as bank
import delivery_audit
import formal_candidate as formal
import start_report
from test_fin6_repair1 import Page, row, rows_of

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "research/shared"))
import mechanism_exhibits as mx
from source_publication import bank_income_flow, chart, amount
from source_publication_audit import check_vector_source


class Repairs(unittest.TestCase):
    def test_numbered_profile(self):
        company = "甲乙银行股份有限公司"
        cover = company + "\n2026年半年度报告"
        profile = "十、公司股票简况\n股票种类\n股票上市交易所\n股票简称\n股票代码\nA股\n上海证券交易所\n甲乙银行\n600001"

        def ok(p):
            return delivery_audit.filing_cover(
                [Page(cover), Page("目录"), Page(p)], "600001", company, "2026H1"
            )

        self.assertEqual(start_report.profile_codes([profile]), {"600001"})
        self.assertTrue(ok(profile))
        for p in [
            profile.replace("上海", "深圳"),
            profile + "\n公司代码：600002",
            profile + "\n公司中文名称：其他股份有限公司",
            profile + "\n2025年年度报告",
            profile + "\n2026年半年度报告摘要",
            profile.replace("600001", "600001.SZ"),
        ]:
            self.assertFalse(ok(p), p)

    def test_real_gross_operands(self):
        import v2_builder as vb

        signs = set()
        for p in (ROOT / "research/quality/editorial-generalization/10.14").glob(
            "*/publication.json"
        ):
            story = json.loads(p.read_text())
            if story["lead"]["mode"] != "gross":
                continue
            l, b = [
                json.loads((p.parent / (k + ".json")).read_text())
                for k in ("source-ledger", "research-brief")
            ]
            _, draft = formal.compile_article(l, b, story)
            candidates = {f["id"]: f for f in draft["figure_candidates"]}
            figures = [
                vb.resolve_candidate(f, candidates) for f in draft["new_figures"]
            ]
            mx.require_industrial_coverage(l, figures)
            g = next(f for f in figures if f["id"] == "gross-profit-change")
            self.assertEqual(g["family"], "signed_bridge")
            signs.add(amount(l, g["rows"][-1][1]) > amount(l, g["rows"][0][1]))
            with self.assertRaisesRegex(ValueError, "gross-profit-change"):
                mx.require_industrial_coverage(l, [f for f in figures if f is not g])
        self.assertEqual(signs, {False, True})

    def test_verbatim_notes(self):
        quotes = {}
        body = []
        text = "销售量 万台 123.45 135.77 生产量 万台 125.44 142.81 库存量 万台 22.66 19.88 汇兑损益 -1,111.00 1,234.00 产销量仅限自产产品，不包括外采产品。"
        formal.gross_rows(text, 7, quotes, body)
        self.assertEqual(
            set(quotes),
            {
                "volume_sales",
                "volume_output",
                "volume_inventory",
                "exchange_row",
                "volume_scope",
            },
        )
        self.assertTrue(
            all(q["text"] in text and q["page"] == 7 for q in quotes.values())
        )
        self.assertIn("外采", quotes["volume_scope"]["text"])

    def test_group_zero(self):
        name = "示例银行股份有限公司"
        label = "其他资产减值损失"
        source = dict(
            page=1,
            scope="consolidated",
            source_unit="千元",
            source_row_label=label,
            yuan="-9000",
        )
        facts = {
            k: dict(yuan=str(v * 1000))
            for k, v in [
                ("rev", 100),
                ("rev_prior", 90),
                ("operating_profit", 70),
                ("operating_profit_prior", 60),
            ]
        }
        ledger = dict(issuer=dict(name=name, fiscal_period="2026H1"), facts=facts)
        header = name + "2026年半年度报告单位：千元币种：人民币"
        group = "本集团本银行2026年2025年2026年2025年"
        cols = [
            row("营业收入", "100", "90", "11.1"),
            row("营业利润", "70", "60", "16.7"),
        ]

        def valid(text, nums, anchors=cols, previous=Page("")):
            if len(nums)==4:
                anchors=[row("营业收入", "100","90","80","70"), row("营业利润","70","60","50","40")]
            with patch("fin_intake.rows_on_page", rows_of):
                return bank.zero_evidence(
                    [Page(""), previous, Page(text, [*anchors, row(label, *nums)])],
                    ledger,
                    source,
                    1,
                    dict(unit_scale="1000"),
                )

        line = ["0", "(9)", "0", "9"]
        self.assertTrue(valid(header + group, line))
        self.assertTrue(
            valid(
                name + "2026年半年度报告续" + group,
                line,
                previous=Page(header + "本集团"),
            )
        )
        for x in [
            header.replace(name, "另一银行股份有限公司"),
            header.replace("半年度", "第一季度"),
            header.replace("2026年", "2024年"),
            header.replace("千元", "万元"),
            header.replace("半年度", "年度"),
        ]:
            self.assertFalse(valid(x + group, line))
        for n in [["-", "9", "-", "9"], ["0", "8", "0", "9"], ["1", "9", "0", "9"]]:
            self.assertFalse(valid(header + group, n))
        three = header + "2026年1-6月2025年1-6月同比增减"
        self.assertTrue(valid(three, ["0", "-9", "-100"]))
        self.assertFalse(valid(three.replace("1-6", "2-6"), ["0", "-9", "-100"]))
        self.assertFalse(valid(three, ["0", "-9", "-100"], anchors=cols[:1]))

    def test_mixed_expenses_and_reversal(self):
        ledger = json.loads(
            (ROOT / "research/issuers/600036/2026Q1/source-ledger.json").read_text()
        )
        ledger["issuer"]["statement_format"] = "bank"
        facts = ledger["facts"]
        for suffix, coeff in [("", 1), ("_prior", -1)]:
            for key, value in zip(bank.COMPONENTS, [2, 8, 3 * coeff, coeff, 0]):
                facts.setdefault(
                    key + suffix, dict(facts["credit_impairment" + suffix])
                )["yuan"] = str(value)
            facts["opex_total" + suffix].update(
                yuan="14", source_cells=[dict(sign_flipped=coeff < 0)]
            )
        bank.check_expenses(facts)
        self.assertEqual(
            aw.bank_credit_calc(SimpleNamespace(facts=facts))["expected_yuan"], "0"
        )
        for k, v in [
            ("rev", 100),
            ("nii", 60),
            ("fee_net", 15),
            ("operating_profit", 86),
        ]:
            facts[k]["yuan"] = str(v)
        self.assertEqual(bank_income_flow(ledger, "营业利润").outcomes[1][2], 3)
        diagram = mx.bank_income_sankey_candidate(ledger)
        check_vector_source(chart(ledger, diagram, False), ledger)
        facts["credit_impairment"]["yuan"] = "-3"
        facts["opex_total"]["yuan"] = "8"
        facts["operating_profit"]["yuan"] = "92"
        bank.check_expenses(facts)
        bridge = mx.bank_income_sankey_candidate(ledger)
        self.assertEqual(bridge["family"], "signed_bridge")
        mx.require_bank_income_sankey(ledger, [bridge])
        self.assertIn("data-before-yuan", chart(ledger, bridge, True))
        with self.assertRaises(ValueError):
            mx.require_bank_income_sankey(ledger, [diagram])

    def test_citation(self):
        from v2_builder import check_deposit_citation

        article = dict(
            source_quotes=dict(deposit_paid=dict(page=7), interest_paid=dict(page=7))
        )

        def verify(page):
            check_deposit_citation(
                article,
                dict(
                    new_figures=[dict(counter=f"第 {page} 页占比[quote:deposit_share]")]
                ),
            )

        verify(7)
        with self.assertRaisesRegex(ValueError, "DEPOSIT_SAVING_SOURCE_PAGE"):
            verify(8)
        article["source_quotes"]["interest_paid"]["page"] = 8
        with self.assertRaisesRegex(ValueError, "DEPOSIT_SAVING_SOURCE_PAGE"):
            verify(7)

    def test_identity_entry_without_code(self):
        import pymupdf
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.pdf"

            def parse(exchange, tail=""):
                with pymupdf.open() as pdf:
                    for text in [
                        "甲乙银行股份有限公司\n2026年半年度报告",
                        "目录",
                        "三、公司股票简况\n股票种类\n股票上市交易所\n股票简称\n股票代码\nA股\n"
                        + exchange
                        + "\n甲乙银行\n600001"
                        + tail,
                    ]:
                        pdf.new_page().insert_text((45, 60), text, fontname="china-s")
                    pdf.save(path)
                return start_report.identity(path)

            self.assertEqual(
                parse("上海证券交易所"), ("600001", "甲乙银行股份有限公司", "2026H1")
            )
            for ex, extra in [
                ("深圳证券交易所", ""),
                ("上海证券交易所", "\n2025年年度报告"),
                ("上海证券交易所", "\n公司代码：600002"),
            ]:
                with self.assertRaises(SystemExit):
                    parse(ex, extra)
