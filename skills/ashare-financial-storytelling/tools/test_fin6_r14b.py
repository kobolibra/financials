"""Synthetic disclosed rows only. Real holdouts remain outside engineering."""
from decimal import Decimal as D
from copy import deepcopy
import unittest
import fin_intake as fi
import notes_extract as notes
import statement_extract as se


class StatementTests(unittest.TestCase):
    def test_carry(self):
        pdf=fi.pymupdf()
        def run(header='',tail='非经常性损益的净利润（元）',offset=0,extra=False):
            with pdf.open() as doc:
                p=doc.new_page(width=600,height=800)
                def text(x,y,s):
                    p.insert_text((x,y),s,fontname='china-s',fontsize=10)
                text(30,600,'主要会计数据和财务指标')
                text(30,630,'归属于上市公司股东的净利润（元）')
                text(30,710,'归属于上市公司股东的扣除')
                for y,values in [(630,('120.00','110.00')),(710,('100.00','101.00'))]:
                    for i,v in enumerate(values):
                        p.insert_text((280+i*100+(offset if y==710 else 0),y),v)
                p=doc.new_page(width=600,height=800)
                if header:
                    text(30,32,header)
                text(30,58,tail)
                if extra:p.insert_text((280,58),'123.00')
                facts={'parent_net':dict(yuan='120',period='2025FY'),'parent_net_prior':dict(yuan='110',period='2024FY')}
                return notes.key_figures(doc,fi.rows_on_page,fi.squash,se.unit_of,facts,se.norm)
        pair=run()
        self.assertEqual(pair['adjusted_parent']['label_pages'],[1,2])
        self.assertEqual([D(pair[k]['yuan']) for k in ('adjusted_parent','adjusted_parent_prior')],[100,101])
        for bad in (run('母公司利润表'),run('项目 本期 上期'),run('另一主体年度报告'),run(offset=48),
                    run(tail='非经常性损益的净利润（万元）'),run(extra=True)):
            self.assertFalse(bad)

    def test_physical_scope(self):
        from statement_pages import printed_page
        pdf=fi.pymupdf()
        with pdf.open() as doc:
            page=doc.new_page()
            page.insert_text((30,60),'合并利润表 2025年 人民币元',fontname='china-s')
            read=page.get_text
            def altered(option='text',**kw):
                if 'flags' not in kw:return '合并利润表 2025年 人民币千元'
                return read(option,**kw)
            page.get_text=altered
            with self.assertRaisesRegex(ValueError,'CONFLICTING_STATEMENT_HEADER_UNITS'):
                printed_page(page)
        self.assertEqual(se.norm('公允价值变动净(损失)/收益'),'公允价值变动损益')
