import json
from pathlib import Path
import sys
import unittest
from decimal import Decimal

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[2]
sys.path[:0] = [str(TOOLS), str(ROOT/'research/shared')]
from formal_candidate import compile_article, supporting_tests

class Formal(unittest.TestCase):
    def setUp(self):
        self.base = ROOT/'research/quality/editorial-generalization/10.14/600660'
        self.ledger, self.brief, self.story = [
            json.loads((self.base/(key+'.json')).read_text())
            for key in ('source-ledger','research-brief','publication')]

    def test_order_and_contrasts(self):
        brief, draft = compile_article(self.ledger, self.brief, self.story)
        self.assertEqual(len(self.brief['theses']), 1)
        self.assertEqual(len(brief['theses']), 4)
        captions = [f['takeaway'] for f in draft['new_figures']]
        self.assertEqual(len(set(captions)),len(captions))
        self.assertEqual(draft['order'][1],brief['editorial_selection']['lead_exhibit']['figure_id'])
        facts = self.ledger['facts']
        for t in brief['theses'][1:]:
            test = t['next_disclosure_test']
            calc = t['calculations'][0]
            actual = sum(Decimal(facts[k]['yuan'])*Decimal(s) for k,s in calc['terms'])
            self.assertEqual(test['baseline_calc'],calc['id'])
            self.assertEqual(Decimal(test['baseline_yuan']),actual)
            self.assertEqual(test['operator'],'LE' if actual>0 else 'GE')

    def test_archived_shapes_and_claim_expansion(self):
        import v2_builder as vb
        from source_publication import expand_claims
        for source in self.base.parent.glob('*/source-ledger.json'):
            with self.subTest(source=source.parent.name):
                ledger, brief, story = [json.loads((source.parent/(name+'.json')).read_text())
                                        for name in ('source-ledger','research-brief','publication')]
                revised, draft = compile_article(ledger, brief, story)
                self.assertEqual(revised['theses'][0],brief['theses'][0])
                article = draft['article']
                claims = vb.Claims(article,ledger['facts'],ledger)
                article['captions'] = [claims.expand(f['takeaway']) for f in draft['new_figures']]
                captions = expand_claims(article,ledger)['captions']
                self.assertEqual(len(captions),len(set(captions)))
                self.assertNotIn('{',''.join(captions))
                self.assertEqual(set(draft['order']),set(draft['roles']))

    def test_missing_prior(self):
        self.ledger['facts'].pop('cash_capex_prior')
        self.assertNotIn('reinvestment',[x['id'] for x in supporting_tests(self.ledger,self.brief)])

    def test_foreign_source_or_peer(self):
        for key,value in [('sha256','0'*64),('peers',['unverified'])]:
            with self.assertRaisesRegex(ValueError,'FORMAL_SOURCE_SCOPE'):
                compile_article(self.ledger,self.brief,{**self.story,key:value})

if __name__ == '__main__':
    unittest.main()
