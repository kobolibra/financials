"""Counterexamples for an unclassified, material child inside a verified subtotal."""

from copy import deepcopy
from decimal import Decimal as D
import unittest

from author_research import component_review
from author_evidence import measure, dates
from income_components import caption, hierarchy, materiality, exhibits, match_reason, parent_proof
from test_author_research import fact, row, issuer


def line(text, x, page=2):
    return dict(raw=text, parts=[dict(text=text, x=x)], page=page, columns=[1, 2], header="万元")


def lead():
    return dict(
        name="服务处置收益",
        dates=dates(issuer)["flow"],
        statement=dict(page=2),
        parent=dict(label="其他收益", values=["80000", "20000"]),
        values=["65000", "15000"],
        fixed_operating="-13000",
    )


def reason():
    values = row("服务处置收益", "1.5", "6.5", "合同到期结算")
    return measure(
        issuer,
        [row("项目", "2023年1-6月", "2024年1-6月", "原因")],
        [2, 1],
        values,
        dict(printed="万元", scale="10000"),
        "flow",
        "reported",
    )


class SourceComponents(unittest.TestCase):
    def test_wrapping_marker_and_mapped_sibling_are_not_predecessor_rules(self):
        lines = [dict(y=10, label="无关科目"), dict(y=25, label="服务处置"), dict(y=37, label="收益")]
        words = [(15, 22, 55, 32, "服务处置"), (15, 34, 35, 45, "收益")]
        text, parts = caption(lines, words, 10, 37, "收益")
        self.assertEqual(text, "服务处置收益")
        top = line("其他收益", 5)
        start = line("其中：补贴", 5)
        child = dict(line(text, 15), parts=parts)
        same_level = line("其他费用", 5)
        for seq in [[top, start, child], [top, line("其中：" + text, 5), line("补贴", 15)]]:
            self.assertIs(list(hierarchy(seq))[1][1], top)
            self.assertIs(list(hierarchy(seq))[2][1], top)
        for stop in [
            same_level,
            dict(child, header="千元"),
            dict(child, page=3),
            dict(child, columns=[2, 3]),
            dict(child, parts=[]),
        ]:
            self.assertIsNone(list(hierarchy([top, start, stop]))[-1][1])
        self.assertIsNone(list(hierarchy([top, child]))[-1][1])

    def test_parent_bound_to_both_original_cells(self):
        cells = [dict(bbox=[1, 2, 3, 4], printed=x, unit_scale="1000") for x in ("80", "20")]
        parent = dict(line("其他收益", 5), key="other_income", label="其他收益", cells=cells, page=3)
        facts = {
            k: dict(fact("其他收益", v, i == 1), source_cells=[deepcopy(cells[i])])
            for i, (k, v) in enumerate([("other_income", 80000), ("other_income_prior", 20000)])
        }
        args = (dict(issuer=issuer, facts=facts), parent, {"other_income": 1}, D(1000))
        self.assertEqual(parent_proof(*args)["values"], ["80000", "20000"])
        self.assertIsNone(parent_proof(*args[:2], {}, D(1000)))
        facts["other_income_prior"]["scope"] = "parent"
        self.assertIsNone(parent_proof(*args))
        facts["other_income_prior"]["scope"] = "consolidated"
        cells[1]["bbox"][0] = 9
        with self.assertRaisesRegex(ValueError, "PARENT_DRIFT"):
            parent_proof(*args)

    def test_shift_in_importance_and_reversal(self):
        earnings = (D(9500), D(9400))
        self.assertIsNone(materiality(D(40), earnings, D(200), D(80)))
        self.assertEqual(materiality(D(40), earnings, D(80), D(80)), "MAJORITY_OF_PARENT_MOVEMENT")
        self.assertEqual(materiality(D(40), earnings, D(200), D(30)), "REVERSES_OPERATING_CHANGE")
        self.assertTrue(materiality(D(-3000), earnings))
        self.assertIsNone(materiality(D(0), earnings, D(0), D(0)))

    def test_join_both_signed_values_date_scope_and_unique_name(self):
        parts = {"a": lead()}
        match_reason(parts, "另一行", reason())
        self.assertNotIn("explanation", parts["a"])
        for update in [
            dict(values=["65000", "-15000"]),
            dict(values=["65", "15"]),
            dict(scope="parent"),
            dict(dates=dates(issuer)["flow"][::-1]),
        ]:
            with self.assertRaisesRegex(ValueError, "REASON_DRIFT"):
                match_reason(parts, "服务处置收益", dict(reason(), **update))
        match_reason(parts, "服务处置收益", reason())
        with self.assertRaisesRegex(ValueError, "AMBIGUOUS"):
            match_reason(parts, "服务处置收益", reason())
        panels, quotes = {}, {}
        exhibits(parts, panels, quotes)
        self.assertIn("83.33%", quotes["detail_a"])
        self.assertIn("合同到期结算", quotes["detail_a"])
        rows = next(iter(panels.values()))["rows"]
        for i in (1, 2, 3):
            self.assertEqual(D(rows[0][i]) + D(rows[1][i]), D(rows[2][i]))
        for amounts in [["15000", "65000"], ["80000", "10000"]]:
            exhibits({"a": dict(lead(), values=amounts)}, {}, quotes)
            self.assertNotIn("%", quotes["detail_a"])
            self.assertNotIn("合同到期", quotes["detail_a"])

    def test_complete_workbook_is_not_component_review(self):
        data = dict(trace=dict(components={"a": dict(lead(), panel="明细", explanation=reason())}))
        plan = dict(
            order=["profit"],
            panels={"profit": ["明细"]},
            figures={"profit": {"analysis": "[quote:evidence_detail_a]"}},
            components={
                "a": dict(
                    decision="explain", figure="profit", reason="该分项足以解释其他收益的大部分变化。"
                )
            },
            reading=[
                dict(page=2, excerpt="服务处置收益"),
                dict(page=1, excerpt="服务处置收益合同到期结算"),
            ],
        )
        component_review(plan, data)
        for update in [
            dict(components={}),
            dict(reading=plan["reading"][:1]),
            dict(panels={"different": ["明细"]}),
            dict(figures={}),
        ]:
            with self.assertRaisesRegex(ValueError, "AUTHOR_COMPONENT_"):
                component_review(dict(plan, **update), data)
        data["trace"]["components"]["a"] = dict(lead(), parent=None)
        with self.assertRaisesRegex(ValueError, "DECISION"):
            component_review(plan, data)
        plan["components"]["a"]["decision"] = "limit"
        component_review(plan, data)
        quotes = {}
        exhibits(data["trace"]["components"], {}, quotes)
        self.assertIn("不据此拆解", quotes["detail_a"])
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED"):
            component_review(dict(plan, answer="服务处置收益解释了全部增长。"), data)
