"""Synthetic disclosed rows only. Real holdouts remain outside engineering."""

from decimal import Decimal as D
from copy import deepcopy
import unittest
import fin_intake as fi
import notes_extract as notes
import statement_extract as se


class StatementTests(unittest.TestCase):
    def test_carry(self):
        pdf = fi.pymupdf()

        def run(header="", tail="非经常性损益的净利润（元）", offset=0, extra=False):
            with pdf.open() as doc:
                p = doc.new_page(width=600, height=800)

                def text(x, y, s):
                    p.insert_text((x, y), s, fontname="china-s", fontsize=10)

                text(30, 600, "主要会计数据和财务指标")
                text(30, 630, "归属于上市公司股东的净利润（元）")
                text(30, 710, "归属于上市公司股东的扣除")
                for y, values in [(630, ("120.00", "110.00")), (710, ("100.00", "101.00"))]:
                    for i, v in enumerate(values):
                        p.insert_text((280 + i * 100 + (offset if y == 710 else 0), y), v)
                p = doc.new_page(width=600, height=800)
                if header:
                    text(30, 32, header)
                text(30, 58, tail)
                if extra:
                    p.insert_text((280, 58), "123.00")
                facts = {
                    "parent_net": dict(yuan="120", period="2025FY"),
                    "parent_net_prior": dict(yuan="110", period="2024FY"),
                }
                return notes.key_figures(doc, fi.rows_on_page, fi.squash, se.unit_of, facts, se.norm)

        pair = run()
        self.assertEqual(pair["adjusted_parent"]["label_pages"], [1, 2])
        self.assertEqual(
            [D(pair[k]["yuan"]) for k in ("adjusted_parent", "adjusted_parent_prior")], [100, 101]
        )
        for bad in (
            run("母公司利润表"),
            run("项目 本期 上期"),
            run("另一主体年度报告"),
            run(offset=48),
            run(tail="非经常性损益的净利润（万元）"),
            run(extra=True),
        ):
            self.assertFalse(bad)

    def test_physical_scope(self):
        from statement_pages import printed_page

        pdf = fi.pymupdf()
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((30, 60), "合并利润表 2025年 人民币元", fontname="china-s")
            read = page.get_text

            def altered(option="text", **kw):
                if "flags" not in kw:
                    return "合并利润表 2025年 人民币千元"
                return read(option, **kw)

            page.get_text = altered
            with self.assertRaisesRegex(ValueError, "CONFLICTING_STATEMENT_HEADER_UNITS"):
                printed_page(page)
        self.assertEqual(se.norm("公允价值变动净(损失)/收益"), "公允价值变动损益")


class DriverTests(unittest.TestCase):
    def test_conflicting_history(self):
        from disclosure_drivers import conflict_copy

        def pair(page, amounts, header):
            return [
                dict(
                    label=label,
                    page=page,
                    dim="region",
                    y=i * 15,
                    kind="plain",
                    unit=D(1),
                    total=False,
                    header=header,
                    amts=[dict(printed=str(a)) for a in row],
                )
                for i, (label, row) in enumerate(zip(["北方", "南方"], amounts))
            ]

        r = pair(1, [(600, 300, 399, 200), (400, 250, 400, 210)], ["收入", "成本"] * 2)
        r += pair(3, [(600, 500), (400, 400)], ["收入", "收入"])
        report = notes.partitions(r, dict(rev=1000, cogs=550, rev_prior=900, cogs_prior=410))
        self.assertEqual(report[0]["conflicts"][0]["gap"], "-101")
        self.assertNotIn("cost_prior", notes.matched_history(report[0], report))
        ledger = {"segment_conflicts": report[0]["conflicts"], "facts": {"rev_prior": {"yuan": "900"}}}
        self.assertIn("101.00 元", conflict_copy(ledger))
        ledger["segment_conflicts"][0]["gap"] = "0"
        with self.assertRaisesRegex(ValueError, "CONFLICT_ARITHMETIC"):
            conflict_copy(ledger)
        r[0]["amts"][2]["printed"] = "500"
        self.assertFalse(
            notes.partitions(r, dict(rev=1000, cogs=550, rev_prior=900, cogs_prior=410))[0].get("conflicts")
        )

    def test_business_without_slot(self):
        from formal_candidate import segment_changes
        from test_fin6_generalization import industrial_group, SHA
        from test_fin6_r14_review import add
        from disclosure_drivers import research

        l = industrial_group()
        l["issuer"]["filing_sha256"] = SHA
        add(
            l,
            rev=(100, 90),
            cogs=(50, 50),
            main_rev=(60, 70),
            main_cost=(45, 41),
            other_business_rev=(40, 20),
            other_business_cost=(5, 9),
            channel1_rev=(15, 1),
            channel2_rev=(85, 1),
            channel1_cost=(12, 1),
            channel2_cost=(38, 1),
            region1_rev=(74, 1),
            region2_rev=(26, 1),
            region1_cost=(38, 1),
            region2_cost=(12, 1),
        )
        for k in list(l["facts"]):
            if k.startswith(("channel", "region")) and k.endswith("_prior"):
                del l["facts"][k]
        claims = {}
        tree = research(l, claims, segment_changes(l, claims))
        self.assertIn("毛利贡献方向相反", tree["segments"])
        self.assertEqual(2, len(tree["structure"]))
        self.assertNotIn("同比为", "".join(tree["structure"]))
        l["facts"]["channel2_cost"]["yuan"] = "39"
        self.assertEqual(1, len(research(l, claims, "")["structure"]))

    def test_note_binding(self):
        from research_depth import bind_note_sources
        from test_fin6_generalization import industrial_group, SHA

        l = industrial_group()
        l["issuer"]["filing_sha256"] = SHA
        cells = {"pay": deepcopy(l["facts"]["rev"])}
        del cells["pay"]["source_sha256"]
        bind_note_sources(l, cells, SHA)
        self.assertEqual(cells["pay"]["source_sha256"], SHA)
        with self.assertRaisesRegex(ValueError, "NOTE_PDF_DRIFT"):
            bind_note_sources(l, cells, "e" * 64)
        cells["pay"]["source_sha256"] = "e" * 64
        with self.assertRaisesRegex(ValueError, "NOTE_CELL_DRIFT"):
            bind_note_sources(l, cells, SHA)

    def test_payroll(self):
        from test_fin6_generalization import industrial_group
        from test_fin6_r14_review import add
        from disclosure_drivers import research

        l = industrial_group()
        add(l, selling=(100, 120), operating_profit=(19, 15))

        def get(total="120.00", header="项目 本期发生额 上期发生额", unit="单位：元"):
            with fi.pymupdf().open() as doc:
                p = doc.new_page()
                for i, title in enumerate(["销售费用", unit, header, "职工薪酬", "其他", "合计"]):
                    y = 80 + 25 * i
                    p.insert_text((25, y), title, fontname="china-s", fontsize=10)
                    if i >= 3:
                        a, b = [("61.00", "80.00"), ("39.00", "40.00"), ("100.00", total)][i - 3]
                        for x, v in ((300, a), (420, b)):
                            p.insert_text((x - len(v) * 5, y), v, fontsize=10)
                return notes.selling_detail(doc, fi.rows_on_page, fi.squash, se.unit_of, l["facts"])

        for bad in (get("119.00"), get(header="上期发生额 本期发生额"), get(unit="单位：万元")):
            self.assertFalse(bad)
        l["facts"].update(get())
        claims = {}
        fig = research(l, claims, "")["figures"][0]
        self.assertIn("由增转降", fig["takeaway"])
        self.assertIn("不能据此推断人数", fig["counter"])
        self.assertEqual(claims["payroll_share"]["multiplier"], 100)
        from source_publication import amount

        self.assertEqual(amount(l, claims["payroll_share"]["expression"]), 19)
        self.assertEqual(amount(l, claims["payroll_share"]["denominator"]), 20)
        l["facts"]["operating_profit"]["yuan"] = "40"
        self.assertFalse(research(l, {}, "")["figures"])

    def test_vertical(self):
        from disclosure_drivers import vertical_volumes

        with fi.pymupdf().open() as doc:
            p = doc.new_page()
            for i, values in enumerate(
                [
                    ("项目", "单位", "2025年", "2024年"),
                    ("销售量", "吨", "145.00", "126.00"),
                    ("库存量", "吨", "165.00", "145.00"),
                    ("生产量", "件", "66.00", "59.00"),
                    ("销售量", "件", "50.00", "44.00"),
                ]
            ):
                for j, v in enumerate(values):
                    p.insert_text(
                        (40 + j * 90, 80 + 25 * i),
                        v,
                        fontname="china-s" if i == 0 or j < 2 else "helv",
                        fontsize=10,
                    )

            def run(period):
                article = dict(essays=[dict(paragraphs=[])])
                vertical_volumes(doc, article, {"fiscal_period": period})
                return article

            a = run("2025FY")
            self.assertEqual(len(a["source_quotes"]), 4)
            self.assertTrue(all("单价" in s for s in a["essays"][0]["paragraphs"]))
            self.assertFalse(run("2026FY").get("source_quotes"))
