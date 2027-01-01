from decimal import Decimal as D
from unittest import TestCase

import fin_intake as fi
import notes_extract as ne
import statement_extract as se
from economic_evidence import daily_bridge, credit_test, fixed, loss_table
from test_fin6_generalization import SHA, fact


class Evidence(TestCase):
    def setUp(self):
        self.ledger = dict(
            issuer=dict(
                name="示例股份有限公司",
                fiscal_period="2025FY",
                comparative_period="2024FY",
            ),
            source=dict(original_bytes_sha256=SHA),
            facts={},
        )
        for k, now, old in [
            ("operating_profit", 110, 100),
            ("credit_impairment", -7, -20),
            ("selling", 60, 65),
        ]:
            self.ledger["facts"][k] = fact(now, "2025FY", 1)
            self.ledger["facts"][k + "_prior"] = fact(old, "2024FY", 1)

    def test_sensitivity(self):
        rows = [
            ("应收账款坏账损失", -4, -8),
            ("其他应收款坏账损失", -1, -10),
            ("应收票据坏账损失", -2, -2),
        ]
        text = credit_test(self.ledger, rows)
        self.assertIn("由增转降", text)
        self.assertIn("仍增长", text)
        self.assertIn("同比持平", fixed(10, 10))
        with self.assertRaisesRegex(ValueError, "SUBTOTAL"):
            credit_test(self.ledger, rows[:-1])
        self.ledger["facts"]["credit_impairment"]["scope"] = "parent"
        with self.assertRaises(ValueError):
            credit_test(self.ledger, rows)

    def test_disclosed_total(self):
        def read(total="-7.00", extra=""):
            with fi.pymupdf().open() as doc:
                p = doc.new_page()
                for y, name in [
                    (690, "信用减值损失"),
                    (720, "单位：元"),
                    (745, "项目"),
                ]:
                    p.insert_text((35, y), name, fontname="china-s")
                for x, name in [(210, "本期发生额"), (394, "上期发生额")]:
                    p.insert_text((x, 745), name, fontname="china-s")
                p = doc.new_page()
                if extra:
                    p.insert_text((30, 28), extra, fontname="china-s")
                for y, name, a, b in [
                    (60, "应收账款坏账损失", "-4.00", "-8.00"),
                    (90, "其他应收款坏账损失", "-1.00", "-10.00"),
                    (120, "应收票据坏账损失", "-2.00", "-2.00"),
                    (150, "合计", total, "-20.00"),
                ]:
                    p.insert_text((35, y), name, fontname="china-s")
                    for x, v in [(300, a), (500, b)]:
                        p.insert_text((x - len(v) * 5, y), v, fontsize=10)
                return loss_table(doc, self.ledger)

        self.assertIn("仍增长", read())
        self.assertIsNone(read("-7.01"))
        self.assertIsNone(read(extra="母公司"))
        self.assertIsNone(read(extra="单位：千元"))

    def test_payroll_total_over_page(self):
        def get(prior):
            with fi.pymupdf().open() as doc:
                p = doc.new_page()
                for y, name in [
                    (580, "销售费用"),
                    (604, "单位：元"),
                    (630, "项目 本期发生额 上期发生额"),
                ]:
                    p.insert_text((30, y), name, fontname="china-s")
                for y, name, a, b in [
                    (680, "工资薪酬", "40.00", "46.00"),
                    (713, "运费", "20.00", "19.00"),
                    (60, "合计", "60.00", prior),
                ]:
                    if y == 60:
                        p = doc.new_page()
                    p.insert_text((30, y), name, fontname="china-s")
                    for x, v in [(300, a), (450, b)]:
                        p.insert_text((x, y), v)
                return ne.selling_detail(
                    doc, fi.rows_on_page, fi.squash, se.unit_of, self.ledger["facts"]
                )

        self.assertEqual(D(get("65.00")["selling_payroll"]["yuan"]), 40)
        self.assertFalse(get("64.00"))

    def test_daily_residual(self):
        rows = {
            k: dict(yuan=str(v))
            for k, v in [
                ("flow", 90),
                ("flow_prior", 100),
                ("base", 210),
                ("base_prior", 200),
            ]
        }
        self.assertEqual(daily_bridge(rows, "flow", "base"), (5, -15))
        rows["base_prior"]["yuan"] = "0"
        with self.assertRaisesRegex(ValueError, "DENOMINATOR"):
            daily_bridge(rows, "flow", "base")

    def test_comparison_contract(self):
        from source_publication import validate_offline_comparisons

        ledger = self.ledger
        metric = [["operating_profit", 1], ["credit_impairment", -1]]
        previous = [[k + "_prior", s] for k, s in metric]
        chart = dict(
            id="sense",
            family="comparison",
            pairs=[["剔除", previous, metric]],
            periods=["2024FY", "2025FY"],
        )
        story = dict(figures=[chart])
        validate_offline_comparisons(ledger, story)
        chart["pairs"][0][1] = "operating_profit_prior"
        with self.assertRaisesRegex(ValueError, "COMPARISON_DIFFERENT_METRIC"):
            validate_offline_comparisons(ledger, story)
