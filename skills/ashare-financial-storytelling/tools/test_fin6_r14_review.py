"""R14 round two. All accounting inputs below are synthetic."""

from decimal import Decimal as D
import unittest
from copy import deepcopy
from test_fin6_generalization import fact, industrial_group, SHA
import research_capabilities as rc
from formal_candidate import cash_conversion, segment_changes
from source_publication import amount, validate_offline_comparisons, expand_claims
from notes_extract import matched_history
from dossier_profit_chain import statement_stages
import income_flow_v3 as flow
import income_flow_audit as audit


def add(ledger, **pairs):
    for k, (now, old) in pairs.items():
        for suffix, value, year in [("", now, "2025FY"), ("_prior", old, "2024FY")]:
            ledger["facts"][k + suffix] = dict(
                fact(value, year, 1), source_unit="元", source_row_label=k.split("_")[0]
            )


def threshold_bundle(value=99750000):
    now = dict(
        rev=300000000,
        cogs=150000000,
        admin=30000000,
        operating_profit=120000000,
        pretax=120000000,
        income_tax=120000000 - value,
        net_profit=value,
        parent_net=value,
    )
    facts = {k: {"yuan": str(v)} for k, v in now.items()}
    return dict(
        issuer="000001",
        period="2025FY",
        facts=facts,
        source_pdf={"source_sha256": SHA},
        sources=[dict(label="营业收入", terms=[["rev", 1]])],
        stages=statement_stages(facts),
        comparatives={"period": "2024FY", "facts": {k + "_prior": v for k, v in facts.items()}},
        editorial=dict(show_disclosed_checkpoints=True, amount_unit="亿"),
    )


class Review(unittest.TestCase):
    def test_threshold(self):
        for value, want in [
            (99750000, "1.00"),
            (99499999, "0.99"),
            (100000000, "1.00"),
            (100500000, "1.01"),
            (100499999, "1.00"),
            (99500000, "1.00"),
        ]:
            b = threshold_bundle(value)
            label = "合并净利润 " + want + "亿"
            for mobile in (True, False):
                svg = flow.render(b, mobile=mobile)
                self.assertIn(label, svg)
                audit.check(svg, b)
                wrong = "合并净利润 " + str(D(want) + D(".01")) + "亿"
                with self.assertRaisesRegex(ValueError, "SUBTOTAL_LABEL"):
                    audit.check(svg.replace(label, wrong), b)
        fmt = flow.figure_formatter(b)
        self.assertEqual(
            [fmt(x) for x in [-100500000, -499999, 0, 499999]], ["-1.01亿", "-<0.01亿", "0.00亿", "<0.01亿"]
        )

    def test_cash(self):
        l = industrial_group()
        keys = ["operating_ar_change", "operating_ap_change", "inventory_release", "depreciation", "other"]
        l["cash_reconciliation_keys"] = keys
        add(
            l,
            net_profit=(90, 100),
            operating_ar_change=(-90, 0),
            operating_ap_change=(140, 0),
            inventory_release=(-14, 0),
            depreciation=(80, 0),
            other=(-6, 0),
            cfo=(200, 100),
        )
        for sign in [1, -1]:
            claims = {}
            bridge = cash_conversion(l, claims)
            validate_offline_comparisons(l, {"quantified_claims": claims, "figures": [bridge]})
            contributions = [amount(l, row[1]) for row in bridge["rows"][1:-1]]
            self.assertEqual(sum(contributions), 100 * sign)
            if sign > 0:
                expanded = expand_claims(dict(quantified_claims=claims, figures=[bridge]), l)
                self.assertIn("36.0%", expanded["figures"][0]["analysis"])
            self.assertEqual(amount(l, claims["conversion_wc"]["expression"]), 36 * sign)
            self.assertEqual(amount(l, claims["conversion_rest"]["expression"]), 74 * sign)
            self.assertEqual("conversion_share" in claims, sign > 0)
            for k in [*keys, "net_profit", "cfo"]:
                now, old = l["facts"][k], l["facts"][k + "_prior"]
                now["yuan"], old["yuan"] = old["yuan"], now["yuan"]
        for s in ("", "_prior"):
            bad = deepcopy(l)
            bad["facts"]["other" + s]["yuan"] = "0.01"
            with self.assertRaisesRegex(ValueError, "CONVERSION_COLUMNS"):
                cash_conversion(bad, {})
        offset = deepcopy(l)
        offset["facts"]["net_profit"]["yuan"] = "0"
        offset["facts"]["cfo"]["yuan"] = "110"
        claims = {}
        chart = cash_conversion(offset, claims)
        self.assertNotIn("conversion_share", claims)
        self.assertNotIn("%", chart["analysis"])
        self.assertEqual(amount(offset, claims["conversion_wc"]["expression"]), 36)
        l["cash_reconciliation_keys"].append(keys[0])
        with self.assertRaisesRegex(ValueError, "CONVERSION_BASIS"):
            cash_conversion(l, {})

    def test_region(self):
        l = industrial_group()
        l["issuer"]["filing_sha256"] = SHA
        add(
            l,
            rev=(110, 100),
            cogs=(60, 60),
            region1_rev=(40, 50),
            region1_cost=(30, 30),
            region2_rev=(70, 50),
            region2_cost=(30, 30),
            main_rev=(80, 90),
            other_business_rev=(30, 10),
        )
        claims = {}
        text = segment_changes(l, claims)
        self.assertIn("主营方向与合计相反", text)
        self.assertIn("region1与合计方向相反", text)
        self.assertEqual(amount(l, claims["region2_move"]["expression"]), 20)
        del l["facts"]["region2_cost_prior"]
        self.assertIn("不据此拆分毛利", segment_changes(l, {}))
        l["facts"]["region1_rev"]["scope"] = "parent"
        self.assertNotIn("分地区", segment_changes(l, {}))

    def test_history_join(self):
        def part(role, rows):
            return dict(
                scope="rev",
                dim="region",
                roles={"rev": 0, role: 1},
                has_cost=role == "cost",
                has_prior=role == "rev_prior",
                rows=[
                    dict(label=name, unit=D(1), amts=[dict(printed=str(x)) for x in pair])
                    for name, *pair in rows
                ],
            )

        current = part("cost", [("A", 60, 20), ("B", 40, 30)])
        past = part("rev_prior", [("B", 40, 35), ("A", 60, 50)])
        self.assertEqual(matched_history(current, [past])["rev_prior"]["A"][0]["amts"][1]["printed"], "50")
        for bad in [
            dict(past, scope="main_rev"),
            part("rev_prior", [("A", 40, 35), ("B", 60, 50)]),
            part("rev_prior", [("B", 40, 35), ("B", 60, 50)]),
        ]:
            self.assertFalse(matched_history(current, [bad]))
        with self.assertRaisesRegex(ValueError, "COMPARATIVE_CONFLICT"):
            matched_history(current, [past, part("rev_prior", [("B", 40, 34), ("A", 60, 51)])])

    def test_financial_scope(self):
        l = industrial_group()
        add(
            l,
            rev=(120, 100),
            fin_interest_income=(300, 350),
            earned_premium=(30, 50),
            fee_income=(60, 80),
            total_rev=(510, 580),
            fincf_deposits_in=(30, 15),
            fincf_loans_out=(25, 80),
        )
        result = rc.consolidated_finance_evidence(l)
        self.assertTrue(result["opposing_directions"])
        self.assertFalse(result["publication_authorized"])
        self.assertEqual(result["financial_lines_change"], "-90")
        self.assertEqual(len(result["cash_lines"]), 2)
        self.assertIn("FINANCIAL_BUSINESS_DOMINATES_GENERAL_FORMAT", rc.assess(l)["blockers"])
        for k, v in [
            ("yuan", "30.01"),
            ("scope", "parent"),
            ("source_sha256", "0" * 64),
            ("source_unit", "千元"),
            ("source_unit", None),
        ]:
            bad = deepcopy(l)
            bad["facts"]["earned_premium"][k] = v
            self.assertEqual(rc.consolidated_finance_evidence(bad)["status"], "UNPROVEN")
        del l["facts"]["fee_income_prior"]
        del l["facts"]["fincf_deposits_in_prior"]
        result = rc.consolidated_finance_evidence(l)
        self.assertEqual(result["status"], "UNPROVEN")
        self.assertIn("fincf_deposits_in", result["cash_unpaired"])

    def test_conversion_volume_scope(self):
        from formal_candidate import conversion_volumes
        from types import SimpleNamespace
        ledger = industrial_group()
        ledger['issuer']['filing_sha256'] = SHA
        header = '产销量情况分析表 产品 单位 生产量 销售量 库存量 同比变化（%）'
        entries = ['甲类 吨', '乙类 吨', '丙类 吨', '丁类 台']
        rows = ' '.join(e+' 10.00 11.00 12.00 1.00 2.00 3.00' for e in entries)
        def run(text):
            article = dict(essays=[dict(paragraphs=[])])
            conversion_volumes([SimpleNamespace(get_text=lambda:text)], ledger, article)
            return article
        result = run(header+' '+rows)
        quotes = result['source_quotes']
        self.assertEqual(len(quotes), 4)
        self.assertTrue(all(q['text'] in header+' '+rows for q in quotes.values()))
        body = result['essays'][0]['paragraphs']
        self.assertIn('按吨计',body[1])
        self.assertIn('按台计',body[2])
        self.assertIn('并表',body[3])
        for bad in [rows, rows+' '+header, header+' 产销量情况说明 '+rows, header.replace('生产量 销售量','销售量 生产量')+' '+rows,
                    header+' '+rows.replace(' 吨','').replace(' 台','')]:
            self.assertNotIn('source_quotes', run(bad))
