from team_review import (
    ROLES,
    check,
    prepare,
    read,
    recheck,
    seal,
    sha,
    template,
    write,
    catalog_preview,
)
from pathlib import Path
import uuid, unittest
from tempfile import TemporaryDirectory

AUTHOR = str(uuid.uuid4())

from unittest.mock import patch
from autonomous_editorial_audit import review_binding, figure_shots, RUBRIC


class Fixture(unittest.TestCase):
    def setUp(self):
        # Synthetic single-chart dossier, no issuer or human receipts.
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        d = self.tmp / "work" / "TEST"
        d.mkdir(parents=True)
        self.d = d
        (self.tmp / "site").mkdir()
        write(self.tmp / "site/research_catalog.json", {})
        for name in [
            "peer-a.html",
            "peer-b.html",
            "report.html",
            "original.pdf",
            "review.html",
            "recalc.json",
            "editorial-manifest.json",
            "research-brief.json",
        ]:
            write(d / name, {"fixture": name})
        write(
            d / "source-ledger.json",
            dict(
                source=dict(original_bytes_sha256=sha(d / "original.pdf")),
                issuer=dict(fiscal_period="TEST"),
            ),
        )
        write(d / "publication.json", dict(figures=[dict(id="test")]))
        b = review_binding(d, d / "report.html")
        write(d / "binding.json", b)
        write(
            d / "editorial-self-review.json",
            dict(
                author="AI " + AUTHOR,
                review_binding=b,
                chart_reviews={
                    "test": dict(
                        scores=dict.fromkeys(RUBRIC, 3),
                        p0=False,
                        screenshots=figure_shots("test"),
                    )
                },
            ),
        )
        write(
            d / "strict.json",
            dict(
                review_binding=b,
                strict_requested=True,
                blocker_count=1,
                revision_count=0,
                issues=[dict(code="INDEPENDENT_REVIEW_UNBOUND")],
                verdict="BLOCK",
                independent_human_review="NOT_CHECKED",
            ),
        )
        prepare(d)
        self.assertIsNone(read(d / "finance.json")["decision"])
        with self.assertRaisesRegex(ValueError, "FROZEN"):
            prepare(d)
        self.pins = [sha(d / "manifest.json")]
        for role in ROLES:
            x = template(d, role)
            x.update(
                session_id=str(uuid.uuid4()),
                model="TEST FIXTURE",
                decision="PASS",
                p0=False,
            )
            row = x["figures"]["test"]
            row.update(
                evidence="SYNTHETIC EVIDENCE ONLY " + role,
                counterexample="SYNTHETIC COUNTEREXAMPLE " + role,
                decision="PASS",
                scores=dict.fromkeys(row["scores"], 3),
            )
            write(d / role, x)
            self.pins.extend([d / role, sha(d / role), x["session_id"]])

    def run_again(self, defect=False):
        r = dict(
            strict_requested=True,
            issues=[dict(code="TEST_BLOCK")] if defect else [],
            blocker_count=int(defect),
            revision_count=0,
            html_sha256=sha(self.d / "report.html"),
            independent_human_review="NOT_CHECKED",
            verdict=(
                "BLOCK"
                if defect
                else "READY_FOR_HUMAN_INDEPENDENT_REVIEW_NOT_CERTIFIED"
            ),
        )
        with patch("autonomous_editorial_audit.audit", return_value=r), patch(
            "source_publication.publish", return_value=self.d / "report.html"
        ):
            return recheck(self.tmp, self.d, self.pins, AUTHOR)

    def test_reachable(self):
        old = sha(self.d / "strict.json")
        self.assertFalse(self.run_again()["publication_authorized"])
        self.assertEqual(old, sha(self.d / "strict.json"))

    def test_strict(self):
        with self.assertRaisesRegex(ValueError, "STRICT_BLOCK"):
            self.run_again(True)

    def test_semantic_failure_survives_valid_returns(self):
        with patch(
            "source_publication.validate_figure_copy",
            side_effect=ValueError("DOSSIER_STOCK_FLOW_CAPTION"),
        ):
            with self.assertRaisesRegex(ValueError, "STRICT_BLOCK"):
                self.run_again()

    def test_reject(self):
        path = self.d / "visual"
        original = read(path)
        for change in [
            dict(decision="FAIL"),
            dict(identity_type="human"),
            dict(session_id=AUTHOR),
            dict(session_id=self.pins[3]),
            dict(p0=True),
            dict(figures={}),
            dict(manifest_sha256="wrong"),
            dict(role="finance"),
        ]:
            x = dict(original, **change)
            write(path, x)
            self.pins[-2:] = [sha(path), x["session_id"]]
            with self.assertRaises(ValueError):
                check(self.d, self.pins, AUTHOR)

    def test_score(self):
        x = read(self.d / "finance")
        x["figures"]["test"]["scores"]["R1"] = 1
        write(self.d / "finance", x)
        with self.assertRaisesRegex(ValueError, "DIGEST"):
            check(self.d, self.pins, AUTHOR)
        self.pins[2] = sha(self.d / "finance")
        with self.assertRaisesRegex(ValueError, "SCORES"):
            check(self.d, self.pins, AUTHOR)

    def test_input(self):
        for name in (
            "original.pdf",
            "editorial-self-review.json",
            "peer-a.html",
            "report.html",
            "strict.json",
        ):
            p = self.d / name
            before = p.read_bytes()
            p.write_bytes(before + b" ")
            with self.assertRaisesRegex(ValueError, "MANIFEST"):
                check(self.d, self.pins, AUTHOR)
            p.write_bytes(before)

    def test_route(self):
        write(
            self.tmp / "site/research_catalog.json",
            dict(issuers=[], published_issuer_count=0),
        )
        row = dict(href="/new.html")
        with patch("sys.path", list(__import__("sys").path)):
            import sys

            sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "site"))
            with patch("portal_builder.build") as build:
                self.assertEqual(catalog_preview(self.tmp, self.d, row), "/new.html")
                build.assert_called_once()
                self.assertNotIn("source_publication", row)
                self.assertEqual(
                    read(self.tmp / "site/research_catalog.json")["issuers"], []
                )
                with self.assertRaises(ValueError):
                    catalog_preview(self.tmp, self.d, dict(row, legacy_ledger="x"))
                with self.assertRaises(ValueError):
                    catalog_preview(self.tmp, self.d, dict(href="/../x.html"))

    def test_pins(self):
        for idx in (0, 2, 3, 5, 6):
            pins = self.pins.copy()
            pins[idx] = str(uuid.uuid4())
            with self.assertRaises(ValueError):
                check(self.d, pins, AUTHOR)
        with self.assertRaises(ValueError):
            check(self.d, self.pins, str(uuid.uuid4()))


class Copy(unittest.TestCase):
    def test_balance(self):
        from formal_candidate import stock_copy
        from source_publication import expand_claims, validate_figure_copy

        claims = {}
        f = dict(
            family="stock_delta",
            **stock_copy(dict(items=[["预收", "liability", "prior", "now"]]), claims)
        )
        story = expand_claims(
            dict(figures=[f], quantified_claims=claims),
            dict(facts=dict(now=dict(yuan="100000000"), prior=dict(yuan="200000000"))),
        )
        self.assertIn("-1.0000", story["figures"][0]["takeaway"])
        validate_figure_copy(story)
        duplicate = dict(
            family="signed_bridge", analysis=story["figures"][0]["analysis"]
        )
        with self.assertRaisesRegex(ValueError, "DOSSIER_STOCK_FLOW_CAPTION"):
            validate_figure_copy(dict(figures=[duplicate, story["figures"][0]]))
        for text in (
            "这是现金流量表补充资料中的调节量。",
            "相对合并净利的差额为1亿元",
            "图 03",
        ):
            story["figures"][0]["counter"] = text
            with self.assertRaises(ValueError):
                validate_figure_copy(story)

    def test_placeholder(self):
        from source_publication import expand_claims, validate_figure_copy

        for text in ("{v2p_gm}", "{{unbound}}", "[p:gm]", "{{bad }"):
            with self.assertRaises(ValueError):
                validate_figure_copy(
                    expand_claims(dict(figures=[dict(takeaway=text)]), {})
                )


class FigureReading(unittest.TestCase):
    def test_numbered_sources(self):
        from unified_income_sankey import FlowPlan, render_income_sankey

        plan = FlowPlan(
            "123456",
            "BANK_NET_INCOME_TO_OPERATING_PROFIT",
            "来源",
            "收入",
            "去向",
            (("a", "净息", 120000000), ("b", "非息", 80000000)),
            (("c", "支出", 100000000, "cost"), ("d", "利润", 100000000, "profit")),
            footnote="合成测试数据",
        )
        raw = render_income_sankey(plan, mobile=True, number_sources=True)
        self.assertEqual(raw.count("source-index"), 2)
        self.assertNotIn("source-index", render_income_sankey(plan, mobile=True))

    def test_two_period_amounts(self):
        from source_publication import change_table, cited

        ledger = dict(
            issuer={},
            facts={
                k: dict(period=p, yuan=v, type="flow")
                for k, p, v in [
                    ("a", "2026H1", "80000000"),
                    ("a_prior", "2025H1", "110000000"),
                ]
            },
        )
        fig = dict(family="signed_bridge", change_table=[["净额", [["a", 1]]]])
        self.assertEqual(cited(fig), ["a", "a_prior"])
        self.assertIn("-0.30", change_table(ledger, fig))
        ledger["facts"]["a_prior"]["type"] = "stock"
        with self.assertRaises(ValueError):
            change_table(ledger, fig)

    def test_gain_entry_above_costs(self):
        from test_income_flow_v3 import v3
        from income_flow_v3 import render
        from income_flow_audit import check as audit_svg
        from xml.etree import ElementTree as ET

        b = v3("300394@20269M")
        svg = render(b, separate_gains=True)
        audit_svg(svg, b)
        ys = {
            n.get("data-chain-node"): float(n.get("y"))
            for n in ET.fromstring(svg).iter()
            if n.get("data-chain-node")
        }
        self.assertLess(ys["gain-op"], ys["operating"])
        self.assertLess(ys["gain-final"], ys["parent"])
