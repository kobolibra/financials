"""Synthetic mechanism tests only. No private holdout or reviewer data."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import bank_candidate
import delivery
import delivery_audit
import delivery_research
import statement_extract as se
from test_fin6_repair1 import Page, row, rows_of
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'research/shared'))
from autonomous_editorial_audit import independent_evidence, review_binding


class V5(unittest.TestCase):
    def test_adjoining_cover(self):
        code, name = '600001', '示例技术股份有限公司'
        def valid(first, second):
            return delivery_audit.filing_cover([Page(first),Page(second)],code,name,'2026H1')
        self.assertTrue(valid('股票代码：600001',name+'2026年半年度报告'))
        self.assertTrue(valid(name+'\n2026年','半年度报告\n证券代码：600001'))
        for first, second in [('股票代码：600002',name+'2026年半年度报告'),
                              ('股票代码：600001',name+'2026年半年度报告摘要'),
                              ('股票代码：600001\n2025年年度报告',name+'2026年半年度报告'),
                              ('股票代码：600001\n其他主体股份有限公司',name+'2026年半年度报告'),
                              ('股票代码：600001',name+'2026年半年度报告\n公司代码：600002')]:
            self.assertFalse(valid(first,second))

    def test_two_period_bank_totals(self):
        for income,expense in [('营业总收入','营业总支出'),('收入合计','支出合计'),('营业收入总计','营业支出总额')]:
            rows=[row(label,str(n)+'.00',str(n+1)+'.00',y=i*24+40) for i,(label,n) in enumerate(
                [('利息净收入',30),(income,40),('业务及管理费',9),(expense,10),('营业利润',30)])]
            with patch.object(se,'segments',return_value={'is':{1:rows},'_units':{'is':1000},
                                                          '_titles':{'is':'合并利润表'},
                                                          '_headers':{'is':{1:dict(title='合并利润表',
                                                              entity='示例银行', units=[dict(scale=1000,text='单位：人民币千元')],
                                                              period=['2026年半年度'])}}}):
                result=se.extract([Page('合并利润表',rows)],rows_of,lambda t:t)
            self.assertEqual(result['format'],'bank')
            f=se.to_ledger_facts(result,dict(fiscal_period='2026H1',comparative_period='2025H1'))
            self.assertEqual(f['rev']['source_row_label'],income)
            self.assertEqual(f['opex_total_prior']['source_row_label'],expense)
            self.assertEqual(float(f['rev_prior']['yuan']),41000)
            self.assertEqual(f['rev_prior']['period'],'2025H1')
            self.assertEqual(f['rev']['scope'],'consolidated')
            for suffix in ('','_prior'):
                f['tax_surcharge'+suffix]={'yuan':'1000'}
            bank_candidate.check_expenses(f)
            f['admin_fin_prior']['yuan']='9999'
            with self.assertRaisesRegex(ValueError,'MISMATCH'):
                bank_candidate.check_expenses(f)
        self.assertFalse(se.alias_total_revenue('insurance',{'total_rev':{}},[]))

    def test_conversion_reports_actual_rival(self):
        changes=dict(net_profit=8,inventory_release=20,operating_ar_change=0,operating_ap_change=0,
                     depreciation=1,investment_adjustment=-7,cfo=22)
        book=SimpleNamespace(pair=lambda k:(changes[k],0) if k in changes else None)
        ledger={'cash_reconciliation_keys':list(changes)[1:-1],
                'facts':{'depreciation':{'label':'折旧'},'investment_adjustment':{'label':'投资损益调节'}}}
        lead=delivery_research.select(ledger,book,{})
        self.assertEqual(lead['rows'][lead['challenger']][0],'投资损益调节')
        values={**changes,**{k+'_prior':0 for k in changes}}
        delivery_audit.conversion_legs(values,lead['rows'],ledger)
        lead['rows'][lead['challenger']][0]='折旧'
        with self.assertRaisesRegex(ValueError,'CAPTION'):
            delivery_audit.conversion_legs(values,lead['rows'],ledger)

    def test_review_version_and_missing_artifact(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            self.assertEqual(delivery.guarded(d,lambda:d,formal=True),2)
            for name in ('editorial-manifest','research-brief','editorial-self-review'):
                (d/(name+'.json')).write_text('{}')
            (d/'source-ledger.json').write_text('{"source":{"original_bytes_sha256":"test"}}')
            html=d/'report.html'
            html.write_text('example')
            (d/'publication.json').write_text('{"figures":[{"id":"figure"}]}')
            binding=review_binding(d,html)
            receipt=d/'external.json'
            # Synthetic negative decisions exercise the binding without issuing approval.
            payload=dict(binding=binding,author_review_sha256=sha256(b'{}').hexdigest())
            for role in ('finance','visual'):
                payload[role]=dict(reviewer='synthetic-'+role,decision='FAIL',
                                   figures={'figure':'Synthetic rejection only'})
            receipt.write_text(json.dumps(payload))
            digest=sha256(receipt.read_bytes()).hexdigest()
            self.assertEqual(independent_evidence(d,binding,receipt,digest)['finance'],'FAIL')
            with self.assertRaisesRegex(ValueError,'DIGEST'):
                independent_evidence(d,binding,receipt,None)
            for file in ('report.html','publication.json','source-ledger.json','editorial-self-review.json'):
                p=d/file
                original=p.read_text()
                p.write_text(original+' ')
                with self.assertRaisesRegex(ValueError,'DRIFT'):
                    independent_evidence(d,review_binding(d,html),receipt,digest)
                p.write_text(original)
