"""Regression of real original-grid disclosures using the archived 601111 case.

The actual published original is the fixture, not synthetic financial numbers.
"""
from copy import deepcopy
import json, os, unittest
from unittest.mock import patch
from pathlib import Path
import pymupdf
from source_review import read_map, check_map
from selected_disclosures import disclosure_grids
from table_evidence import ruled

ROOT=Path(__file__).resolve().parents[3]


class SelectedDisclosuresTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture=Path(os.environ.get('FINANCIALS_DISCLOSURE_FIXTURE', ROOT/'research/issuers/601111'))
        cls.ledger=json.loads((fixture/'source-ledger.json').read_text())
        p=fixture/'original.pdf'
        if not p.is_file():p=ROOT/cls.ledger['source']['source_path']
        cls.doc=pymupdf.open(p);cls.spec=cls.ledger['source_review']['mapping']

    @classmethod
    def tearDownClass(cls):cls.doc.close()

    def test_exact_original_and_strict_negative_rows(self):
        observed=check_map(read_map(self.doc,self.spec,self.ledger['issuer']),self.ledger)
        self.assertEqual(observed,self.ledger['source_review'])
        self.assertEqual(observed['tables'][0]['rows'][0]['raw_values'],['283,919.2','2.9'])
        self.assertEqual(observed['tables'][1]['rows'][1]['raw_values'],['83.8','6.2'])
        self.assertEqual(observed['tables'][2]['rows'][2]['raw_values'],['207,851','708,976'])
        self.assertEqual(observed['tables'][3]['rows'][0]['raw_values'],['14,317,607','11,221,885'])
        mutations=[('UNIT',lambda x:x['tables'][0]['rows'][0].update(unit='万')),
                   ('FLOW_PERIOD',lambda x:x['tables'][0]['rows'][0].update(columns=[4,5])),
                   ('COORDINATES',lambda x:x['tables'][3]['rows'][0].update(row=[9,0,9])),
                   ('STOCK_PERIOD',lambda x:x['tables'][3]['rows'][0].update(columns=[2,1])),
                   ('IDENTITY_DRIFT',lambda x:x['tables'][2].update(identities=[[['reported_parent',1],['adjusted_parent',-1],['nonrec',1]]]))]
        for code,change in mutations:
            with self.subTest(code=code):
                bad=deepcopy(self.spec);change(bad)
                with self.assertRaisesRegex(ValueError,'DISCLOSURE_'+code):read_map(self.doc,bad,self.ledger['issuer'])

    def test_two_column_continuation_fragment_does_not_shift_disclosure_grid(self):
        # PyMuPDF 1.26.6 additionally detects the two-column continuation
        # fragment at the top of physical page 5; 2.3 omits it. Replay both
        # inventories with the actual original and the exact observed cells.
        page = self.doc[4]
        prefixes_and_rows = ruled(page)
        grids = disclosure_grids(page)
        self.assertEqual(len(grids), 1)
        self.assertEqual(len(grids[0][1][0]["boxes"]), 8)
        # Use the real discovered fragment when the parser returns it;
        # otherwise reproduce the 1.26.6 row inventory and geometry exactly.
        ineligible = [grid for grid in prefixes_and_rows if grid not in grids]
        if ineligible:
            self.assertEqual(len(ineligible), 1)
            fragment = ineligible[0]
        else:
            fragment = (
                "中国国际航空股份有限公司2026年第三季度报告",
                [{"page": 5, "text": ["况说明（如有）", ""],
                  "boxes": [[64.03, 76.37, 221.65, 92.59],
                            [221.65, 76.37, 531.62, 92.59]]}],
            )
        for inventory in (grids, [fragment, *grids]):
            with self.subTest(fragment=len(inventory) != len(grids)):
                def parser(p):
                    return inventory if p.number == 4 else ruled(p)
                with patch("selected_disclosures.ruled", side_effect=parser):
                    observed = check_map(read_map(self.doc, self.spec, self.ledger["issuer"]), self.ledger)
                    self.assertEqual(observed, self.ledger["source_review"])
                    # Skipping an unrelated grid must not loosen the actual
                    # row-label, column-coordinate or period assertion.
                    bad = deepcopy(self.spec)
                    bad["tables"][0]["rows"][0]["row"] = [5, 0, 2]
                    with self.assertRaisesRegex(ValueError, "DISCLOSURE_COORDINATES"):
                        read_map(self.doc, bad, self.ledger["issuer"])
