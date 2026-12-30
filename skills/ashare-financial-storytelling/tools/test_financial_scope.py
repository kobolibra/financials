"""Synthetic filings exercise the intake, rendering contract and refusal boundaries."""

import json
import unittest
from tempfile import TemporaryDirectory
from copy import deepcopy
import fin_intake as fi
import research_capabilities as rc
import financial_scope as fs
import analysis_workbook as aw
from pathlib import Path
from fin_intake import pymupdf


def fixture(trust, path, *, bank=False, split=False):
    doc = pymupdf().open()

    def page():
        global p
        p = doc.new_page(width=610, height=850)

    def text(x, y, s):
        p.insert_text((x, y), s, fontname="china-s", fontsize=10)

    def table(title, rows):
        page()
        text(40, 45, "合并" + title)
        text(40, 65, "单位：元  币种：人民币")
        text(40, 90, "项目")
        for x, y in [(323, 2025), (463, 2024)]:
            text(
                x,
                90,
                (
                    str(y) + ("年6月30日" if y == 2025 else "年12月31日")
                    if title == "资产负债表"
                    else str(y) + "年1至6月"
                ),
            )
        for i, (k, a, b) in enumerate(rows):
            h = 120 + 22 * i
            if split and title=='利润表':
                if i==6:
                    page()
                h=630+22*i if i<6 else 55+22*(i-6)
            text(40, h, k)
            for x, v in [(420, a), (555, b)]:
                if v is None:
                    continue
                s = f"{v*1000000:,.2f}"
                p.insert_text((x - 5.5 * len(s), h), s, fontsize=10)

    page()
    text(40, 64, "证券代码：600001")
    text(40, 90, "示例" + ("银行" if bank else "信托" if trust else "控股") + "股份有限公司")
    text(40, 120, "2025年半年度报告")
    text(40, 170, "本公司主要从事信托业务、固有业务和中介业务。" if trust else "本公司经营多项业务。")
    table(
        "资产负债表",
        [
            ("货币资金", 300, 240),
            ("发放贷款和垫款", 900, 850),
            ("资产总计", 1200, 1090),
            ("负债合计", 800, 750),
            ("所有者权益合计", 400, 340),
            ("负债和所有者权益总计", 1200, 1090),
        ],
    )
    profit = (
        [
            ("营业收入", 180, 160),
            ("利息净收入", 80, 75),
            ("利息收入", 110, 102),
            ("利息支出", 30, 27),
            ("手续费及佣金净收入", 60, 70),
            ("公允价值变动收益", 40, 15),
            ("营业支出", 100, 90),
            ("税金及附加", 5, 6),
            ("业务及管理费", 90 if bank else 95, 80 if bank else 84),
            *([("信用减值损失", 5, 4)] if bank else []),
        ]
        if trust
        else [
            ("营业总收入", 470, 490),
            ("其中：营业收入", 100, 80),
            ("利息收入", 200, 220),
            ("已赚保费", 140, 150),
            ("手续费及佣金收入", 30, 40),
            ("营业总成本", 390, 420),
            ("营业成本", 390, 420),
        ]
    )
    table(
        "利润表",
        profit
        + [
            ("营业利润", 80, 70),
            ("营业外收入", 5, 6),
            ("营业外支出", 3, 4),
            ("利润总额", 82, 72),
            ("所得税费用", 22, 20),
            ("净利润", 60, 52),
            ("归属于母公司股东的净利润", 55, 47),
            ("少数股东损益", 5, 5),
        ],
    )
    table(
        "现金流量表",
        [
            ("经营活动产生的现金流量", None, None),
            (
                ("客户存款和同业存放款项净增加额", 150, 160)
                if not trust
                else ("收到其他与经营活动有关的现金", 150, 160)
            ),
            ("经营活动现金流入小计", 150, 160),
            ("客户贷款及垫款净增加额", 100, None),
            ("支付其他与经营活动有关的现金", 30, 80),
            ("经营活动现金流出小计", 130, 80),
            ("经营活动产生的现金流量净额", 20, 80),
            ("投资活动产生的现金流量净额", 10, 20),
            ("筹资活动产生的现金流量净额", 30, 40),
            ("现金及现金等价物净增加额", 60, 140),
            ("期初现金及现金等价物余额", 240, 100),
            ("期末现金及现金等价物余额", 300, 240),
        ],
    )
    doc.save(path)
    doc.close()


class ScopeTest(unittest.TestCase):
    def source(self, trust, split=False):
        import subprocess, sys

        (fi.ROOT / "work").mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=fi.ROOT / "work")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        pdf = root / "example.pdf"
        fixture(trust, pdf,split=split)
        r = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).with_name("start_report.py")),
                str(pdf),
                "--work-root",
                str(root / "intake"),
            ],
            text=True,
            capture_output=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout[-600:])
        ledger = json.loads(next((root / "intake").glob("*/*/source-ledger.json")).read_text())
        with pymupdf().open(pdf) as doc:
            wb = aw.build(ledger)
            brief, draft = fs.compile_finance(ledger, wb, doc)
            from research_depth import validate_argument

            validate_argument(ledger, brief, draft["new_figures"])
        return ledger, draft

    def test_statement_link(self):
        from table_evidence import collect
        ledger,_=self.source(True,True)
        link=ledger['table_evidence']['links']['tax_surcharge_prior']
        self.assertEqual((link['header_page'],link['page'],link['column'],link['period']),(3,4,1,'2024H1'))
        path=fi.ROOT / ledger['source']['source_path']
        for title in ('单位：万元','母公司利润表','2023年半年度报告','另一集团'):
            with pymupdf().open(path) as doc:
                doc[3].insert_text((40,25),title,fontname='china-s',fontsize=10)
                with self.assertRaisesRegex(ValueError,'BANK_TABLE_HEADER'):
                    collect(doc,ledger)
        with pymupdf().open(path) as doc:
            broken=deepcopy(ledger)
            broken['facts']['tax_surcharge_prior']['period']='2025H1'
            with self.assertRaisesRegex(ValueError,'BANK_TABLE_HEADER'):
                collect(doc,broken)

    def test_trust_vs_bank(self):
        ledger, draft = self.source(True)
        self.assertEqual(rc.sector_of(ledger), "trust")
        self.assertIn("方向反转", draft["glance"][1])
        self.assertNotIn("deposits", ledger["facts"])
        wrong = deepcopy(ledger)
        wrong["issuer"]["name"] = "示例银行股份有限公司"
        with self.assertRaisesRegex(ValueError, "TRUST_MODEL_CONFLICT"):
            fs.components(wrong)
        del wrong["financial_scope"]
        self.assertIsNone(fs.identify(wrong, {1: "本公司以信托业务、固有业务和中介业务为主。"}))
        self.assertEqual(rc.sector_of(wrong), "bank")
        self.assertIsNone(fs.identify(ledger, {1: "子公司以信托、固有业务和中介业务为主。"}))
        ledger["facts"].pop("nii_prior")
        self.assertTrue(rc.assess(ledger)["blockers"])

    def test_consolidated_only(self):
        ledger, draft = self.source(False)
        self.assertEqual(rc.sector_of(ledger), "financial_group")
        self.assertIn("方向相反", draft["glance"][1])
        self.assertIn("缺可比列", draft["glance"][2])
        self.assertNotIn("fincf_loans_out_prior", ledger["facts"])
        figs = draft["new_figures"]
        self.assertEqual(len(fs.coverage(ledger, figs)), 4)
        figs[1]["rows"].pop(1)
        with self.assertRaisesRegex(ValueError, "FIGURE_DRIFT"):
            fs.coverage(ledger, figs)
        for field in ["source_sha256", "scope", "period", "yuan", "source_unit"]:
            bad = deepcopy(ledger)
            bad["facts"]["fee_income_prior"][field] = "1"
            self.assertTrue(rc.assess(bad)["blockers"], field)
        ledger.pop("financial_scope")
        ledger["facts"].pop("earned_premium_prior")
        self.assertIsNone(fs.identify(ledger, {}))
        self.assertIn("FINANCIAL_BUSINESS_DOMINATES_GENERAL_FORMAT", rc.assess(ledger)["blockers"])

    def test_bank_without_deposits_remains_blocked(self):
        import subprocess, sys

        (fi.ROOT / "work").mkdir(exist_ok=True)
        with TemporaryDirectory(dir=fi.ROOT / "work") as tmp:
            root = Path(tmp)
            pdf = root / "missing.pdf"
            fixture(True, pdf, bank=True)
            target = root / "intake"
            r = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name("start_report.py")),
                    str(pdf),
                    "--work-root",
                    str(target),
                    "--deliver",
                    "--formal",
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(r.returncode, 2, r.stderr + r.stdout[-600:])
            self.assertEqual(
                json.loads((target / "delivery-receipt.json").read_text())["blockers"],
                ["BANK_INCOMPLETE_PAIRS"],
            )
            ledger = json.loads(next(target.glob("*/*/source-ledger.json")).read_text())
            self.assertEqual(rc.sector_of(ledger), "bank")
            self.assertFalse(list(target.glob("*/*/formal/*/*/report.html")))
