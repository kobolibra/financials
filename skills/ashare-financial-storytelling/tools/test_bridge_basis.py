"""Authored charts must still answer the same question when exported alone."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'research/shared'))
from author_research import financing_offset, quarterly_rate
from bridge_basis import basis_for, check_question
from source_publication import base_chart, cited


def sample(pairs):
    facts = {}
    for k, pair in pairs.items():
        for suffix, year, amount in zip(('', '_prior'), ('2024H1', '2023H1'), pair):
            facts[k + suffix] = dict(yuan=str(amount * 100000000), period=year, scope='consolidated',
                                     currency='CNY', unit='元', type='flow', source_cells=[1],
                                     classification='DISCLOSED', label=k, page=8)
    return dict(facts=facts, source=dict(original_bytes_sha256='a' * 64),
                issuer=dict(code='123456', fiscal_period='2024H1', comparative_period='2023H1'))


class BridgeBasis(unittest.TestCase):
    def setUp(self):
        self.ledger = sample(dict(rev=(13, 10), fee_net=(5, 4), nii=(8, 6),
                                  opex_total=(8, 3), operating_profit=(5, 7)))
        rows = [['期初', 'operating_profit_prior', 'start'],
                ['支出', [['opex_total', -1], ['opex_total_prior', 1]], 'step'],
                ['利息', [['nii', 1], ['nii_prior', -1]], 'step'],
                ['手续费', [['fee_net', 1], ['fee_net_prior', -1]], 'step'],
                ['本期', 'operating_profit', 'total']]
        self.f = dict(family='signed_bridge', rows=rows, question='营业收入增加，营业利润为何下降？',
                      bridge_basis=basis_for(self.ledger, rows))

    def test_subtotal_is_not_a_second_contribution(self):
        self.assertTrue({'rev', 'rev_prior'} <= set(cited(self.f)))
        for mobile in (True, False):
            svg = ElementTree.fromstring(base_chart(self.ledger, self.f, mobile))
            labels = [node.text for node in svg.iter() if node.tag.endswith('}text')]
            for text in ('集团 · 2024年上半年同比', '营业收入变动小计', '+3.00 亿',
                         '营业利润变动', '-2.00 亿'):
                self.assertIn(text, labels)
            self.assertLess(labels.index('营业收入变动小计'), labels.index('支出'))

    def test_wrong_question_and_metadata(self):
        for q in ('投资收益增量有多少留在营收里？', '母行营业利润如何变化？',
                  '单季营业利润如何变化？', '营业利润率下降了吗？', '营业利润为何增长？'):
            with self.subTest(q=q), self.assertRaisesRegex(ValueError, 'BRIDGE_QUESTION_BASIS'):
                base_chart(self.ledger, dict(self.f, question=q), True)
        self.f['bridge_basis']['metric'] = '营业收入'
        with self.assertRaisesRegex(ValueError, 'BRIDGE_BASIS_DRIFT'):
            base_chart(self.ledger, self.f, False)

    def test_entire_question_is_bound_not_just_the_last_metric(self):
        for q in ('营业收入下降，营业利润为何下降？', '营业利润变动率为何下降？',
                  '营业收入同比增速上升，营业利润如何变化？', '营业收入增加，营业支出减少，营业利润为何下降？',
                  '营业收入翻倍，营业利润如何变化？', '营业收入增加了四亿元，营业利润如何变化？',
                  '营业收入微增，营业利润同比增幅为何回落？', '营业收入微增，营业利润为何持平？'):
            with self.subTest(q=q), self.assertRaisesRegex(ValueError, 'BRIDGE_QUESTION_BASIS'):
                base_chart(self.ledger, dict(self.f, question=q), False)
        q = '营业收入微增，营业支出增加，营业利润为何下降？'
        self.assertIn(q, base_chart(self.ledger, dict(self.f, question=q), True))

    def test_reversing_periods_reverses_both_assertions(self):
        for key, f in self.ledger['facts'].items():
            if not key.endswith('_prior'):
                old = self.ledger['facts'][key + '_prior']
                f['yuan'], old['yuan'] = old['yuan'], f['yuan']
        self.f['bridge_basis'] = basis_for(self.ledger, self.f['rows'])
        q = '营业收入下降，营业利润为何增加？'
        self.assertIn(q, base_chart(self.ledger, dict(self.f, question=q), False))
        for bad in ('营业收入增加，营业利润为何增加？', '营业收入下降，营业利润为何下降？'):
            with self.assertRaisesRegex(ValueError, 'BRIDGE_QUESTION_BASIS'):
                base_chart(self.ledger, dict(self.f, question=bad), False)

    def test_flat_subtotal_never_inherits_endpoint_direction(self):
        self.ledger['facts']['rev']['yuan'] = '1000000000'
        self.ledger['facts']['fee_net']['yuan'] = '200000000'
        self.ledger['facts']['operating_profit']['yuan'] = '200000000'
        self.f['bridge_basis'] = basis_for(self.ledger, self.f['rows'])
        q = '营收持平，营业利润为何下降？'
        self.assertIn(q, base_chart(self.ledger, dict(self.f, question=q), True))
        with self.assertRaisesRegex(ValueError, 'BRIDGE_QUESTION_BASIS'):
            base_chart(self.ledger, self.f, True)

    def test_unplotted_premise_requires_two_consolidated_flows(self):
        basis = dict(self.f['bridge_basis'], metric='归母净利润', endpoint=[['parent_net', 1]])
        basis.pop('subtotal')
        q = '营业利润回落，归母净利润如何变化？'
        check_question(q, basis, self.ledger)
        for field, value in [('scope', 'parent'), ('period', '2023Q1'), ('unit', '万元'), ('yuan', None)]:
            ledger = deepcopy(self.ledger)
            ledger['facts']['operating_profit_prior'][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'BRIDGE_QUESTION_BASIS'):
                check_question(q, basis, ledger)

    def test_same_delta_hides_two_bad_levels(self):
        for k in ('rev', 'rev_prior'):
            self.ledger['facts'][k]['yuan'] = str(int(self.ledger['facts'][k]['yuan']) + 1)
        with self.assertRaisesRegex(ValueError, 'BRIDGE_REVENUE_PARTITION'):
            basis_for(self.ledger, self.f['rows'])

    def test_wrong_period_unit_scope_and_sign(self):
        for k, field, value in [('nii_prior', 'period', '2024H1'), ('rev', 'unit', '万元'),
                                ('fee_net', 'scope', 'parent')]:
            ledger = deepcopy(self.ledger)
            ledger['facts'][k][field] = value
            with self.assertRaisesRegex(ValueError, 'BASIS'):
                basis_for(ledger, self.f['rows'])
        self.f['rows'][1][1][1][1] = -1
        with self.assertRaisesRegex(ValueError, 'UNPAIRED'):
            basis_for(self.ledger, self.f['rows'])

    def test_revenue_only_and_balance_are_distinct(self):
        rows = [['上期', 'rev_prior', 'start'], *self.f['rows'][2:4], ['本期', 'rev', 'total']]
        b = basis_for(self.ledger, rows)
        check_question('哪些项目拉动营业收入？', b)
        self.assertNotIn('subtotal', b)
        rows[0][1] = 'cash_open'
        self.assertIsNone(basis_for(self.ledger, rows))

    def test_quarter_vs_cumulative(self):
        head = '2024年4-6月本报告期较上年同期增减（%）2024年1-6月年初至报告期末较上年同期增减（%）盈利能力指标（%）'
        row = '净利差 1.23 下降3BP 1.45 上升7BP'
        result = quarterly_rate(head + row, row, '2024H1')
        self.assertIn('1至6月净利差1.45%，同比上升7个基点', result)
        self.assertIn('第2季度单季1.23%，同比下降3个基点', result)
        for bad in (head.replace('4-6', '1-3'), head.replace('2024', '2023'), head[:-2]):
            with self.assertRaisesRegex(ValueError, 'RATE_PERIOD'):
                quarterly_rate(bad + row, row, '2024H1')

    def test_gross_ties_are_independent_of_net(self):
        l = sample({k: (v, 1) for k, v in zip(
            'borrow_cash debt_repay equity_raise_cash dividend_interest other_fin_pay fin_inflow fin_outflow cff'.split(),
            [9, 4, 8, 7, 2, 17, 13, 4])})
        self.assertIn('净借入5.00亿', financing_offset(l)[0])
        for key in ('fin_inflow', 'fin_outflow'):
            l['facts'][key]['yuan'] = str(int(l['facts'][key]['yuan']) + 1)
        with self.assertRaisesRegex(ValueError, 'GROSS_DRIFT'):
            financing_offset(l)
        del l['facts']['other_fin_pay']
        with self.assertRaisesRegex(ValueError, 'AUTHOR_FACT_PAIR'):
            financing_offset(l)
