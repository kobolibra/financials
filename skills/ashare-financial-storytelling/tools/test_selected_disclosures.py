"""Regression of real original-grid disclosures using the archived 601111 case.

The actual published original is the fixture, not synthetic financial numbers.
"""
from copy import deepcopy
import json, os, unittest
from pathlib import Path
import pymupdf
from source_review import read_map, check_map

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
