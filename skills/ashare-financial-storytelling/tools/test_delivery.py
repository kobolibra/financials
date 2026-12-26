"""Counterexamples use synthetic evidence, never the frozen acceptance answers."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from delivery import clean_root
from delivery_audit import check_text, actual, verify_summary, accounting
from delivery_source import triage, bind
from fin_intake import ROOT


class FailClosed(unittest.TestCase):
    def setUp(self):
        self.story = dict(
            lead=dict(question='?', answer='a', test='t', rival='r', rows=['x']),
            sections=[['a']] * 4,
            scope='PRIMARY_FILING_ONLY',
            peers=[],
            composition='OFFLINE_EVIDENCE_ONLY',
        )
        self.html = '<section><div id="effects"></div><div id="chain"></div></section>'

    def test_rejects_blocked_and_old_draft(self):
        for text in ['BLOCKED', 'TODO', 'REVISION_REQUIRED', 'NOT_DELIVERED']:
            with self.assertRaisesRegex(ValueError, 'NOT_A_DELIVERY'):
                check_text(self.story, self.html + text)
        with self.assertRaisesRegex(ValueError, 'NOT_A_DELIVERY'):
            check_text(self.story, '<section>PASS</section>')
        (ROOT / 'work').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / 'work') as directory:
            for old in ('edits.json', 'research-brief.json', 'review.json', 'report.html'):
                p = Path(directory) / old
                p.write_text('old')
                with self.assertRaisesRegex(ValueError, 'EMPTY_WORK_ROOT'):
                    clean_root(directory, SimpleNamespace())
                self.assertEqual(p.read_text(), 'old')
                p.unlink()

    def test_fake_peer_and_false_cause(self):
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_PEERS'):
            check_text(dict(self.story, peers=['same industry']), self.html)
        for bad in ('同行均值更低', '领先同业'):
            with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_PEERS'):
                check_text(self.story, self.html + bad)
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_INFERENCE'):
            check_text(self.story, self.html + '存货增加证明渠道压货。')

    def test_source_amount_and_priority(self):
        self.assertEqual(actual('-1.20亿'), -120000000)
        row = dict(
            id='x',
            printed_label='营业利润',
            statement='is',
            position_y=1,
            physical_page=1,
            preceding_canonical_key='rev',
            printed_current=None,
            printed_comparative=None,
        )
        rows = triage([row, dict(row, id='y', printed_label='每股收益', printed_current='0')])
        self.assertEqual([r['priority'] for r in rows], [1, 3])
        self.assertEqual([r['magnitude_printed'] for r in rows], [None, '0'])

    def test_signed_effects_do_not_cancel_wrong_subtotal(self):
        v = dict(
            assets=11,
            equity=4,
            liabilities=7,
            rev=22,
            cogs=10,
            operating_profit=12,
            pretax=12,
            pretax_prior=11,
            income_tax=4,
            income_tax_prior=2,
            net_profit=8,
            net_profit_prior=9,
            parent_net=8,
            op_inflow=10,
            op_outflow=8,
            cfo=2,
            cfi=-3,
            cff=2,
            cash_open=1,
            cash_close=2,
            cash_capex=1,
        )
        legs = {
            'line_0': [('pretax', 1), ('pretax_prior', -1)],
            'line_1': [('income_tax_prior', 1), ('income_tax', -1)],
            'net': [('net_profit', 1), ('net_profit_prior', -1)],
            'gp': [('rev', 1), ('cogs', -1)],
            'surplus': [('cfo', 1), ('cash_capex', -1)],
        }
        story = dict(
            lead=dict(mode='tax', rows=[['税前', [('pretax', 1)]], ['税费', [('income_tax', -1)]]], driver=1, challenger=0),
            values={
                k: dict(result=str(sum(v[a] * b for a, b in terms)), terms=terms, denominator=None)
                for k, terms in legs.items()
            },
        )
        self.assertEqual(accounting(v, story)['net'], -1)
        with self.assertRaisesRegex(ValueError, 'SUBTOTAL'):
            accounting(dict(v, pretax=13, income_tax=5), story)
        with self.assertRaisesRegex(ValueError, 'CLAIM_AMOUNT'):
            accounting(dict(v, pretax_prior=10), story)

        with self.assertRaisesRegex(ValueError, 'WRONG_DRIVER'):
            accounting(v, dict(story, lead=dict(story['lead'], driver=0)))
        # A correct level cannot legitimize a change using different cash rows.
        v.update(cfo_prior=1,cash_capex_prior=1)
        story['values']['d_surplus']=dict(result='0',terms=[('cfo',1),('cfo',-1)],denominator=None)
        with self.assertRaisesRegex(ValueError,'REINVESTMENT_COMPARATIVE_SCOPE'):
            accounting(v, story)
        del story['values']['d_surplus']
        # Opposite invented legs leave both printed changes and net identical.
        story['values']['line_0']['terms'].extend([('assets', 1), ('assets', -1)])
        with self.assertRaisesRegex(ValueError, 'ROW_FORMULA'):
            accounting(v, story)

    def test_wrong_summary_comparative(self):
        class Page:
            def get_text(self, mode=None):
                if mode == 'words':
                    return [
                        (i * 55, 10, i * 55 + 42, 20, n)
                        for i, n in enumerate('100.00 95.00 97.00 3.09 450.00 355.00 360.00 25.00'.split())
                    ]
                return '主要会计数据 单位：元 本报告期 上年同期 年初至报告期末 上年同期 调整前 调整后 调整前 调整后 营业收入 ' + ''.join(
                    w[4] for w in self.get_text('words')
                )

        issuer = dict(fiscal_period='20269M', restatement_review_required=True)
        ledger = dict(
            issuer=issuer,
            source=dict(original_bytes_sha256='a' * 64),
            facts={'rev': dict(yuan='450.00'), 'rev_prior': dict(yuan='360.00')},
        )
        bind(ledger, [Page()])
        self.assertEqual(ledger['facts']['rev_original']['yuan'], '355.00')
        ledger['facts']['rev_prior']['yuan'] = '355.00'
        with self.assertRaisesRegex(ValueError, 'RESTATEMENT_MIX'):
            verify_summary([Page()], ledger, dict(comparisons=[]))
