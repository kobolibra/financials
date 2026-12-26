"""No-fingerprint generalization tests: identical anonymous inputs → identical output."""
import unittest
from decimal import Decimal as D
from fractions import Fraction as F

from evidence_spread import branch, cash_chain, exhibit, folio, chain_exhibit, waterfall
from sector_analysis import CASH, GROSS, INVEST, INTEREST, SERVICE, MARKETS, evaluate


def model(m, now, old):
    vals=dict(zip((m.left,m.right),zip(now,old)))
    if m.check:
        vals[m.check] = [a+b*m.sign for a,b in (now,old)]
    return evaluate(m,lambda key,prior:(D(vals[key][prior]),19+int(prior)))


class Tests(unittest.TestCase):
    def test_equal_net_change_can_mask_opposing_economics(self):
        t=model(GROSS,(150,120),(100,70))
        self.assertEqual(branch(t)['kind'],'cancel')
        self.assertEqual(branch(t)['normalized'],(F(3,10),F(1,5),F(25,2),-F(25,2)))
        self.assertIn('两项变动恰好抵消',exhibit(t,'H1','上年H1'))

    def test_sign_safe_symmetric_decomposition(self):
        for now,old in [((103,110),(71,60)),((800,900),(11,14)),((50,43),(50,43)),((7,4),(13,2))]:
            t=model(GROSS,now,old)
            a,b,volume,rate=branch(t)['normalized']
            self.assertEqual(volume+rate,F(t['change']))
            self.assertEqual((a,b), (F(old[0]-old[1],old[0]), F(now[0]-now[1],now[0])))
            back=branch(model(GROSS,old,now))['normalized']
            self.assertEqual((-volume,-rate),back[2:])

    def test_no_false_norm_or_partial_comparison(self):
        for m in [CASH,MARKETS,INVEST]:
            self.assertIsNone(branch(model(m,(12,9),(8,3)))['normalized'])
        z=model(GROSS,(0,3),(15,4))
        self.assertIsNone(branch(z)['normalized'])
        t=model(GROSS,(100,60),(110,75));t.pop('prior')
        self.assertEqual(exhibit(t,'now','old'),'')
        self.assertEqual(folio([t],'test','a','b'),'')
        # Reconciled comparator is a gate for banks, not a calculated fallback.
        t=evaluate(INTEREST,lambda key,prior:(D({'fin_interest_income':100,'fin_interest_expense':60,'nii':0 if prior else 40}[key]),1))
        self.assertNotIn('prior',t);self.assertIsNone(branch(t))
        self.assertIn('不是净息差',exhibit(model(INTEREST,(50,30),(70,32)),'H1','H0'))
        self.assertIn('不是承保利润率',exhibit(model(SERVICE,(10,12),(12,8)),'H1','H0'))

    def test_no_synthetic_cash_when_provenance_differs(self):
        c=model(CASH,(60,40),(56,50))
        i=model(INVEST,(40,10),(50,7))
        self.assertEqual(cash_chain([c,i]),([F(4),F(-14),F(-3)],F(-13)))
        self.assertIn('利润增加了',chain_exhibit([c,i],'B','A'))
        for mutated in [dict(yuan=['41','10','31']),dict(pages=[79,19])]:
            bad=dict(i);bad['current']={**i['current'],**mutated}
            if 'yuan' in mutated:
                bad['effects']=['-9','-3'];bad['change']='-12'
            self.assertIsNone(cash_chain([c,bad]))

    def test_does_not_assert_direction_at_flat_or_negative_base(self):
        t=model(GROSS,(50,40),(50,40))
        self.assertEqual(branch(t)['kind'],'flat')
        self.assertNotIn('高于该值',exhibit(t,'B','A'))
        self.assertIn('等于该值',exhibit(t,'B','A'))
        fragment=exhibit(model(GROSS,(2,1),(100,0)),'B','A')
        self.assertNotIn('反向检验：维持',fragment)
        self.assertIn('−',waterfall(['a','b','c'],[F(-3),F(2)]))
    def test_equal_and_opposite_tampering_fails_closed(self):
        t=model(GROSS,(110,60),(100,55))
        with self.assertRaisesRegex(ValueError,'DRIFT'):
            branch(dict(t,effects=['11','-6']))
        wrong=dict(t,prior=dict(t['prior'],yuan=['99','55','45']))
        with self.assertRaisesRegex(ValueError,'DRIFT'):
            branch(wrong)

    def test_independent_read_accepts_quarter_title_not_parent_or_prose(self):
        from delivery_audit import statement_header
        labels=['1、合并资产负债表','2、合并年初到报告期末利润表','管理费用']
        self.assertEqual(statement_header(labels,'利润表'),1)
        for invalid in ['母公司本报告期利润表','合并及母公司利润表','母公司年初到报告期末现金流量表']:
            self.assertIsNone(statement_header(labels+[invalid],'利润表'))
        self.assertIsNone(statement_header(['本年利润变动见合并利润表'],'利润表'))

    def test_intra_filing_residual_is_not_a_yoy_exception(self):
        from delivery_audit import ROOT
        from source_publication import within_filing_revenue_partition as check
        attrs=dict(type='flow',scope='consolidated',currency='CNY',unit='元',
                   classification='DISCLOSED',source_cells=[{'printed':'3'}])
        f={'rev':dict(attrs,period='20259M',measure_basis='is:rev'),
           'q3_rev':dict(attrs,period='2025Q3',source_column='本报告期',
                         source_row_label='营业收入',extraction='NOTES_EXTRACT_V1')}
        l=dict(issuer={'fiscal_period':'20259M'},facts=f)
        c=dict(expression=[['rev',1],['q3_rev',-1]])
        self.assertIsNone(check(l,c))
        for fail in [dict(denominator='rev'),dict(expression=[['rev',1],['q3_rev',1]])]:
            with self.assertRaisesRegex(ValueError,'PARTITION'):check(l,dict(c,**fail))
        for fail in [dict(scope='parent'),dict(period='2024Q3'),dict(source_column='年初至报告期末')]:
            with self.assertRaisesRegex(ValueError,'PARTITION'):
                check(dict(l,facts=dict(f,q3_rev=dict(f['q3_rev'],**fail))),c)

    def test_no_ticker_or_mutable_name_dependency(self):
        t=model(MARKETS,(450,-650),(200,-100))
        a=exhibit(dict(t,issuer='HOLDOUT_X'),'B','A')
        self.assertEqual(a,exhibit(dict(t,issuer='different ticker'),'B','A'))
        self.assertNotIn('单位经济性',a)
        self.assertNotIn('<script>',folio([t],'<script>','B','A'))


if __name__=='__main__':unittest.main()

