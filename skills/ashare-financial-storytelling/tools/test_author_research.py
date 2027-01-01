"""The same economics must survive a layout change, not a change of scope."""

from decimal import Decimal as D
import unittest
from author_evidence import dates, sections, extend, measure, products, capital_metrics, tie
from author_research import comparisons, add_movements, validate, digest, SCHEMA
from table_evidence import money_header

issuer = dict(name="示例股份有限公司", fiscal_period="2024H1")


def row(*cells, page=1):
    return dict(
        page=page, text=list(cells), boxes=[[100 * i, 1, 100 * (i + 1), 12] for i in range(len(cells))]
    )


def fact(name, amount, prior=False):
    return dict(
        label=name,
        yuan=str(amount),
        type="flow",
        period="2023H1" if prior else "2024H1",
        scope="consolidated",
        unit="元",
        currency="CNY",
        source_cells=[1],
        classification="DISCLOSED",
        page=3,
    )


def inputs(first, second):
    l = dict(issuer=issuer, facts={}, segments=[])
    history = {}
    for label, sales, old, cost in [("甲", first, 40, 35), ("乙", second, 40, 15), ("微小", 1, 1, 0)]:
        l["segments"].append(dict(label=label, rev=label, cost=label + "成本"))
        l["facts"][label] = fact(label, sales)
        l["facts"][label + "成本"] = fact(label + "成本", cost)
        history[label] = dict(
            values=[sales, old],
            row=row(label),
            scope="reported",
            kind="flow",
            dates=dates(issuer)["flow"],
            unit={"printed": "元"},
        )
    for name, a, b in [("rev", first + second + 1, 81), ("cogs", 50, 48)]:
        l["facts"][name] = fact(name, a)
        l["facts"][name + "_prior"] = fact(name, b, True)
    return l, history


class AuthorEvidence(unittest.TestCase):
    def test_same_amounts_split_dates_other_scale_reverse_columns(self):
        start = [
            row("项目", "2024年1至6月", "2023年1至6月"),
            row("成本收入比", "22%", "25%"),
            row("项目", "2023年12月31日", "", "2024年6月30日", ""),
            row("", "并表", "非并表", "并表", "非并表"),
            row("资本净额", "10", "7", "11", "8"),
        ]
        more = [row("风险加权资产", "100", "80", "125", "95", page=2)]
        heading = issuer["name"] + "2024年半年度报告"
        rows = extend(start, [(heading, more)], issuer)
        flow, capital, risk = list(sections(rows, dates(issuer)))
        self.assertEqual((flow[0], capital[0], risk[1]), ("flow", "stock", "consolidated"))

        def measure_pair(seg, unit):
            kind, scope, h, ix, r = seg
            return measure(issuer, h, ix, r, money_header(unit), kind, scope)["values"]

        scaled = measure_pair(risk, "单位：人民币千元")
        flat = list(
            sections(
                [row("项目", "2024年6月30日", "2023年12月31日"), row("风险加权资产", "125000", "100000")],
                dates(issuer),
            )
        )[0]
        self.assertEqual(scaled, measure_pair(flat, "单位：元"))
        self.assertEqual(scaled, ["125000", "100000"])
        for prefix in [heading + "单位：万元", heading.replace("2024", "2023"), "另一个主体"]:
            self.assertEqual(extend(start, [(prefix, more)], issuer), start)
        more[0]["boxes"][1][2] += 20
        self.assertEqual(extend(start, [(heading, more)], issuer), start)
        start[3]["text"][1:3] = ["非并表", "并表"]
        with self.assertRaisesRegex(ValueError, "GROUP_LANE"):
            list(sections(start, dates(issuer)))

    def test_wrong_period_and_unproven_zero(self):
        lines = [
            row("指标", "2024年1-6月", "2023年1-6月"),
            row("成本收入比", "-", "10%"),
            row("项目", "2022年6月30日", "2021年12月31日"),
            row("不良率", "1%", "2%"),
        ]
        (seg,) = list(sections(lines, dates(issuer)))
        with self.assertRaises(ValueError):
            measure(issuer, seg[2], seg[3], seg[4], None, *seg[:2])

    def test_sanity_not_only_current_period(self):
        values = {
            "资本净额": [D(11), D(10)],
            "风险加权资产": [D(125), D(100)],
            "资本充足率": [D("8.80"), D("10.00")],
        }
        self.assertEqual(capital_metrics(values), [10, 25])
        values["资本充足率"][1] = D("10.01")
        with self.assertRaisesRegex(ValueError, "RATIO"):
            capital_metrics(values)
        with self.assertRaisesRegex(ValueError, "TOTAL"):
            tie([(6, 5), (4, 4)], (10, 10))

    def test_materiality_adapts_not_highest_rate(self):
        for x, y, name in [(90, 50, "甲"), (50, 90, "乙")]:
            l, h = inputs(x, y)
            panel, quotes, order = products(l, h, [])
            self.assertEqual(order[0], name)
            self.assertTrue(quotes["sales_lead"].startswith(name))
            self.assertTrue(panel["rows"][-1][5] == "100.00%")
            h["甲"]["values"][1] += 1
            with self.assertRaisesRegex(ValueError, "TOTAL"):
                products(l, h, [])
            del h["乙"]
            self.assertIsNone(products(l, h, []))

    def test_new_comparison_and_change_from_existing_sources(self):
        l, _ = inputs(90, 50)
        t = dict(calculations=[], source_fact_keys=[])
        add_movements(l, t, {}, {"author_margin": [["rev", 1], ["cogs", -1]]})
        self.assertEqual(t["calculations"][0]["expected_yuan"], "58")
        self.assertEqual(len(comparisons(l, {"净额检验": ["rev", "cogs"]})["净额检验"]["rows"]), 2)
        l["facts"]["rev_prior"]["scope"] = "parent"
        with self.assertRaises(ValueError):
            comparisons(l, {"检验": ["rev", "cogs"]})
        with self.assertRaises(ValueError):
            add_movements(l, t, {}, {"author_margin": [["rev", 1]]})

    def test_no_stale_receipts_blank_review_or_unaudited_numbers(self):
        data = dict(pdf="f" * 64, panels={"资本": {"pages": [7]}})
        base = dict(
            schema=SCHEMA,
            pdf=data["pdf"],
            evidence=digest(data),
            author="AI",
            challenge="比较",
            question="主因？",
            answer="收入",
            mechanism="增长",
            alternative="支出",
            test="验证",
            tradeoff="权衡",
            priorities={},
            lead="a",
            driver="one",
            rival="two",
            glance=["盈利"],
            metrics=[],
            order=[],
            figures={"a": {"question": "为何？"}},
            reading=[
                dict(
                    why="解释", page=7, excerpt="原件的指示性文本", question="为何？", boundary="仅限当期"
                )
            ],
            discussion=[dict(title="解释", after="a", body=["证据"])],
            panels={"a": ["资本"]},
        )
        validate(base, data)
        for update in [
            dict(author="human"),
            dict(answer="收入增长85%"),
            dict(review="PASS"),
            dict(panels={}),
            dict(evidence="old"),
            dict(reading=[]),
            dict(reading=[dict(base["reading"][0], page=8)]),
        ]:
            with self.assertRaises(ValueError):
                validate(dict(base, **update), data)

    def test_author_must_revisit_every_material_issue_on_its_own_page(self):
        from unittest.mock import patch
        from author_research import decisions

        l, _ = inputs(90, 50)
        thesis = dict(id="primary", source_fact_keys=["rev", "cogs"])
        brief = {"workbook_review": {"growth": {"decision": "support"}}}
        choice = dict(anchor="rev", decision="thesis", reason="对照增收与毛利变动，判断增长的盈利质量。")
        plan = dict(reading=[dict(page=3)], priorities={})
        with patch("author_research.material", return_value={"growth": dict(source_fact_keys=["rev"])}):
            with self.assertRaisesRegex(ValueError, "MATERIAL_COVERAGE"):
                decisions(l, brief, plan, thesis)
            for anchor, page, code in [("cogs", 3, "ANCHOR"), ("rev", 4, "UNREAD")]:
                plan.update(reading=[dict(page=page)], priorities={"growth": dict(choice, anchor=anchor)})
                with self.assertRaisesRegex(ValueError, code):
                    decisions(l, brief, plan, thesis)
            plan.update(reading=[dict(page=3)], priorities={"growth": choice})
            decisions(l, brief, plan, thesis)
            self.assertEqual(brief["workbook_review"]["growth"]["reason"], choice["reason"])

    def test_custom_exhibit_cannot_survive_post_author_edit(self):
        from unittest.mock import patch
        from author_research import replay

        original = dict(order=["a", "b"], author_plan={"pdf": "key"})
        evidence = dict(panels={})
        brief = {
            "author_research": {
                "draft": digest(original),
                "evidence": digest(evidence),
                "plan_sha256": digest(original["author_plan"]),
            }
        }
        with patch("author_research.read_evidence", return_value=evidence), patch(
            "author_research.validate"
        ):
            original["order"].reverse()
            with self.assertRaisesRegex(ValueError, "COMPOSITION_DRIFT"):
                replay({}, brief, original)
