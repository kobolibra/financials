"""Public synthetic cases only. No acceptance inputs."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import bank_candidate as bank
import delivery_audit
from test_fin6_repair1 import Page, row, rows_of
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'research/shared'))
import autonomous_editorial_audit as audit


class FinancialRegression(unittest.TestCase):
    def test_single_side(self):
        header='示例银行股份有限公司2026年半年度报告合并及银行利润表人民币千元本集团本银行2026年2025年2026年2025年'
        name='其他资产减值损失'
        def verify(side,dash='-',col=None,proof=None,prefix=header):
            values=['(9)','(9)']
            values[1-side]=dash
            line=row(name,*values,*values)
            page=Page(header,[line])
            doc=[page]
            if proof:
                doc.append(Page(header,[row("营业收入","100","90","80","70"),row("营业利润","70","60","50","40"),row(name,*proof)]))
            facts={k:dict(yuan=str(v*1000)) for k,v in zip(("rev","rev_prior","operating_profit","operating_profit_prior"),(100,90,70,60))}
            for i,suffix in enumerate(('','_prior')):
                common=dict(scope='consolidated',table='合并及银行利润表',page=1,period=str(2026-i)+'H1',source_unit='千元')
                facts['opex_total'+suffix]=dict(**common,source_cells=[line['numbers'][i]])
                if i==side:
                    key='asset_impairment'+suffix
                    cell=dict(line['numbers'][side if col is None else col],unit_scale='1000')
                    facts[key]=dict(**common,source_row_label=name,source_cells=[cell],yuan='-9000')
            with patch('fin_intake.rows_on_page',rows_of):
                bank.check_component(doc,dict(issuer=dict(name='示例银行股份有限公司',fiscal_period='2026H1'),facts=facts),
                                     'asset_impairment',key,page,prefix)
        for side in (0,1):
            with self.assertRaisesRegex(ValueError,'BANK_ZERO_UNPROVEN'):
                verify(side)
            verify(side,'0')
            with self.assertRaisesRegex(ValueError,'BANK_COMPONENT_COLUMN'):
                verify(side,col=side+2)
            with self.assertRaisesRegex(ValueError,'BANK_GROUP_PERIOD'):
                verify(side,prefix=header.replace('2026年2025年','2025年2026年'))
        verify(1,proof=['0','(9)','0','9'])
        with self.assertRaisesRegex(ValueError,'BANK_CONFLICT_NONZERO'):
            verify(1,proof=['7','-9','0','9'])

    def test_sign_from_statement(self):
        for negative,credit,loss,total in [(False,3,1,14),(True,-3,-1,14),(False,-3,1,8),(True,3,-1,8)]:
            facts={}
            for suffix in ('','_prior'):
                for k,v in zip(bank.COMPONENTS,[2,8,credit,loss]):
                    facts[k+suffix]=dict(yuan=str(v))
                facts['opex_total'+suffix]=dict(yuan=str(total),source_cells=[dict(sign_flipped=negative)])
            bank.check_expenses(facts)
            facts['opex_total_prior']['yuan']=str(total+1)
            with self.assertRaisesRegex(ValueError,'BANK_EXPENSE_COMPONENT_MISMATCH'):
                bank.check_expenses(facts)

    def test_stock_profile(self):
        name='示例银行股份有限公司'
        cover=name+'\n2026年半年度报告'
        profile='公司股票简况\n股票种类\n交易所\n股票简称\n股票代码\nA股\n上海证券交易所\n示例银行\n600001'
        def valid(*texts):
            return delivery_audit.filing_cover(list(map(Page,texts)),'600001',name,'2026H1')
        self.assertTrue(valid(cover,'目录',profile))
        for extra in ['中文名称：其他银行股份有限公司','2025年年度报告','公司代码：600002',profile.replace('600001','600002')]:
            self.assertFalse(valid(cover,'目录',profile+'\n'+extra))
        self.assertFalse(valid(cover+'摘要','目录',profile))
        self.assertFalse(valid(cover,'目录',profile.replace('600001','600002')))

    def test_review_diagnostics(self):
        binding=dict(files={'f.png':'a'},source='pdf',figures=['a','b'])
        items={k:dict(screenshots=audit.figure_shots(k)) for k in binding['figures']}
        def codes(reviews,old=binding):
            return [x for x,_ in audit.review_defects(dict(chart_reviews=reviews,review_binding=old),binding)]
        self.assertEqual(codes(items),[])
        self.assertEqual(codes({},None),['REVIEW_FIGURES_MISSING','REVIEW_INPUT_UNBOUND'])
        self.assertEqual(codes({'a':items['a']}),['REVIEW_FIGURES_INCOMPLETE'])
        self.assertEqual(codes(dict(items,b={})),['REVIEW_SCREENSHOTS_UNBOUND'])
        self.assertEqual(codes(items,dict(binding,source='changed')),['REVIEW_INPUT_DRIFT'])
        self.assertIn('REVIEW_FIGURE_ARTIFACT_DRIFT',codes(items,dict(binding,files={'f.png':'b'})))
        self.assertIn('REVIEW_FIGURE_ARTIFACT_DRIFT',codes(dict(items,b=items['a'])))

    def test_gross_midpoint(self):
        from types import SimpleNamespace
        from decimal import Decimal as D
        import delivery_research, panel_review
        pairs={'rev':(200,100),'cogs':(160,60),'parent_net':(6,8)}
        book=SimpleNamespace(pair=pairs.get)
        # Flat gross must not be sold as an increasing trend.
        for current in (140,180):
            pairs['cogs']=(current,60)
            lead=delivery_research.select({'facts':{}},book,{'records':[dict(kind='volume')]})
            self.assertEqual(lead['mode'],'gross')
            self.assertIn('营业成本',lead['question'])
            self.assertIn('增加' if current==140 else '减少',lead['answer'])
        values={'rev':D(200),'rev_prior':D(100),'cogs':D(140),'cogs_prior':D(60)}
        panel=dict(kind='split',source=None,rows=[['规模',35],['率差',-15],['净额',20]])
        panel_review.reconcile(panel,values,[],{})
        with self.assertRaisesRegex(ValueError,'EXHIBIT_ARITHMETIC'):
            panel_review.reconcile(dict(panel,rows=[['规模',40],['率差',-20],['净额',20]]),values,[],{})

    def test_scores(self):
        item=dict(scores=dict.fromkeys(audit.RUBRIC,3),p0=False)
        self.assertTrue(audit.rubric_ready(item))
        self.assertFalse(audit.rubric_ready(dict(item,p0=True)))
        self.assertFalse(audit.rubric_ready(dict(item,scores=dict.fromkeys(audit.RUBRIC,2))))
        for v in (None,0,1,True,'3'):
            self.assertFalse(audit.rubric_ready(dict(item,scores=dict(item['scores'],V5=v))))
