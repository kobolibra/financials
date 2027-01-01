from copy import deepcopy
from decimal import Decimal as D
import unittest

import statement_extract as se


class Carry(unittest.TestCase):
    def test_header_scope(self):
        self.assertEqual(se.header_unit("(除另有标明外，所有金额均以人民币千元列示)"), 1000)
        self.assertEqual(se.header_unit("金额以人民币万元列示"), 10000)
        self.assertIsNone(se.header_unit("母公司附表金额以人民币万元列示"))
        self.assertIsNone(se.header_unit("每股收益（人民币元）"))

    def test_legacy_continuation_unit_candidate_requires_source_scale(self):
        from table_evidence import statement_source_unit

        base = dict(extraction="STATEMENT_EXTRACT_CANON_V1", source_cells=[{}])
        self.assertEqual(statement_source_unit(base), "元")
        self.assertIsNone(statement_source_unit(base, require_explicit=True))
        scaled = dict(base, source_cells=[dict(unit_scale="1000000")])
        self.assertEqual(statement_source_unit(scaled), "百万元")
        self.assertEqual(statement_source_unit(dict(scaled, source_unit="百万元"), require_explicit=True), "百万元")
        self.assertIsNone(statement_source_unit(dict(scaled, source_unit="元")))
        self.assertIsNone(statement_source_unit(dict(base, extraction="manual")))
        self.assertIsNone(statement_source_unit(dict(base, source_cells=[dict(unit_scale="bogus")])))
        self.assertIsNone(statement_source_unit(dict(base, source_cells=[])))

    def test_duplicate_requires_both_columns(self):
        left = dict(
            page=3,
            label="营业利润",
            scale="1000",
            table="合并利润表",
            header=dict(entity="甲有限公司", period=["本期上期"]),
            cells=[dict(printed=v, bbox=[x - 20, 10, x, 22]) for x, v in ((300, "1,000"), (400, "(800)"))],
        )
        right = deepcopy(dict(left, page=4))
        se.validate_carry(left, right)
        for field, value in [("page", 5), ("table", "母公司利润表"), ("scale", "1")]:
            with self.assertRaises(ValueError):
                se.validate_carry(left, dict(right, **{field: value}))
        for field, value in [("entity", "乙有限公司"), ("period", ["上期本期"])]:
            with self.assertRaises(ValueError):
                se.validate_carry(left, dict(right, header=dict(right["header"], **{field: value})))
        for i in (0, 1):
            bad = deepcopy(right)
            bad["cells"][i]["printed"] = "800"
            with self.assertRaisesRegex(ValueError, "CARRY_CONFLICT"):
                se.validate_carry(left, bad)

    def test_parent_unit_is_not_consolidated(self):
        from fin_intake import pymupdf, rows_on_page, squash

        with pymupdf().open() as doc:
            pg = doc.new_page()
            for i, label in enumerate(["合并利润表", "金额以人民币千元列示", "母公司利润表", "单位：万元"]):
                pg.insert_text((30, 50 + i * 25), label, fontname="china-s")
            self.assertEqual(se.segments(doc, rows_on_page, squash)["_units"]["is"], D(1000))
            pg.insert_text((30, 86), "单位：万元", fontname="china-s")
            with self.assertRaisesRegex(ValueError, "HEADER_UNIT_CONFLICT"):
                se.segments(doc, rows_on_page, squash)


class Disclosures(unittest.TestCase):
    def test_signed_cash_changes(self):
        from disclosure_checks import reconcile_cash

        main = dict(cfo=23, cfi=-3, cff=-7, cash_fx=-1, net_cash_change=12)
        summary = dict(main, cfo=19, cff=-3)
        diff, ok = reconcile_cash(main, summary)
        self.assertTrue(ok)
        self.assertEqual((diff["cfo"], diff["cff"]), (-4, 4))
        for k in ("net_cash_change", "cff", "cfi"):
            self.assertFalse(reconcile_cash(main, dict(summary, **{k: 0}))[1])
        with self.assertRaisesRegex(ValueError, "CLOSURE"):
            reconcile_cash(dict(main, cash_fx=0), summary)

    def test_expense_sign_and_sparse_fair_value(self):
        from profit_drivers import note_effect

        rows = [("汇兑损益", 32, 2), ("利息收入", -19, -1)]
        self.assertEqual(note_effect(rows, "finance", -10), [("汇兑损益", -30, 20), ("利息收入", 18, -28)])
        self.assertEqual(
            note_effect([("证券浮动损益", -80, None), ("衍生工具损益", -8, 9)], "fair_value", -10),
            [("衍生工具损益", -17, 7)],
        )

    def test_sparse_note_requires_column_and_totals(self):
        from fin_intake import pymupdf
        from economic_evidence import paired_note
        from test_fin6_generalization import fact

        facts = {
            k + s: fact(v, period, 1)
            for k in ("operating_profit", "fair_value")
            for s, v, period in (("", -20, "2026H1"), ("_prior", 10, "2025H1"))
        }

        def read(x=300, total="10.00", header="项目"):
            with pymupdf().open() as doc:
                p = doc.new_page()
                for a, y, label in [
                    (46, 40, "公允价值变动收益"),
                    (46, 60, "单位：元"),
                    (46, 80, header),
                    (218, 80, "本期发生额"),
                    (420, 80, "上期发生额"),
                    (46, 100, "证券浮动损益"),
                    (46, 120, "期货浮动损益"),
                    (46, 140, "合计"),
                ]:
                    p.insert_text((a, y), label, fontsize=10, fontname="china-s")
                for a, y, v in [
                    (x, 100, "-25.00"),
                    (300, 120, "5.00"),
                    (500, 120, "10.00"),
                    (300, 140, "-20.00"),
                    (500, 140, total),
                ]:
                    p.insert_text((a - len(v) * 5, y), v, fontsize=10)
                return paired_note(
                    doc, dict(facts=facts, issuer={}), "fair_value", "公允价值变动收益", sparse=True
                )

        self.assertIsNone(read()[2][0][2])
        self.assertIsNone(read(x=400))
        self.assertIsNone(read(total="10.01"))
        self.assertIsNone(read(header="母公司项目"))

    def test_exact_duration(self):
        from bank_candidate import paired_header

        h = "自2026年1月1日至2026年6月30日止期间自2025年1月1日至2025年6月30日止期间"
        self.assertTrue(paired_header(h, "2026H1", False))
        self.assertFalse(paired_header(h.replace("2025年6", "2024年6"), "2026H1", False))
        self.assertFalse(paired_header(h.replace("6月30", "9月30"), "2026H1", False))
