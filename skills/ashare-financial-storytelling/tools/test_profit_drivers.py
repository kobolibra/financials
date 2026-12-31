from decimal import Decimal as D
from unittest import TestCase
from copy import deepcopy

import fin_intake as fi
from statement_extract import separate_references, norm
from profit_drivers import rank
from economic_evidence import paired_note
from test_fin6_generalization import SHA, fact


class Columns(TestCase):
    def sample(self, inline=False):
        doc = fi.pymupdf().open()
        pg = doc.new_page()
        for x, y, v in [
            (50, 42, "项目"),
            (230, 42, "附注"),
            (345, 42, "本期"),
            (465, 42, "上期"),
            (50, 68, "利息净收入"),
            (102 if inline else 230, 68, "七-50"),
            (324, 68, "-1,200"),
            (444, 68, "1,000"),
        ]:
            pg.insert_text(
                (x, y),
                v,
                fontname="china-s" if x < 300 or y == 42 else "helv",
                fontsize=10,
            )
        return doc

    def test_distinct_lane_preserves_sign_and_box(self):
        with self.sample() as d:
            rows = fi.rows_on_page(d[0])
            out, lane = separate_references(d[0], rows, [(340, 360), (460, 480)], 1)
            self.assertEqual(out[-1]["label"], "利息净收入")
            self.assertEqual(out[-1]["note_column"]["text"], "七-50")
            self.assertEqual(out[-1]["numbers"][0]["printed"], "-1,200")
            self.assertGreater(out[-1]["note_column"]["bbox"][0], 200)
            self.assertEqual(norm("利息净收入七-50"), "利息净收入七-50")
            for prefix in ("单位：万元", "母公司利润表"):
                corrupt = [dict(label=prefix, numbers=[], y=40), rows[-1]]
                self.assertIsNone(
                    separate_references(
                        d[0], corrupt, [(340, 360), (460, 480)], 2, lane
                    )[1]
                )
            self.assertIsNone(
                separate_references(d[0], rows[1:], [(360, 380), (490, 510)], 2, lane)[
                    1
                ]
            )

    def test_embedded_number_is_not_note(self):
        with self.sample(True) as d:
            out, _ = separate_references(
                d[0], fi.rows_on_page(d[0]), [(340, 360), (460, 480)], 1
            )
            self.assertNotIn("note_column", out[-1])
            self.assertIn("七-50", out[-1]["label"])


class Drivers(TestCase):
    def setUp(self):
        self.l = dict(
            issuer=dict(
                name="某股份有限公司",
                statement_format="general",
                fiscal_period="2025FY",
                comparative_period="2024FY",
            ),
            source=dict(original_bytes_sha256=SHA),
            facts={},
        )
        for key, a, b in [
            ("rev", 150, 110),
            ("cogs", 60, 50),
            ("investment_income", -10, 40),
            ("operating_profit", 80, 100),
        ]:
            self.l["facts"][key] = fact(a, "2025FY", 1)
            self.l["facts"][key + "_prior"] = fact(b, "2024FY", 1)

    def test_fixed_not_double_counted(self):
        row, other = rank(self.l)
        self.assertEqual(
            (row["key"], row["change"], row["fixed"]), ("investment_income", -50, 30)
        )
        self.assertEqual(other["change"], 30)
        self.assertTrue(row["flip"])
        self.assertFalse(other["flip"])
        self.l["facts"]["rev"]["yuan"] = "120"
        self.l["facts"]["operating_profit"]["yuan"] = "50"
        self.assertFalse(rank(self.l)[0]["flip"])

    def test_offset_without_flip_keeps_original_chart_order(self):
        from profit_drivers import attach

        self.l["facts"]["rev"]["yuan"] = "190"
        self.l["facts"]["investment_income"]["yuan"] = "50"
        self.l["facts"]["operating_profit"]["yuan"] = "180"
        draft = {"article": {}, "order": ["original"], "new_figures": []}
        with fi.pymupdf().open() as pdf:
            pdf.new_page()
            attach(self.l, draft, pdf)
        self.assertEqual(draft["order"], ["original"])
        self.assertEqual(draft["article"]["essays"][0]["id"], "profit-offsets")

    def test_period_unit_scope_and_offsetting_errors(self):
        for field, value in [
            ("source_sha256", "wrong"),
            ("unit", "万元"),
            ("period", "2023FY"),
            ("scope", "parent"),
        ]:
            other = deepcopy(self.l)
            other["facts"]["investment_income_prior"][field] = value
            with self.assertRaises(ValueError):
                rank(other)
        for s in ("", "_prior"):
            f = self.l["facts"]["investment_income" + s]
            f["yuan"] = str(D(f["yuan"]) + 1)
        self.assertEqual(rank(self.l), [])

    def test_note_scope_and_both_subtotals(self):
        def read(prefix="", prior="40.00", switch=False):
            with fi.pymupdf().open() as doc:
                p = doc.new_page()
                for x, y, text in [
                    (42, 40, prefix + "投资收益"),
                    (42, 58, "单位：元"),
                    (42, 78, "项目"),
                    (215, 78, "上期发生额" if switch else "本期发生额"),
                    (420, 78, "本期发生额" if switch else "上期发生额"),
                ]:
                    p.insert_text((x, y), text, fontsize=10, fontname="china-s")
                for i, (name, a, b) in enumerate(
                    [
                        ("处置债权投资收益", "-11.00", "36.00"),
                        ("其他", "1.00", "4.00"),
                        ("合计", "-10.00", prior),
                    ]
                ):
                    y = 100 + 20 * i
                    p.insert_text((42, y), name, fontsize=10, fontname="china-s")
                    for x, v in [(300, a), (500, b)]:
                        p.insert_text((x - len(v) * 5, y), v, fontsize=10)
                return paired_note(doc, self.l, "investment_income", "投资收益")

        self.assertEqual(len(read()[2]), 2)
        self.assertIsNone(read("母公司"))
        self.assertIsNone(read(prior="39.99"))
        self.assertIsNone(read(switch=True))


class EvidenceContracts(TestCase):
    def test_net_and_fair_value_opposite_direction(self):
        def signed(invert):
            l = dict(
                issuer=dict(
                    name="测试主体",
                    statement_format="bank",
                    fiscal_period="2025H1",
                    comparative_period="2024H1",
                ),
                source=dict(original_bytes_sha256=SHA),
                facts={},
            )
            for k, x, y in [
                ("rev", 90, 100),
                ("fee_net", 10, 10),
                ("nii", 55, 60),
                ("fair_value", -10, 20),
                ("investment_income", 35, 10),
                ("opex_total", 55, 60),
                ("operating_profit", 35, 40),
            ]:
                a, b = (x, y) if not invert else (y, x)
                l["facts"][k] = fact(a, "2025H1", 1)
                l["facts"][k + "_prior"] = fact(b, "2024H1", 1)
            return rank(l)[0]

        self.assertEqual(
            (signed(False)["key"], signed(False)["fixed"]), ("fair_value", 25)
        )
        self.assertEqual(signed(True)["fixed"], -25)

    def test_quantity_group_requires_name_period_and_common_unit(self):
        from disclosure_drivers import product_volumes, QUANTITY_UNIT

        with fi.pymupdf().open() as d:
            p = d.new_page()

            def put(x, y, s):
                p.insert_text((x, y), s, fontname="china-s", fontsize=9)

            put(40, 36, "产品分类项目单位2025年2024年")
            put(40, 94, "功能材料")
            for i, k in enumerate(["销售量", "生产量", "库存量"]):
                put(180, 70 + 24 * i, k)
            rows = [dict(y=32, label="", numbers=[])]
            for i, k in enumerate(["销售量", "生产量", "库存量"]):
                rows.append(
                    dict(
                        y=66 + i * 24,
                        label=k + "吨",
                        numbers=[
                            dict(printed=value, bbox=[x, 0, x + 12, 9])
                            for x, value in zip(
                                (300, 400, 500), ("120", "100", "20.00%")
                            )
                        ],
                    )
                )

            def groups(yr=2025):
                return list(product_volumes(p, rows, QUANTITY_UNIT, yr))

            self.assertEqual(
                [(g["name"], g["unit"]) for g in groups()], [("功能材料", "吨")]
            )
            self.assertEqual(groups(2024), [])
            rows[-1]["label"] = "库存量万件"
            self.assertEqual(groups(), [])
            rows[-1]["label"] = "库存量吨"
            rows[-1]["numbers"][2]["printed"] = "20.20%"
            self.assertEqual(groups(), [])

    def test_replay_rejects_moved_reference(self):
        from statement_extract import replay_matches

        cell = dict(
            yuan="-1200", note_column=dict(text="七-50", bbox=[200, 32, 240, 42])
        )
        changed = deepcopy(cell)
        changed["note_column"]["bbox"][0] += 100
        self.assertFalse(replay_matches({}, cell, changed))

    def test_threshold_does_not_change_currency_within_chart(self):
        from editorial_bridge import render_bridge

        source = [
            ("起点", 0, "start", "x"),
            ("减少", -998000, "step", "y"),
            ("增加", 2000000, "step", "z"),
            ("合计", 1002000, "total", "a"),
        ]
        svg = render_bridge(
            source,
            "金额单位复验",
            issuer="600000",
            period="2025H1",
            pdf_sha256=SHA,
            display_unit="万元",
        )
        self.assertIn("100.20 万元", svg)
        self.assertIn("99.80 万元", svg)
        self.assertNotIn(" 亿", svg)


class BankPartition(TestCase):
    def setUp(self):
        self.ledger = dict(
            issuer=dict(
                fiscal_period="2025H1",
                comparative_period="2024H1",
                statement_format="bank",
            ),
            source=dict(original_bytes_sha256=SHA),
            facts={},
        )
        for key, a, b in [
            ("fin_interest_income", 130, 110),
            ("fin_interest_expense", 50, 40),
            ("nii", 80, 70),
            ("rev", 100, 98),
            ("fee_net", 15, 12),
            ("investment_income", 5, 10),
            ("asset_disposal", None, 6),
        ]:
            for v, s, period in [(a, "", "2025H1"), (b, "_prior", "2024H1")]:
                if v is not None:
                    self.ledger["facts"][key + s] = fact(v, period, 9)
        self.proof = dict(
            page=2,
            unit="元",
            unresolved=["asset_disposal"],
            dash=dict(printed="—"),
            periods=["2025H1", "2024H1"],
            cells=[
                [dict(printed=str(v)) for v in pair]
                for pair in ((100, 98), (80, 70), (20, 28))
            ],
        )
        self.ledger["table_evidence"] = dict(income_partition=self.proof)

    def check(self):
        from analysis_workbook import Book
        from sector_analysis import bank_revenue

        return bank_revenue(Book(self.ledger))

    def test_no_imputation(self):
        proof = self.check()
        self.assertEqual(proof["status"], "EXACT")
        self.assertEqual(
            [x["key"] for x in proof["rows"]], ["nii", "noninterest", "rev"]
        )
        self.assertNotIn("asset_disposal", self.ledger["facts"])
        del self.ledger["table_evidence"]["income_partition"]
        self.assertEqual(self.check()["status"], "INPUT_MISSING")

    def test_each_printed_anchor_is_binding(self):
        for row in self.proof["cells"]:
            for cell in row:
                v = cell["printed"]
                cell["printed"] = str(int(v) + 1)
                self.assertEqual(self.check()["status"], "IDENTITY_MISMATCH")
                cell["printed"] = v

    def test_foreign_scope_and_currency_cannot_be_an_unresolved_line(self):
        peer = self.ledger["facts"]["asset_disposal_prior"]
        for key, value in (
            ("unit", "千元"),
            ("currency", "USD"),
            ("source_sha256", "other"),
            ("scope", "parent"),
            ("period", "2023H1"),
        ):
            old = peer[key]
            peer[key] = value
            self.assertNotEqual(self.check()["status"], "EXACT")
            peer[key] = old
        self.proof["unresolved"] = ["asset_disposal_prior"]
        self.assertEqual(self.check()["status"], "INPUT_MISSING")
        self.proof["unresolved"] = ["asset_disposal"]
        self.proof["dash"]["printed"] = "0"
        self.assertEqual(self.check()["status"], "INPUT_MISSING")

    def test_essential_columns_still_block(self):
        del self.ledger["facts"]["nii_prior"]
        self.assertEqual(self.check()["status"], "INPUT_MISSING")
