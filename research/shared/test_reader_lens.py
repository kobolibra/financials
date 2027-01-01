import copy
import unittest
from decimal import Decimal
from reader_lens import render, values, format_amount


def sample():
    facts = {}
    for key, now, old in [('interest', '1250000000', '2000000000'), ('fees', '-250000000', '-400000000')]:
        for suffix, year, value in [('', '2026', now), ('_prior','2025',old)]:
            facts[key+suffix] = dict(classification='DISCLOSED', type='flow', period=year+'9M',
                                     scope='consolidated', unit='元', yuan=value, label=key,
                                     source_cells=[{'printed':value}],page=15)
    return {'issuer':{'fiscal_period':'20269M'}, 'source':{'official_announcement':'https://example.org/report.pdf'},'facts':facts}


class ReaderLensTest(unittest.TestCase):
    def setUp(self):
        self.l = sample()
        self.s = dict(keys=['interest','fees'], headline='收支错位', boundary='两项不是净收入。')

    def test_ties_real_pairs_no_invented_amounts(self):
        r=render(self.l,self.s)
        for text in ['−7.50','+1.50','2025年前三季度','2026年前三季度','#page=15','right:50%;width:50.0000%', 'left:50%;width:10.0000%']:
            self.assertIn(text,r)
        self.assertNotIn('收支错位',str(self.l))
        self.assertEqual(format_amount(Decimal('-0.001')), '−<0.01')
        self.assertEqual(format_amount(Decimal('0'),True),'0.00')

    def test_period_scope_unit_and_provenance_are_not_interchangeable(self):
        for name, v in [('type','stock'), ('period','2025FY'), ('unit','万元'),('scope','parent'),('classification','DERIVED'),('source_cells',[])]:
            l=copy.deepcopy(self.l);l['facts']['interest_prior'][name]=v
            with self.subTest(name=name), self.assertRaisesRegex(ValueError,'LENS_NOT_COMPARABLE'):
                values(l,self.s)
        for keys in [['fees','fees'],['fees','missing']]:
            with self.assertRaises(ValueError): values(self.l,dict(self.s,keys=keys))

    def test_display_zero_precision_does_not_mutate_source(self):
        from source_publication import expand_claims
        story=dict(reader_lens=self.s,quantified_claims={'large':dict(expression='interest',scale=100000000,decimals=4),
                    'small':dict(expression='tiny',scale=100000000,decimals=4)},sentence='{{large}} / {{small}}')
        self.l['facts']['tiny']={'yuan':'123456.00'}
        self.assertEqual(expand_claims(story,self.l)['sentence'],'12.50 / 0.0012')
        del story['reader_lens']
        self.assertEqual(expand_claims(story,self.l)['sentence'],'12.5000 / 0.0012')

    def test_selected_primary_cells_are_source_only(self):
        from reader_lens import primary_evidence, compact_metric
        fig={'author_panels':[{'title':'集团资本 · 期末','labels':['项目','上年末','期末','变化'],'rows':[['核心一级','9.70%','9.52%','-0.18']],'pages':[5]},{'title':'母行资本 · 期末','labels':['项目','上年末','期末','变化'],'rows':[['核心一级','9.10%','8.93%','-0.17']],'pages':[5]}]}
        spec=dict(source='author',match='资本 ·',columns=['项目','期末','变化'],label='资本',reference='规模')
        page=primary_evidence(fig,spec,'https://example.org/rep.pdf')
        self.assertIn('8.93%',page);self.assertNotIn('9.70%',page);self.assertEqual(page.count('#page=5'),2)
        for bad in [dict(spec,match='不存在'),dict(spec,columns=['项目','捏造'])]:
            with self.assertRaises(ValueError):primary_evidence(fig,bad,None)
        self.assertEqual(compact_metric('-31.7678 亿元'),'-31.77亿元');self.assertEqual(compact_metric('0.0012 亿元'),'0.0012 亿元')
