"""Bounded synthetic regression tests for signed formation and open source rows."""
from copy import deepcopy
from decimal import Decimal as D
from unittest import TestCase
from mechanism_exhibits import industrial_profit_overview
from source_publication import amount, chart, signed_bridge_checkpoints
from source_publication_audit import check_vector_source
from editorial_geometry import check_editorial_svg
from statement_extract import closed_financing_extras, predates_key


def ledger(rev, cogs, sell, gain, tax, minor):
    gross = rev-cogs; operating = gross-sell+gain
    pretax = operating+3; net = pretax-tax; parent = net-minor
    rows = dict(rev=rev,cogs=cogs,selling=sell,other_income=gain,
                operating_profit=operating,nonop_income=3,pretax=pretax,
                income_tax=tax,net_profit=net,nci=minor,parent_net=parent)
    source = 'a'*64
    facts={}
    for key,value in rows.items():
        for suffix,period in (('', '20269M'),('_prior','20259M')):
            facts[key+suffix]=dict(yuan=str(value),label=key,scope='consolidated',
                period=period,currency='CNY',unit='元',classification='DISCLOSED',
                type='flow',source_cells=[{'printed':str(value)}],page=1)
    return dict(issuer=dict(statement_format='general',code='900001',
                  fiscal_period='20269M',comparative_period='20259M',source_coverage_version=1),
                source=dict(original_bytes_sha256=source),facts=facts)


class SignedProfit(TestCase):
    def test_loss_zero_and_recovery_keep_exact_nonadditive_checkpoints(self):
        for values in [(100,120,5,0,0,0),(100,100,0,0,3,0),(100,80,25,0,0,-15),(0,0,0,0,3,0)]:
            with self.subTest(values=values):
                l=ledger(*values);f=industrial_profit_overview(l)
                self.assertEqual(f['family'],'signed_bridge')
                self.assertEqual(set(signed_bridge_checkpoints(l,f)),{'operating_profit','pretax','net_profit'})
                self.assertEqual([amount(l,r[1]) for r in f['rows'] if r[2]=='total'][-1],D(l['facts']['parent_net']['yuan']))
                for mobile in (False,True):
                    svg=chart(l,f,mobile)
                    self.assertEqual(check_vector_source(svg,l)['original_source_vector_values'],'PASS')
                    check_editorial_svg(svg,issuer='900001',pdf_sha256='a'*64)
                bad=deepcopy(f);bad['source_checkpoints'][next(iter(bad['source_checkpoints']))]='parent_net'
                with self.assertRaises(ValueError):signed_bridge_checkpoints(l,bad)
    def test_positive_legal_flow_and_broken_identity(self):
        l=ledger(100,50,15,2,5,1)
        self.assertEqual(industrial_profit_overview(l)['family'],'income_flow_v3')
        l['facts']['parent_net']['yuan']='-1'
        self.assertIsNone(industrial_profit_overview(l))


def row(label, current, prior, scale=1000):
    return dict(label=label,page=4,
                current=dict(printed=str(current)) if current is not None else None,
                prior=dict(printed=str(prior)) if prior is not None else None,scale=D(scale))


class OpenFinancing(TestCase):
    def test_unknown_disclosed_label_stable_only_if_entire_partition_ties(self):
        a=row('任意披露现金流类别',30,20)
        facts={'fin_inflow':row('筹资流入小计',50,50)}
        dirs={'in':[('equity',row('吸收投资',20,30)),(None,a)],'out':[]}
        extra=closed_financing_extras(facts,dirs)
        self.assertEqual(len(extra),1);self.assertEqual(next(iter(extra.values())),a)
        self.assertTrue(next(iter(extra)).startswith('fin_extra_in_'))
        for change in [row(a['label'],31,20),row(a['label'],30,None),row(a['label'],30,20,1)]:
            with self.subTest(change=change):
                self.assertFalse(closed_financing_extras(facts,{'in':[dirs['in'][0],(None,change)],'out':[]}))
        self.assertFalse(closed_financing_extras(facts,{'in':dirs['in']+[(None,a)],'out':[]}))
    def test_optional_new_key_does_not_disable_fresh_contract(self):
        archived=dict(issuer=dict(offline_candidate=True,source_coverage_version=1,
                                  fact_schema='EIGHT_FIELD_FACTS_V1'),facts={})
        self.assertTrue(predates_key(archived,'fincf_borrowed_funds_out'))
        archived['issuer']['note_binding_version']=1
        self.assertFalse(predates_key(archived,'fincf_borrowed_funds_out'))
