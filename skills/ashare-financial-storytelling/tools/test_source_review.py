"""Small, invented layouts. Never require a private issuer fixture for CI."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from copy import deepcopy
import hashlib
import json

import fin_intake as fi
import source_review as sr
import economic_tables as econ
from statement_extract import group_lanes


def row(*cells):
    return dict(page=1, text=list(cells), boxes=[[80 * i, 0, 80 * (i + 1), 10] for i in range(len(cells))])


def line(label, y, values=()):
    return dict(
        label=label, y=y, numbers=[dict(printed=v, bbox=[x - 20, y - 5, x, y + 5]) for x, v in values]
    )


class SourceReview(TestCase):
    def test_raw_pages_survive_refused_route(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "example.pdf"
            with fi.pymupdf().open() as d:
                d.new_page().insert_text((60, 60), "Statement 10 22")
                d.new_page()
                d.save(src)

            def refuse():
                raise ValueError("AUTOMATIC_DELIVERY_SECTOR_NOT_SUPPORTED")

            sr.discover(src, root, refuse)
            room = root / "source-review"
            info = json.loads((room / "index.json").read_text())
            self.assertEqual(info["automatic"], "BLOCKED")
            self.assertFalse(info["publication_authorized"])
            self.assertEqual(info["issues"][0]["code"], "NO_TEXT_LAYER")
            self.assertEqual(info["pdf"], hashlib.sha256(src.read_bytes()).hexdigest())
            self.assertEqual(json.loads((room / "p1.json").read_text())["words"][-1][4], "22")

    def test_wrap_follows_physical_lanes_not_cell_index(self):
        for a, b in [("比上年", "同期增减"), ("比上", "年同期增减")]:
            top = row("产品", "营业收入", "营业成本", "毛利率", "营业收入比上", "毛利率" + a)
            bot = row("年同期增减", b)
            bot["boxes"] = [[320, 10, 400, 20], [400, 10, 480, 20]]
            header, body, cols = econ.mix_header([top, bot, row("甲")])
            self.assertEqual((cols["growth"], cols["points"]), (4, 5))
            self.assertEqual(body[0]["text"], ["甲"])
            bot["boxes"][1][2] += 9
            with self.assertRaisesRegex(ValueError, "HEADER_DRIFT"):
                econ.mix_header([top, bot])

    def test_joint_year_lanes_ignore_ordinal_and_preserve_parent_columns(self):
        rows = [
            line("本集团本银行", 10),
            line("年年年年", 20, [(200, "2025"), (270, "2024"), (340, "2025"), (410, "2024")]),
            line(
                "归属于母公司股东的净利润",
                30,
                [(60, "(1)"), (200, "128"), (270, "(20)"), (340, "88"), (410, "45")],
            ),
        ]
        hdr = dict(title="合并及银行利润表", period=["2025年"])
        self.assertEqual(group_lanes(rows, hdr), [(196, 204), (266, 274)])
        rows[0]["label"] = "本银行本集团"
        self.assertEqual(group_lanes(rows, hdr), [(336, 344), (406, 414)])
        rows[1]["numbers"][-1]["printed"] = "2023"
        with self.assertRaisesRegex(ValueError, "JOINT_PERIOD_COLUMNS"):
            group_lanes(rows, hdr)
        rows[1]["numbers"].pop()
        with self.assertRaisesRegex(ValueError, "JOINT_PERIOD_COLUMNS"):
            group_lanes(rows, hdr)

    def test_joint_text_years_require_actual_header_geometry(self):
        from types import SimpleNamespace
        rows = [
            line("本集团本银行", 10),
            line("四2026年2025年2026年2025年", 20),
            line("归属于母公司股东的净利润", 30,
                 [(200, "128"), (270, "(20)"), (340, "88"), (410, "45")]),
        ]
        hdr = dict(title="合并及银行利润表", period=["2026年"])
        words = [(x-30, 15, x, 25, y) for x, y in
                 zip((200,270,340,410), ("2026年","2025年","2026年","2025年"))]
        page = SimpleNamespace(get_text=lambda *a: words)
        self.assertEqual(group_lanes(rows, hdr, page), [(196,204),(266,274)])
        words[1] = (240,15,270,25,"2024年")
        with self.assertRaisesRegex(ValueError, "JOINT_PERIOD_COLUMNS"):
            group_lanes(rows, hdr, page)
        words[1] = (240,35,270,45,"2025年")
        with self.assertRaisesRegex(ValueError, "JOINT_PERIOD_COLUMNS"):
            group_lanes(rows, hdr, page)

    def test_only_missing_optional_geometry_can_be_omitted(self):
        from types import SimpleNamespace

        doc = [SimpleNamespace(get_text=lambda *a, **kw: "营业收入营业成本毛利率分产品")]
        ledger = {
            "issuer": dict(name="测试股份有限公司", fiscal_period="2025H1"),
            "facts": {"rev": {"page": 2}, "cogs": {}},
        }
        grid = [row("营业收入", "营业成本", "毛利率", "同比"), row("分产品")]
        with patch("table_evidence.ruled", return_value=[("单位：元", grid)]), patch.object(
            econ, "mix_grid"
        ) as calc:
            calc.side_effect = ValueError("MIX_WRAPPED_HEADER_DRIFT")
            self.assertEqual(econ.operating_mix(doc, ledger), [])
            self.assertEqual(ledger["optional_issues"][0]["page"], 1)
            calc.side_effect = ValueError("MIX_CLOSURE")
            with self.assertRaisesRegex(ValueError, "MIX_CLOSURE"):
                econ.operating_mix(doc, ledger)

    def test_mapped_carry_and_group_controls(self):
        cols = ["group.current", "group.prior", "parent.current", "parent.prior"]
        dates = {"flow_current": "20259M", "flow_prior": "20249M"}
        header = ["合并利润表", "2025年9个月", "本集团本银行", "2025年2024年2025年2024年"]
        sr.validate_lanes("income", header, cols, dates)
        for h, c in [
            (header, cols[::-1]),
            (header[:-1] + ["2025年2023年2025年2024年"], cols),
            (header[:2] + ["本银行本集团", header[-1]], cols),
        ]:
            with self.assertRaises(ValueError):
                sr.validate_lanes("income", h, c, dates)
        with self.assertRaisesRegex(ValueError, "MAP_SOURCE"):
            sr.read_map([], dict(schema="source-map.v1", pdf="bad", tables=[{}]), {"filing_sha256": "good"})
        for col in cols:
            values = dict.fromkeys(cols, "42")
            other = deepcopy(values)
            other[col] = "24"
            rows = [
                dict(label="净利润", page=1, values=values, cells=[]),
                dict(label="净利润(续)", page=2, values=other),
            ]
            with self.assertRaisesRegex(ValueError, "MAP_INCOME_CARRY"):
                sr.check_map(dict(tables=[dict(basis="income", rows=rows)]), {"facts": {}})

    def test_duplicate_margin_requires_exact_cost_and_rate(self):
        mapped = dict(
            mapping=dict(tables=[dict(basis="margin", axis="业务", page=2)]),
            tables=[
                dict(
                    basis="margin",
                    unit=dict(scale="1000"),
                    rows=[
                        dict(
                            label="甲",
                            fields={
                                k: dict(printed=v)
                                for k, v in [("rev", "10"), ("cost", "8"), ("rate", "20%"), ("points", "-2%")]
                            },
                        )
                    ],
                )
            ],
        )
        mixes = [
            dict(
                axis="业务",
                header=2,
                rows=[
                    dict(label="甲", amounts=["10000", "8000"], cells=dict(rate="20%", points="-2%")),
                    dict(label="乙"),
                ],
            )
        ]
        self.assertTrue(sr.same_margin(mapped, mixes))
        mixes[0]["axis"] = "地区"
        self.assertFalse(sr.same_margin(mapped, mixes))
        mixes[0]["axis"] = "业务"
        mixes[0]["rows"][0]["amounts"][1] = "8001"
        with self.assertRaisesRegex(ValueError, "MAP_MIX_CONFLICT"):
            sr.same_margin(mapped, mixes)

    def test_no_zero_fill_no_unreconciled_totals(self):
        ledger = dict(issuer=dict(fiscal_period="2025H1"), facts={})
        for prior in (True, False):
            key = "rev_prior" if prior else "rev"
            f = dict(
                label=key,
                yuan="100",
                type="flow",
                scope="consolidated",
                unit="元",
                currency="CNY",
                source_cells=[1],
                classification="DISCLOSED",
                page=3,
            )
            f["period"] = "2024H1" if prior else "2025H1"
            ledger["facts"][key] = f
        rows = [
            dict(
                label=name,
                values={"reported.current": v, "reported.prior": v, "weight.current": v, "weight.prior": v},
            )
            for name, v in [("甲", "25"), ("乙", "75")]
        ]
        data = dict(tables=[dict(basis="sales", rows=rows)])
        sr.check_map(data, ledger)
        rows[0]["values"]["weight.prior"] = "24"
        sr.check_map(data, ledger)
        self.assertIn("prior", rows[0]["weight_conflicts"])
        rows[1]["values"]["reported.prior"] = "74"
        with self.assertRaisesRegex(ValueError, "MAP_SALES_TOTAL"):
            sr.check_map(data, ledger)
        del ledger["facts"]["rev_prior"]
        with self.assertRaisesRegex(ValueError, "MAP_PAIR"):
            sr.check_map(data, ledger)
