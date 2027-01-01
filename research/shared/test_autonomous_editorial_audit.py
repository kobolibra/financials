"""Hostile, issuer-independent regression for the self-directed editorial loop."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autonomous_editorial_audit import (
    ROOT, SELF_REVIEW_FIELDS, _peer_candidates, audit, audit_issuer,
    changed_issuers, figure_source_refs, _quarterly_direct_cash_keys,
)

DOSSIER = ROOT / "research/issuers/600206"


def original():
    catalog = json.loads((ROOT / "site/research_catalog.json").read_text())
    issuer = next(x for x in catalog["issuers"] if x["code"] == "600206")
    record = json.loads((DOSSIER / "release-gates.json").read_text())
    ledger = json.loads((DOSSIER / "source-ledger.json").read_text())
    story = json.loads((DOSSIER / "publication.json").read_text())
    brief = json.loads((DOSSIER / "research-brief.json").read_text())
    review = json.loads((DOSSIER / "editorial-self-review.json").read_text())
    h = hashlib.sha256((ROOT / "public" / issuer["href"].lstrip("/")).read_bytes()).hexdigest()
    return [ROOT, issuer, record, ledger, story, brief, review, catalog, h]


def codes(report):
    return {x["code"] for x in report["issues"]}


class AutonomousEditorialAuditTest(unittest.TestCase):
    def test_catalog_source_first_archive_cannot_relax_strict_or_redirect_evidence(self):
        from autonomous_editorial_audit import audit_dossier
        folder=ROOT/'research/issuers/002916'
        record=json.loads((folder/'release-gates.json').read_text())
        proof=folder/'source-first-review'
        common=dict(independent_receipt=proof/'bound-ai.json',trusted_receipt_sha256=record['source_first_review']['bound_receipt_sha256'],catalog_record=record)
        for strict,path,extra in [(False,proof,{}),(True,folder,{}),(True,proof,{'trusted_receipt_sha256':'0'*64})]:
            with self.assertRaisesRegex(ValueError,'DOSSIER_INVALID_CATALOG_SOURCE_FIRST_ARCHIVE'):
                audit_dossier(ROOT,path,path/'report.html',strict=strict,**dict(common,**extra))

    def test_quarterly_direct_cash_cannot_substitute_an_available_indirect_note(self):
        required = {"sales_cash", "purchase_cash", "employee_cash", "tax_paid", "cfo"}
        ledger = {"issuer": {"statement_format": "general"},
                  "facts": {key: {} for key in required | {"other_op_in", "other_op_out"}}}
        self.assertEqual(_quarterly_direct_cash_keys({"period": "20269M"}, ledger),
                         ledger["facts"].keys())
        self.assertFalse(_quarterly_direct_cash_keys({"period": "2026H1"}, ledger))
        self.assertFalse(_quarterly_direct_cash_keys({"period": "20269M"},
                         {**ledger, "cash_reconciliation_keys": ["inventory_release"]}))
        del ledger["facts"]["employee_cash"]
        self.assertFalse(_quarterly_direct_cash_keys({"period": "20269M"}, ledger))

    def test_peer_ranking_prefers_actual_industry_and_excludes_the_same_issuer(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "public").mkdir()
            catalog = {"issuers": []}
            for code, industry, length in (("100001", "manufacturing", 40),
                                           ("100002", "pharma", 1),
                                           ("100003", "pharma", 80)):
                folder = root / "research/issuers" / code
                folder.mkdir(parents=True)
                (folder / "release-gates.json").write_text(json.dumps({
                    "sector_adapter": "industrial", "period": "2025FY"}))
                (folder / "publication.json").write_text(json.dumps({
                    "figures": [{"family": "comparison"}] * length}))
                (root / "public" / f"{code}.html").write_text(code)
                catalog["issuers"].append({"code": code, "industry": industry,
                                           "href": f"/{code}.html"})
            subject = {"code": "100003", "industry": "pharma", "period": "2026H1"}
            record = {"sector_adapter": "industrial", "period": "2026H1"}
            peers = _peer_candidates(root, subject, record, catalog)
        self.assertEqual([p["code"] for p in peers], ["100002", "100001"])

    def test_selected_exhibit_must_carry_a_real_thesis_operand(self):
        args = original()
        lead, runner_up = args[5]["theses"][:2]
        args[5]["editorial_selection"] = {
            "version": 2,
            "lead_thesis_id": lead["id"],
            "candidates": [
                {"question": lead["question"], "source_fact_keys": lead["source_fact_keys"],
                 "decision": "lead", "rationale": "Lead evidence from the original filing."},
                {"question": runner_up["question"], "source_fact_keys": runner_up["source_fact_keys"],
                 "decision": "support", "rationale": "A separate lead supported by the same filing."},
            ],
            "lead_exhibit": {"figure_id": "empty-proof", "answer": lead["conclusion"],
                             "alternative": "Text and a source table", "tradeoff": "Readability"},
        }
        args[4]["figures"].append({"id": "empty-proof", "family": "comparison", "pairs": []})
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("EDITORIAL_LEAD_EXHIBIT_MISSING_THESIS_OPERANDS", codes(out))

    def test_full_year_reports_missing_author_peer_review_as_debt_not_excellence(self):
        args = original()
        args[6].pop("peer_calibration", None)
        args[6].pop("chart_reviews", None)
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertGreaterEqual(out["source_opportunities"], 7)
        self.assertEqual(out["schema"], "financials.autonomous_editorial_audit.v1")
        self.assertIn("PEER_CALIBRATION_MISSING", codes(out))
        self.assertIn("CHART_BY_CHART_REVIEW_MISSING", codes(out))
        self.assertNotEqual(out["verdict"], "READY_FOR_HUMAN_INDEPENDENT_REVIEW_NOT_CERTIFIED")
        self.assertEqual(out["independent_human_review"], "NOT_CHECKED")

    def test_four_chart_synopsis_does_not_get_credit_for_available_economics(self):
        args = original()
        args[4] = copy.deepcopy(args[4])
        args[4]["figures"] = args[4]["figures"][:4]
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertGreater(out["blocker_count"], 0)
        self.assertIn("MISSING_CASH_CLOSE", codes(out))
        self.assertIn("MISSING_BALANCE_STRUCTURE", codes(out))

    def test_display_words_or_family_labels_cannot_replace_exact_fact_operands(self):
        args = original()
        args[4] = copy.deepcopy(args[4])
        fake = next(x for x in args[4]["figures"] if x["id"] == "region-income")
        fake["facts"] = []
        fake["takeaway"] = "region1_rev region1_cost region2_rev region2_cost rev cogs"
        self.assertEqual(figure_source_refs(fake, set(args[3]["facts"])), set())
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("MISSING_DISCLOSED_INCOME", codes(out))

    def test_substring_cash_close_forgeries_fail(self):
        args = original()
        args[4] = copy.deepcopy(args[4])
        f = next(x for x in args[4]["figures"] if x["id"] == "cash-closure")
        f["rows"] = [["cfo and cash_close seem real", "cfo_fake", "start"],
                     ["cash closes here", "cash_close_fake", "total"]]
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertIn("MISSING_CASH_CLOSE", codes(out))

    def test_stale_pdf_and_html_are_blockers(self):
        for field, bad in (("reviewed_html_sha256", "0" * 64),
                           ("reviewed_source_pdf_sha256", "0" * 64)):
            args = original()
            args[6] = copy.deepcopy(args[6])
            args[6][field] = bad
            out = audit(*args[:8], html_sha=args[8])
            expect = "REVIEW_STALE_HTML" if "html" in field else "REVIEW_STALE_PDF"
            with self.subTest(field=field):
                self.assertIn(expect, codes(out))
                self.assertEqual(out["verdict"], "BLOCK")

    def test_peer_benchmark_requires_current_bytes_and_real_comparison(self):
        args = original()
        peers = _peer_candidates(args[0], args[1], args[2], args[7])
        self.assertGreaterEqual(len(peers), 2)
        args[6] = copy.deepcopy(args[6])
        args[6]["peer_calibration"] = {
            "peers": [
                dict(code=x["code"], html_sha256="0" * 64,
                     research_delta="A " * 40, visual_delta="B " * 40)
                for x in peers[:2]
            ]
        }
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("PEER_CALIBRATION_STALE_OR_VAGUE", codes(out))
        self.assertNotIn("PEER_CALIBRATION_MISSING", codes(out))

    def test_chart_by_chart_review_fields_are_a_real_checklist(self):
        args = original()
        args[6] = copy.deepcopy(args[6])
        ids = [f["id"] for f in args[4]["figures"]]
        args[6]["chart_reviews"] = {
            fid: {field: "For " + fid + ": source-bound five-second finding, period, and layout."
                  for field in SELF_REVIEW_FIELDS} for fid in ids
        }
        out = audit(*args[:8], html_sha=args[8])
        self.assertNotIn("CHART_BY_CHART_REVIEW_MISSING", codes(out))
        self.assertFalse(any(x.startswith("CHART_REVIEW_INCOMPLETE") for x in codes(out)))
        args[6]["chart_reviews"][ids[0]]["mobile_readability"] = ""
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("CHART_REVIEW_INCOMPLETE_" + ids[0], codes(out))

    def test_copy_paste_visual_praise_cannot_clear_the_review_queue(self):
        args = original()
        args[6] = copy.deepcopy(args[6])
        ids = [f["id"] for f in args[4]["figures"]]
        args[6]["chart_reviews"] = {
            fid: {field: "This generic page is beautiful and readable for everyone."
                  for field in SELF_REVIEW_FIELDS} for fid in ids
        }
        result = audit(*args[:8], html_sha=args[8])
        self.assertIn("CHART_REVIEW_COPYPASTE", codes(result))

    def test_same_peer_praise_repeated_does_not_prove_calibration(self):
        args = original()
        args[6] = copy.deepcopy(args[6])
        peers = _peer_candidates(args[0], args[1], args[2], args[7])
        generic = ("Both examples are well designed and analyzed, so this report "
                   "now has excellent visual and financial quality.")
        args[6]["peer_calibration"] = {"peers": [
            {"code": p["code"], "html_sha256": p["html_sha256"],
             "research_delta": generic, "visual_delta": generic}
            for p in peers[:2]]}
        result = audit(*args[:8], html_sha=args[8])
        self.assertIn("PEER_CALIBRATION_COPYPASTE", codes(result))

    def test_same_research_question_repeated_demands_revision(self):
        args = original()
        args[4] = copy.deepcopy(args[4])
        figs = args[4]["figures"]
        figs[1]["question"] = figs[0]["question"]
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("DUPLICATE_RESEARCH_QUESTION", codes(out))

    def test_no_auto_fake_human_signoff(self):
        args = original()
        args[2] = copy.deepcopy(args[2])
        args[2]["gates"]["INDEPENDENT_HUMAN_REVIEW"]["status"] = "PASS"
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("HUMAN_REVIEW_UNVERIFIED", codes(out))

    def test_new_period_beyond_industrial_basis_is_not_auto_certified(self):
        args = original()
        args[2] = copy.deepcopy(args[2])
        args[2]["period"] = "2026Q1"
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("SECTOR_OR_PERIOD_COVERAGE_NOT_ESTABLISHED", codes(out))

    def test_review_task_template_has_not_checked_not_a_fake_pass(self):
        from autonomous_editorial_audit import main
        with tempfile.TemporaryDirectory() as dirname:
            tmp = Path(dirname)
            with patch("sys.argv", [
                "autonomous_editorial_audit.py", "--code", "600206",
                "--root", str(ROOT), "--out", str(tmp / "audit.json"),
                "--review-template", str(tmp / "todo.json"),
            ]):
                self.assertEqual(main(), 0)
            tasks = json.loads((tmp / "todo.json").read_text())
            audit_report = json.loads((tmp / "audit.json").read_text())["reports"][0]
            self.assertEqual(tasks["status"], "NOT_CHECKED")
            self.assertEqual(tasks["reviewed_html_sha256"], audit_report["html_sha256"])
            expected_ids = {figure["id"] for figure in original()[4]["figures"]}
            self.assertEqual(set(tasks["chart_reviews"]), expected_ids)
            self.assertTrue(all(v["five_second_answer"] == "NOT_CHECKED"
                                for v in tasks["chart_reviews"].values()))
            self.assertEqual(tasks["independent_human_review"], "NOT_CHECKED")

    def test_current_issuer_cli_loader_is_source_grounded(self):
        out = audit_issuer(ROOT, "600206")
        self.assertRegex(out["original_pdf_sha256"], "^[a-f0-9]{64}$")
        self.assertRegex(out["html_sha256"], "^[a-f0-9]{64}$")
        self.assertIn("CASH_CLOSE", {v["topic"] for v in out["source_topics"]})

    def test_period_issuer_is_not_silently_aliased_to_primary_period(self):
        result = audit_issuer(ROOT, "600036@2026Q1")
        self.assertEqual(result["period"], "2026Q1")
        self.assertEqual(result["issuer_period"], "600036@2026Q1")
        self.assertNotIn("SECTOR_OR_PERIOD_COVERAGE_NOT_ESTABLISHED", codes(result))
        self.assertEqual(result["independent_human_review"], "NOT_CHECKED")
        topics = {topic["topic"]: topic["status"] for topic in result["source_topics"]}
        self.assertEqual(topics["BANK_NET_INTEREST_BRIDGE"], "COVERED_WITH_SOURCE_KEYS")
        self.assertEqual(topics["BANK_AVERAGE_EARNING_ASSETS"], "COVERED_WITH_SOURCE_KEYS")
        self.assertNotIn("CASH_CLOSE", topics)

    def test_changed_period_dossier_and_explicit_catalog_route_discovered(self):
        with patch("autonomous_editorial_audit.subprocess.run") as cmd:
            cmd.return_value.stdout = (
                "research/issuers/600036/2026Q1/publication.json\n"
                "research/issuers/600206/figure-briefs.json\n"
                "public/600206.html\n"
            )
            self.assertEqual(changed_issuers(ROOT, "origin/main"),
                             ["600036@2026Q1", "600206"])


    def test_modified_real_issuer_files_are_detected_not_skill_docs(self):
        with patch("autonomous_editorial_audit.subprocess.run") as cmd:
            cmd.return_value.stdout = (
                "research/issuers/600206/publication.json\n"
                "public/600206.html\n"
                "skills/ashare-financial-storytelling/SKILL.md\n"
                "research/issuers/600690/source-ledger.json\n"
            )
            self.assertEqual(changed_issuers(ROOT, "origin/main"),
                             ["600206", "600690"])
            self.assertEqual(cmd.call_args.kwargs["check"], True)


    def test_dossier_source_and_browser_changes_trigger_reaudit(self):
        with patch("autonomous_editorial_audit.subprocess.run") as cmd:
            cmd.return_value.stdout = (
                "research/issuers/600206/source/600206_2025FY_complete_original.pdf\n"
                "research/issuers/600036/2026Q1/visual-qa/result.json\n"
                "research/issuers/600690/extracted/p087.txt\n"
            )
            self.assertEqual(changed_issuers(ROOT, "origin/main"),
                             ["600036@2026Q1", "600206", "600690"])

    def test_catalog_figure_count_change_reaudits_without_route_change(self):
        before = original()[7]
        next(x for x in before["issuers"] if x["code"] == "600206")["figures"] -= 1
        with patch("autonomous_editorial_audit.subprocess.run") as cmd:
            cmd.side_effect = [
                type("Diff", (), {"stdout": "site/research_catalog.json\n"})(),
                type("Base", (), {"stdout": json.dumps(before)})(),
            ]
            self.assertEqual(changed_issuers(ROOT, "origin/main"), ["600206"])

    def test_changed_linked_ledger_reaudits_the_report_that_uses_it(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "research/issuers/688498"
            folder.mkdir(parents=True)
            (root / "site").mkdir()
            (root / "site/research_catalog.json").write_text(json.dumps({"issuers": [{
                "code": "688498", "href": "/688498.html",
                "source_publication": "research/issuers/688498",
            }]}))
            linked = "research/issuers/688498/2026H1/source-ledger.json"
            (folder / "publication.json").write_text(json.dumps({
                "external_ledgers": {"h1": {"path": linked}},
            }))
            with patch("autonomous_editorial_audit.subprocess.run") as cmd:
                cmd.return_value.stdout = linked + "\n"
                self.assertEqual(changed_issuers(root, "origin/main"), ["688498"])

    def test_uncataloged_public_report_is_a_hard_error(self):
        with patch("autonomous_editorial_audit.subprocess.run") as cmd:
            for unpublished in ("public/123456.html", "public/research/v10/123456.html"):
                cmd.return_value.stdout = unpublished + "\n"
                with self.subTest(unpublished=unpublished):
                    with self.assertRaisesRegex(ValueError, "UNCATALOGED_PUBLISHED_ISSUER_ROUTE"):
                        changed_issuers(ROOT, "origin/main")

    def test_invalid_research_thesis_is_blocking_not_merely_a_chart_warning(self):
        args = original()
        args[5] = copy.deepcopy(args[5])
        args[5]["source_pdf_sha256"] = "0" * 64
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertIn("RESEARCH_EVIDENCE_INVALID", codes(out))
        self.assertEqual(out["verdict"], "BLOCK")

    def test_research_claim_math_is_a_required_editorial_precondition(self):
        args = original()
        args[5] = copy.deepcopy(args[5])
        args[5]["theses"][0]["calculations"][0]["expected_yuan"] = "1"
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertIn("RESEARCH_EVIDENCE_INVALID", codes(out))
        self.assertEqual(out["verdict"], "BLOCK")

    def test_legal_industrial_sankey_must_reach_parent_and_lead(self):
        args = original()
        story = args[4]
        primary = story["figures"].pop(0)
        self.assertEqual(primary["family"], "income_flow_v3")
        story["figures"].append(primary)
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertIn("COMPLETE_PROFIT_SANKEY_NOT_PRIMARY", codes(out))
        self.assertEqual(out["verdict"], "BLOCK")

    def test_rendered_complete_profit_flow_reconciles_original_subtotals(self):
        from source_publication import chart
        from source_publication_audit import check_vector_source
        args = original()
        ledger, story = args[3], args[4]
        for mobile in (False, True):
            markup = chart(ledger, story["figures"][0], mobile)
            self.assertIn('data-chain-node="parent"', markup)
            self.assertEqual(check_vector_source(markup, ledger)["status"], "PASS")
            self.assertIn("税前利润 2.87亿 · 合并净利润 2.44亿", markup)
            forged = markup.replace("合并净利润 2.44亿", "合并净利润 2.65亿")
            with self.assertRaisesRegex(ValueError, "DISCLOSED_SUBTOTAL_LABEL_MISSING_OR_FALSE"):
                check_vector_source(forged, ledger)

    def test_signed_bridge_subtotal_must_equal_original_row(self):
        args = original()
        f = next(row for row in args[4]["figures"] if row["id"] == "profit-to-parent")
        self.assertNotIn("MISSING_PROFIT_TO_PARENT_CHAIN", codes(audit(*args[:8], html_sha=args[8])))
        f["source_checkpoints"]["11"] = "pretax"
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("SIGNED_BRIDGE_CHECKPOINT_INVALID", codes(out))
        self.assertEqual(out["verdict"], "BLOCK")

    def test_mismatched_source_identity_cannot_be_published(self):
        args = original()
        args[3] = copy.deepcopy(args[3])
        args[3]["issuer"]["code"] = "123456"
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertIn("REPORT_ISSUER_MISMATCH", codes(out))


    def test_browser_receipt_must_be_current_html_sha(self):
        args = original()
        args[6] = copy.deepcopy(args[6])
        args[6]["browser_evidence"]["current_html_sha256"] = "0" * 64
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("BROWSER_PROOF_STALE", codes(out))
        args = original()
        args[6] = copy.deepcopy(args[6])
        args[6]["browser_evidence"]["chromium_receipt"] = "research/issuers/does-not-exist.json"
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("BROWSER_RECEIPT_MISSING", codes(out))

    def test_declared_webkit_view_is_not_a_native_receipt(self):
        args = original()
        args[6]["browser_evidence"].pop("webkit_receipt", None)
        out = audit(*args[:8], html_sha=args[8])
        missing = [issue for issue in out["issues"]
                   if issue["code"] == "BROWSER_RECEIPT_MISSING"]
        self.assertTrue(any("webkit" in issue["detail"] for issue in missing))
        self.assertEqual(out["verdict"], "BLOCK")

    def test_browser_review_requires_all_native_viewports(self):
        args = original()
        args[6] = copy.deepcopy(args[6])
        args[6]["required_viewports"] = [{"browser": "chromium", "width": 1440}]
        out = audit(*args[:8], html_sha=args[8])
        self.assertIn("BROWSER_VIEWPORT_COVERAGE_MISSING", codes(out))


    def test_original_pdf_bytes_must_match_ledger_even_if_html_is_unchanged(self):
        args = original()
        args[3] = copy.deepcopy(args[3])
        args[3]["source"]["original_bytes_sha256"] = "0" * 64
        out = audit(*args[:8], html_sha=args[8], strict=True)
        self.assertIn("SOURCE_PDF_BYTES_CHANGED", codes(out))
        self.assertEqual(out["verdict"], "BLOCK")

    def test_original_pdf_must_not_be_a_missing_or_escaped_path(self):
        for source_path in ("research/issuers/600206/source/missing.pdf",
                            "../../etc/passwd"):
            args = original()
            args[3] = copy.deepcopy(args[3])
            args[3]["source"]["source_path"] = source_path
            out = audit(*args[:8], html_sha=args[8], strict=True)
            with self.subTest(source_path=source_path):
                self.assertIn("SOURCE_PDF_NOT_ARCHIVED", codes(out))


    def test_legacy_changed_article_requires_all_current_source_browser_proof(self):
        # A legacy issuer has no new publisher dossier. It is eligible only
        # because nine real current screenshots/exports and the original PDF
        # are cryptographically archived under the current HTML fingerprint.
        out = audit_issuer(ROOT, "000333", strict=True)
        self.assertEqual(
            out["verdict"],
            "LEGACY_ALL_FIGURES_SOURCE_VERIFIED_NOT_NEW_EDITORIAL_CERTIFIED")
        self.assertEqual(out["independent_human_review"], "NOT_CHECKED")
        self.assertEqual(out["blocker_count"], 0)
        self.assertEqual(out["source_opportunities"], 0)
        with patch("audit_unified_visual_corpus.verified_complete_migration",
                   return_value=False):
            with self.assertRaisesRegex(
                    ValueError, "LEGACY_CHANGED_REPORT_CURRENT_BROWSER_PROOF_MISSING"):
                audit_issuer(ROOT, "000333", strict=True)



class CatalogBalanceTest(unittest.TestCase):
    def test_two_period_balance_requires_a_rendered_reconciliation(self):
        from autonomous_editorial_audit import reconciled_balance_table
        folder = ROOT / "research/issuers/002410"
        ledger = json.loads((folder / "source-ledger.json").read_text())
        story = json.loads((folder / "publication.json").read_text())
        figure = next(f for f in story["figures"] if f["id"] == "balance-structure")
        self.assertTrue(reconciled_balance_table(ledger, figure))
        for bad in ([], figure["change_table"][:-1], list(reversed(figure["change_table"]))):
            self.assertFalse(reconciled_balance_table(ledger, dict(figure, change_table=bad)))
        for suffix in ("", "_prior"):
            broken = copy.deepcopy(ledger)
            broken["facts"]["equity" + suffix]["yuan"] = "0"
            self.assertFalse(reconciled_balance_table(broken, figure))

    def test_missing_reconciliation_cannot_be_approved_by_a_caption(self):
        from autonomous_editorial_audit import reconciled_balance_table
        self.assertFalse(reconciled_balance_table({}, dict(family="comparison",
                         question="资产 = 负债 + 权益", facts=["assets", "liabilities", "equity"])))


if __name__ == "__main__":
    unittest.main()
